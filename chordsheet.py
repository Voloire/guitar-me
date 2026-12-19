"""Quaderno di studio: dati musicali sulla matrice A4 di DesignCraft."""
from __future__ import annotations

import argparse
import bisect
import datetime
import io
import json
import os
import re
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import pymupdf
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from tuning import STD, open_text, parse_tuning
from tabs import string_labels, SUB

DATA = Path(__file__).resolve().parent / 'data'
H = A4[1]
INK, PINE, RUST, MUTED, RULE, PALE, PAPER, WHITE = map(HexColor, (
    '#182D2A', '#10493F', '#AD4726', '#49615D', '#B8CAC4', '#EAF2EE', '#F8F5EE', '#FFFFFF'))
PC = 'C C# D Eb E F F# G Ab A Bb B'.split()
TONES = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
QUALITIES = {'': 'major', 'm': 'minor', 'min': 'minor', 'maj': 'major'}
PER_PAGE = 12
MAP_ROWS = 12


def font(name, filename, fallback):
    path = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts' / filename
    if not path.exists():
        return fallback
    pdfmetrics.registerFont(TTFont(name, str(path)))
    return name


REG = font('StudioText', 'calibri.ttf', 'Helvetica')
BOLD = font('StudioBold', 'calibrib.ttf', 'Helvetica-Bold')
SERIF = font('StudioTitle', 'georgiab.ttf', 'Times-Bold')


def transpose_name(name, shift):
    def move(m):
        pc = TONES[m[1]] + {'#': 1, 'b': -1, '': 0}[m[2]]
        return PC[(pc + shift) % 12]
    return re.sub(r'(?:^|(?<=/))([A-G])([#b]?)', move, name)


@lru_cache(maxsize=1)
def database():
    return json.loads((DATA / 'guitar.json').read_text(encoding='utf-8'))['chords']


def frets(pos):
    return [f + pos['baseFret'] - 1 if f > 0 else f for f in pos['frets']]


def choose_shape(name, events, tuning, capo):
    """Score real string/fret pairs, not just pitch classes. No standard shapes in open tunings."""
    offsets = {a - b for a, b in zip(tuning, STD)}
    if len(offsets) != 1 or name == 'N.C.':
        return None, None, set()
    shape = transpose_name(name, -capo - offsets.pop())
    match = re.fullmatch(r'([A-G][#b]?)(.*)', shape)
    if not match:
        return None, None, set()
    root, q = match.groups()
    entries = database().get(root.replace('#', 'sharp'), [])
    options = next((e['positions'] for e in entries if e['suffix'] == QUALITIES.get(q, q)), [])
    played = Counter((6 - n['string'], n['fret']) for e in events for n in e['notes'])

    def hits(p):
        return {s for s, f in enumerate(frets(p)) if (s, f) in played}

    def score(p):
        fs = frets(p)
        same = hits(p)
        return (len(same), sum(played[s, fs[s]] for s in same), -p['baseFret'],
                -len(p.get('barres', [])), fs.count(0))

    if not options:
        return shape, None, set()
    best = max(options, key=score)
    return shape, best, hits(best)


def cue_time(t):
    minutes, seconds = divmod(max(0, int(t)), 60)
    return f'{minutes}:{seconds:02d}'


def timed_url(url, t):
    parts = urlsplit(url)
    q = [(k, v) for k, v in parse_qsl(parts.query) if k not in ('t', 'start', 'list', 'index')]
    return urlunsplit(parts._replace(query=urlencode(q + [('t', str(int(t)) + 's')]), fragment=''))


def read_lyrics(path, bars, duration):
    """Only a local, time-coded source can put words under a measure."""
    attached, appendix = defaultdict(list), []
    if not path:
        return attached, appendix
    text = Path(path).read_text(encoding='utf-8-sig')
    if Path(path).suffix.lower() != '.lrc':
        return attached, [('', s.strip()) for s in text.splitlines() if s.strip()]
    stamp = re.compile(r'\[(\d+):(\d{1,2}(?:[.,]\d+)?)\]')
    offset = re.search(r'\[offset:([+-]?\d+)\]', text, re.I)
    advance = int(offset[1]) / 1000 if offset else 0
    starts = [b['start'] for b in bars]
    timed = []
    for line in text.splitlines():
        words = stamp.sub('', line).strip()
        stamps = stamp.findall(line)
        if words and not stamps and not re.fullmatch(r'\[\w+:.*\]', words):
            appendix.append(('', words))
        for m, s in stamps:
            if words:
                timed.append((60 * int(m) + float(s.replace(',', '.')) - advance, words))
    for sec, words in sorted(timed, key=lambda x: x[0]):
        if not starts or sec > duration or sec < -1:
            appendix.append((cue_time(sec), words))
            continue
        i = max(0, bisect.bisect_right(starts, sec) - 1)
        attached[i].append((cue_time(sec), words))
    return attached, appendix


def wrap(s, width, face=REG, size=10):
    lines, line = [], ''
    for word in s.split():
        candidate = (line + ' ' + word).strip()
        if line and pdfmetrics.stringWidth(candidate, face, size) > width:
            lines.append(line)
            line = ''
        for ch in (' ' if line else '') + word:
            if pdfmetrics.stringWidth(line + ch, face, size) > width:
                lines.append(line)
                line = ''
            line += ch
    return lines + ([line] if line else [])


class Book:
    """Coordinates measured downwards from the top of the DesignCraft artboard, in pt."""
    def __init__(self, title, source):
        self.buffer = io.BytesIO()
        self.c = canvas.Canvas(self.buffer, pagesize=A4)
        self.title, self.source = title, source
        self.c.setTitle(title + ' | Quaderno di studio')
        self.c.setAuthor('guitar-me')
        self.masters = []

    def text(self, x, y, s, size=10, face=REG, color=INK, align='left', limit=None):
        s = str(s)
        width = self.c.stringWidth(s, face, size)
        if limit and width > limit:
            size *= limit / width
        self.c.setFont(face, size)
        self.c.setFillColor(color)
        draw = {'left': self.c.drawString, 'center': self.c.drawCentredString,
                'right': self.c.drawRightString}[align]
        draw(x, H - y, s)

    def rect(self, x, y, w, h, color):
        self.c.setFillColor(color)
        self.c.rect(x, H - y - h, w, h, stroke=0, fill=1)

    def rule(self, x, y, x2, y2, color=RULE, width=.6):
        self.c.setLineWidth(width)
        self.c.setStrokeColor(color)
        self.c.line(x, H - y, x2, H - y2)

    def link(self, url, x, y, w, h):
        if url and url.startswith(('https://', 'http://')):
            self.c.linkURL(url, (x, H-y-h, x+w, H-y), relative=0, thickness=0)

    def page(self, master, label, name, key):
        if self.masters:
            self.c.showPage()
        self.masters.append(master)
        self.c.bookmarkPage(key)
        self.c.addOutlineEntry(name, key)
        self.text(63, 39, 'guitar-me', 15, SERIF, PINE)
        self.text(164, 38, label.upper(), 9.5, BOLD, RUST)
        self.text(563, 38, self.title if master else 'QUADERNO DI STUDIO', 10, BOLD, MUTED, 'right', 274)
        self.text(32, 818, 'Mappa', 10, BOLD, PINE)
        self.c.linkRect('', 'map0', (32, H-823, 73, H-805), thickness=0)
        self.text(85, 818, 'Trascrizione automatica  /  verifica a orecchio', 9, REG, MUTED)
        self.text(563, 819, f'{len(self.masters):02d}', 12, SERIF, PINE, 'right')

    def save(self, path):
        self.c.save()
        with pymupdf.open(DATA / 'studio.pdf') as master, pymupdf.open(stream=self.buffer.getvalue(), filetype='pdf') as doc:
            for page, index in zip(doc, self.masters):
                page.show_pdf_page(page.rect, master, index, overlay=False)
            doc.save(str(path), garbage=4, deflate=True)
        return path

    def diagram(self, x, y, name, pos, hits, caption):
        """A 66 x 100 pt fingering block. Colours mark string/fret matches, not finger certainty."""
        self.text(x+33, y+14, name, 12, BOLD, PINE, 'center', 58)
        if not pos:
            self.text(x+33, y+49, 'Vedi TAB', 9.5, BOLD, MUTED, 'center')
            self.text(x+33, y+64, 'corda / tasto', 8, REG, MUTED, 'center')
        else:
            gx, top, gap, dy = x+13, y+29, 8.5, 9.6
            fs = pos['frets']
            base = pos['baseFret']
            if base > 1:
                self.text(gx-5.5, top+7, base, 7, BOLD, PINE, 'right', 7)
            for i, f in enumerate(fs):
                xx = gx+i*gap
                self.rule(xx, top, xx, top+5*dy, MUTED, .55)
                if f < 1:
                    self.text(xx, top-3, 'x' if f < 0 else 'o', 9, BOLD, RUST if i in hits else INK, 'center')
            for j in range(6):
                self.rule(gx, top+j*dy, gx+5*gap, top+j*dy, MUTED, 1.8 if not j and base == 1 else .5)
            for b in pos.get('barres', []):
                ids = [i for i, f in enumerate(fs) if f == b]
                if len(ids) >= 2:
                    yy = top+(b-.5)*dy
                    self.rule(gx+min(ids)*gap, yy, gx+max(ids)*gap, yy, PINE, 5.7)
            for i, f in enumerate(fs):
                if f <= 0:
                    continue
                xx, yy = gx+i*gap, top+(f-.5)*dy
                self.c.setFillColor(RUST if i in hits else PINE)
                self.c.circle(xx, H-yy, 4.05, stroke=0, fill=1)
                finger = pos['fingers'][i]
                if finger:
                    self.text(xx, yy+2.25, finger, 7.2, BOLD, WHITE, 'center')
        self.text(x+33, y+93, caption, 8.4, BOLD, MUTED, 'center', 60)


def study_ranges(count):
    # Evita una pagina quasi vuota in coda, mantenendo le coppie di battute.
    lengths = [min(PER_PAGE, count-i) for i in range(0, count, PER_PAGE)]
    if len(lengths) > 1:
        for i in range(len(lengths)-2, -1, -1):
            if lengths[-1] >= 10:
                break
            lengths[i] -= 2
            lengths[-1] += 2
        if lengths[-1] < 6:
            lengths[-2] -= 2
            lengths[-1] += 2
    start = 0
    for length in lengths:
        yield start, start+length
        start += length


def overview(book, data, bars, tuning, capo, tab, with_tab, synced):
    tempo = data['tempo']
    bpm = round(tempo)
    key = data['key'].replace('major', 'maggiore').replace('minor', 'minore')
    rows = list(study_ranges(len(bars)))
    for start in range(0, max(1, len(rows)), MAP_ROWS):
        book.page(0, 'Orientamento', f'Mappa · {start+1}', f'map{start}')
        title, _, subtitle = book.title.partition(' - ')
        lines = wrap(title, 530, SERIF, 26)
        if len(lines) == 1:
            book.text(32, 96, title, 26, SERIF, INK, limit=530)
            book.text(32, 123, subtitle or 'Chitarra acustica  /  Studio per battute', 13, REG, MUTED, limit=525)
        else:
            book.text(32, 85, lines[0], 22, SERIF, INK)
            book.text(32, 110, ' '.join(lines[1:]), 21, SERIF, INK, limit=531)
            book.text(32, 132, subtitle, 11, REG, MUTED, limit=530)
        for x, label, value, width in [(47, 'TONALITÀ', key, 109), (169, 'BPM', tempo, 47),
              (232, 'METRO', f"{data['beats_per_bar']}/4 *", 85),
              (332, 'ACCORDATURA', open_text(tuning), 125), (471, 'CAPO', capo or 'Nessuno', 80)]:
            book.text(x, 168, label, 8.6, BOLD, MUTED)
            book.text(x, 190, value, 14, BOLD, PINE, limit=width)
        book.text(32, 237, 'Mappa del brano', 17, SERIF, PINE)
        book.text(563, 236, f"{len(bars)} battute   /   {cue_time(data['duration'])}   /   * metro assunto", 10, BOLD, MUTED, 'right')
        book.text(32, 257, 'Ogni riga apre una pagina di studio. Il numero piccolo indica la battuta.' if with_tab else 'Accordo stimato per battuta. Il numero piccolo indica la battuta.', 10.5, REG, MUTED)
        block = rows[start:start+MAP_ROWS]
        step = min(43, 372/max(1,len(block)))
        for j, (first, end) in enumerate(block):
            row = bars[first:end]
            y, idx = 273+j*step, start+j
            book.rect(32, y, 531, step-2, PALE if not j%2 else PAPER)
            book.text(40, y+step*.60, cue_time(row[0]['start']), 10, BOLD, RUST)
            for k, bar in enumerate(row):
                x = 81+k*40
                book.text(x, y+10, first+k+1, 8, REG, MUTED)
                book.text(x+15, y+step*.75, bar['label'], 11, BOLD, INK, 'center', 37)
            if with_tab:
                book.c.linkRect('', f'part{idx}', (32,H-y-step,563,H-y), thickness=0)
        book.text(32, 663, f"Stima tonale: correlazione {data['key_corr']:.2f}   /   Note escluse: {tab.get('dropped',0)}   /   {datetime.date.today():%d.%m.%Y}", 9.3, REG, MUTED)
        if book.source:
            book.text(563, 663, 'Ascolta la registrazione >', 10, BOLD, RUST, 'right')
            book.link(book.source, 442, 648, 121, 20)
        book.text(46, 702, 'Come studiare', 13, SERIF, PINE)
        book.text(548, 702, f'{round(.6*bpm)}  /  {round(.8*bpm)}  /  {bpm} BPM', 11, BOLD, RUST, 'right')
        tips = ['Isola due battute. Suona prima il basso, poi aggiungi la melodia. Aumenta il tempo dopo tre giri puliti.',
                'TAB: corda sottile in alto, 0 a vuoto. I numeri nei box sono le dita; x = muta, o = libera. Tasti relativi al capo.',
                'Rame = corda e tasto presenti nella TAB, non necessariamente simultanei. Le altre note completano la forma.',
                'Il testo segue il tempo di ingresso della frase, non la singola sillaba.' if synced else 'Un accordo per battuta è una sintesi: per i passaggi melodici segui i tasti della TAB.']
        if not with_tab:
            tips = [tips[0], 'I nomi indicano gli accordi reali; le posizioni sono relative al capotasto.', 'Verifica a orecchio la durata degli accordi e gli eventuali cambi interni alla battuta.']
        for i, tip in enumerate(tips):
            book.text(46, 722+i*16, tip, 10.1, REG, INK, limit=503)


def measure(book, x, y, i, bar, events, labels, beats, tuning, capo, words, appendix):
    name = bar['label']
    shape, pos, hits = choose_shape(name, events, tuning, capo)
    caption = f'TAB · {len(hits)} corde' if len(hits) >= 2 else ('Forma guida' if pos else 'Senza forma')
    book.diagram(x, y, shape if pos else name, pos, hits, caption)
    left, right = x+84, x+260
    book.text(x+73, y+12, f'{i+1:02d}', 10.5, BOLD, RUST)
    book.text(x+99, y+12, name, 12, BOLD, PINE, limit=48)
    book.text(right, y+12, cue_time(bar['start']), 9.6, BOLD, MUTED, 'right')
    if book.source:
        book.link(timed_url(book.source, bar['start']), right-33, y, 34, 16)
    col = (right-left)/(beats*SUB)
    for b in range(beats):
        xx = left+b*SUB*col
        book.text(xx+col/2, y+24, b+1, 7.8, BOLD, MUTED, 'center')
        if b:
            book.rule(xx, y+31, xx, y+81, RULE, .45)
    for s, label in enumerate(reversed(labels)):
        yy = y+31+s*10
        book.text(left-5, yy+2.6, label, 8.5, BOLD, MUTED, 'right', 11)
        book.rule(left, yy, right, yy, MUTED, .55)
    for xx in (left, right):
        book.rule(xx, y+31, xx, y+81, INK, .9)
    for e in events:
        xx = left+(e['col']+.5)*col
        for note in e['notes']:
            yy = y+31+(note['string']-1)*10
            w = min(col-.2, 10.6 if note['fret'] >= 10 else 7.4)
            book.rect(xx-w/2, yy-4.5, w, 9, WHITE)
            book.text(xx, yy+3.1, note['fret'], 10.1, BOLD, INK, 'center', w-.35)
    if not events and not words:
        book.text(x+73, y+97, 'Nessun attacco rilevato', 9, REG, MUTED)
    if words:
        phrase = '   /   '.join(w for _, w in words)
        if pdfmetrics.stringWidth(phrase, REG, 9.7) > 185:
            appendix.extend((f'B. {i+1}   {t}', w) for t,w in words)
            phrase = wrap(phrase, 132, REG, 9.7)[0] + '…  > Testo'
        book.text(x+73, y+97, phrase, 9.7, REG, PINE, limit=187)


def studies(book, bars, data, events, tuning, capo, lyrics, appendix):
    labels = string_labels(tuning)
    for page, (start, end) in enumerate(study_ranges(len(bars))):
        heading = f'Battute {start+1}–{end}'
        book.page(1, 'Tablatura', heading, f'part{page}')
        book.text(32, 82, heading, 18, SERIF, PINE)
        book.text(563, 78, f"{data['tempo']} BPM    /    {open_text(tuning)}    /    Capo {capo or '–'}    /    Griglia 1/16", 10, BOLD, INK, 'right')
        book.text(563, 93, 'Box = forma suggerita   /   Accordo stimato   /   Tempo in min:sec', 9, REG, MUTED, 'right')
        for k in range(PER_PAGE):
            i = start+k
            x, y = 32+270*(k%2), 108+114*(k//2)
            if i < end:
                measure(book, x, y, i, bars[i], events[i], labels, data['beats_per_bar'], tuning, capo, lyrics[i], appendix)
            else:
                book.rect(x-1, y-1, 263, 103, WHITE)
                if i == end:
                    book.text(x+2, y+16, 'Note di studio', 11.5, BOLD, PINE)
                for dy in (37, 61, 85):
                    book.rule(x+2, y+dy, x+257, y+dy)


def references(book, bars, events, tuning, capo, ug, appendix):
    page_index = 0
    y = 900

    def ensure(height):
        nonlocal y, page_index
        if y+height > 786:
            page_index += 1
            book.page(2, 'Riferimenti', f'Prontuario · {page_index}', f'ref{page_index}')
            book.text(45, 85, 'Prontuario' if page_index == 1 else 'Prontuario  /  segue', 17, SERIF, PINE)
            book.text(563, 83, 'CHITARRA ACUSTICA', 9.5, BOLD, MUTED, 'right')
            y = 124

    grouped = defaultdict(list)
    for i, bar in enumerate(bars):
        if bar['label'] != '–':
            grouped[bar['label']].extend(events[i])
    shapes = [(name, *choose_shape(name, notes, tuning, capo)) for name, notes in grouped.items()]
    shapes = [s for s in shapes if s[2]]
    if shapes:
        ensure(138)
        book.text(32, y, 'Diteggiature di riferimento', 14, SERIF, PINE)
        book.text(563, y, 'Una forma per accordo  /  fonte: chords-db', 9.5, REG, MUTED, 'right')
        y += 14
        for k in range(0, len(shapes), 7):
            ensure(108)
            for j, (name, shape, pos, hits) in enumerate(shapes[k:k+7]):
                x = 35+76*j
                book.rect(x, y, 66, 100, PALE)
                book.diagram(x, y, shape, pos, hits, 'Suono: '+name)
            y += 108
        y += 17
    if ug:
        ensure(110)
        book.text(32, y, 'Confronto con Ultimate Guitar', 14, SERIF, PINE)
        book.text(563, y, 'Apri la versione >', 10, BOLD, RUST, 'right')
        book.link(ug.get('url'), 470, y-13, 93, 17)
        y += 19
        book.text(32, y, f"{ug['song']}  /  {ug['artist']}   ·   v{ug.get('version')}   ·   {ug.get('rating',0):.2f}/5, {ug.get('votes',0)} voti", 11, BOLD, INK, limit=528)
        y += 16
        comp = ug.get('comparison')
        shift = comp['shift'] if comp else 0
        if comp:
            book.text(32, y, f"UG: {ug['ug_key']}    /    Audio: {ug['our_key']}    /    {shift:+d} semitoni: {comp['root_overlap']}/{comp['root_total']} fondamentali, {comp['full_overlap']}/{comp['full_total']} qualità in comune.", 10, REG, INK, limit=530)
            y += 15
        book.text(32, y, f'Accordi UG trasposti di {shift:+d} semitoni. Altra versione: sezioni non sincronizzate con il video.' if shift else 'Accordi originali UG. Altra versione: sezioni non sincronizzate con il video.', 10, REG, MUTED, limit=530)
        y += 19
        for label, rows in ug.get('sections', []):
            content = '   /   '.join('  '.join(transpose_name(c, shift) if shift else c for c in row) for row in rows)
            lines = wrap(content, 419, BOLD, 10.5)
            ensure(min(len(lines)*15+10, 620))
            for n, line in enumerate(lines):
                ensure(18)
                if not n or y == 124:
                    book.text(32, y, label, 10, BOLD, RUST, limit=98)
                book.text(140, y, line, 10.5, BOLD, INK)
                y += 15
            book.rule(32, y-5, 563, y-5)
            y += 8
    if appendix:
        y += 12
        ensure(55)
        book.text(32, y, 'Testo  /  righe estese o non sincronizzate', 13, SERIF, PINE)
        y += 23
        for time, phrase in appendix:
            for n, line in enumerate(wrap(phrase, 421, REG, 11.5)):
                ensure(18)
                if not n:
                    book.text(32, y, time, 10, BOLD, RUST)
                book.text(139, y, line, 11.5)
                y += 17
    if page_index and y < 706:
        book.text(32, y+14, 'Appunti  /  cambi da ripetere', 11, BOLD, MUTED)
        for line in range(int(y+39), 786, 24):
            book.rule(32, line, 563, line)


def render_pdf(out_dir, title=None, with_tab=True, tuning=None, capo=None,
               include_ug=True, source_url=None, lyrics=None):
    out = Path(out_dir)
    def read(name):
        return json.loads((out / name).read_text(encoding='utf-8'))
    data = read('chords.json')
    tab = read('tab.json') if with_tab or (out/'tab.json').exists() else {}
    strings = parse_tuning(tuning) if tuning else tab.get('tuning', STD)
    capo = tab.get('capo', 0) if capo is None else capo
    if with_tab and (strings != tab.get('tuning', strings) or capo != tab.get('capo', capo)):
        raise ValueError('Accordatura o capo diversi dalla TAB: rigenerare tabs.py')
    ug = read('ug.json') if include_ug and (out/'ug.json').exists() else None
    events = defaultdict(list)
    for e in tab.get('events', []):
        events[e['bar']-1].append(e)
    bars = list(data['bars'])
    for i in range(len(bars), max(tab.get('bars', 0), max(events, default=-1)+1)):
        bars.append({'start': events[i][0]['time'] if events[i] else data['duration'], 'chord': 'N.C.'})
    for bar in bars:
        name = bar['chord'] or 'N.C.'
        bar['label'] = '–' if name.startswith('N') else transpose_name(name, 0)
    book = Book(re.sub(r'\s*[•｜|\ufffd]\s*', ' - ', title or out.name).replace('＂','').strip(), source_url)
    cues, appendix = read_lyrics(lyrics, bars if with_tab else [], data['duration'])
    overview(book, data, bars, strings, capo, tab, with_tab, bool(cues))
    if with_tab:
        studies(book, bars, data, events, strings, capo, cues, appendix)
    references(book, bars, events, strings, capo, ug, appendix)
    return book.save(out/'chordsheet.pdf')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('out_dir')
    ap.add_argument('--title')
    ap.add_argument('--with-tab', action='store_true', help=argparse.SUPPRESS)
    ap.add_argument('--no-tab', action='store_true')
    ap.add_argument('--tuning')
    ap.add_argument('--capo', type=int)
    ap.add_argument('--source-url')
    ap.add_argument('--lyrics', type=Path)
    a = ap.parse_args()
    print(render_pdf(a.out_dir, a.title, not a.no_tab, a.tuning, a.capo, source_url=a.source_url, lyrics=a.lyrics))
