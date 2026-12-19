"""Step 4 - Chord sheet PDF: bar-by-bar chords + fingering diagrams (diteggiature).

    python chordsheet.py <out_dir> [--title "..."] [--with-tab]

Reads <out_dir>/chords.json (and tab.txt with --with-tab), writes <out_dir>/chordsheet.pdf:
  - header: titolo, tonalità, BPM, metro, accordatura, capo
  - galleria delle diteggiature (box con corde, tasti, dita, barré) per ogni accordo usato,
    in ordine di prima comparsa, dati da data/guitar.json (tombatossals/chords-db, MIT)
  - giro armonico battuta per battuta (griglia)
  - appendice opzionale: tablatura ASCII
"""
from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path

from reportlab.lib.colors import Color, HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from tuning import STD, open_text, parse_tuning, tuning_label

HERE = Path(__file__).resolve().parent
DB_PATH = HERE / "data" / "guitar.json"

# nomi accordo della pipeline -> suffissi chords-db
QUALITY_MAP = {
    "": "major", "m": "minor", "7": "7", "maj7": "maj7", "m7": "m7",
    "dim": "dim", "aug": "aug", "sus4": "sus4", "sus2": "sus2", "m7b5": "m7b5",
    "maj": "major", "min": "minor", "6": "6", "m6": "m6", "9": "9", "add9": "add9",
}
KEY_MAP = {"C#": "Csharp", "F#": "Fsharp", "D#": "Eb", "G#": "Ab", "A#": "Bb"}
FLAT_NAMES = {"C#": "Db", "D#": "Eb", "F#": "Gb", "G#": "Ab", "A#": "Bb"}
SHARP_NAMES = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}

INK = HexColor("#1F3864")
GRID = HexColor("#333333")
LIGHT = HexColor("#9AA4B5")
DOT = HexColor("#1F3864")
SOFT_BG = HexColor("#F2F5FA")

_db_cache: dict | None = None


def load_db(path: Path = DB_PATH) -> dict:
    global _db_cache
    if _db_cache is None:
        _db_cache = json.loads(path.read_text(encoding="utf-8"))
    return _db_cache


def split_chord(name: str) -> tuple[str, str] | None:
    """'F#m7' -> ('F#', 'm7'); 'N.C.' -> None."""
    if not name or name.upper().startswith("N"):
        return None
    root = name[0].upper()
    rest = name[1:]
    if rest[:1] in ("#", "b"):
        root += rest[0]
        rest = rest[1:]
    return root, rest


def transpose_name(name: str, semitones: int) -> str:
    """Trasponi il nome accordo di `semitones` (usato per capo: forme relative al capo)."""
    parts = split_chord(name)
    if not parts:
        return name
    root, q = parts
    order = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    key = root if root in order else SHARP_NAMES.get(root, "C")
    pc = (order.index(key) + semitones) % 12
    new_root = order[pc]
    if "b" in root or root in ("F",):
        new_root = FLAT_NAMES.get(new_root, new_root)
    return new_root + q


def lookup(name: str, db: dict | None = None) -> dict | None:
    """Posizione (frets relativi, fingers, baseFret, barres) per l'accordo, la più comune."""
    db = db or load_db()
    parts = split_chord(name)
    if not parts:
        return None
    root, q = parts
    key = KEY_MAP.get(root, root)
    suffix = QUALITY_MAP.get(q, q)
    entries = db["chords"].get(key, [])
    for e in entries:
        if e["suffix"] == suffix:
            positions = e.get("positions") or []
            if not positions:
                return None
            # preferisci forma aperta (corde a vuoto), poi posizione più bassa, meno barré
            def score(p: dict) -> float:
                frets = p["frets"]
                return ((0 if 0 in frets else 10) + (p["baseFret"] - 1) * 2
                        + 0.5 * len(p.get("barres") or []))
            best = sorted(positions, key=score)[0]
            return best
    return None


# --------------------------------------------------------------------------- layout
class Flow:
    """Canvas con cursore verticale e cambio pagina automatico."""

    def __init__(self, c: canvas.Canvas, margin: float = 36):
        self.c = c
        self.w, self.h = A4
        self.margin = margin
        self.y = self.h - margin
        self.page = 1

    @property
    def usable_w(self) -> float:
        return self.w - 2 * self.margin

    def ensure(self, height: float) -> None:
        if self.y - height < self.margin:
            self.new_page()

    def new_page(self) -> None:
        self.c.showPage()
        self.page += 1
        self.y = self.h - self.margin

    def text(self, x: float, s: str, size: float = 9, bold: bool = False,
             color=GRID, font: str | None = None) -> None:
        f = font or ("Helvetica-Bold" if bold else "Helvetica")
        self.c.setFont(f, size)
        self.c.setFillColor(color)
        self.c.drawString(x, self.y, s)

    def footer(self) -> None:
        self.c.setFont("Helvetica", 7)
        self.c.setFillColor(LIGHT)
        self.c.drawCentredString(self.w / 2, self.margin / 2,
                                 f"guitar-me · pagina {self.page}")


def draw_diagram(c: canvas.Canvas, x: float, y_bottom: float, name: str, pos: dict,
                 cell_w: float = 86.0, grid_w: float = 42.0, grid_h: float = 47.5) -> None:
    """Box diteggiatura: x = sinistra cella, y_bottom = base cella."""
    frets = list(pos["frets"])
    fingers = list(pos.get("fingers") or [0] * 6)
    base = int(pos.get("baseFret") or 1)
    barres = list(pos.get("barres") or [])
    # se i tasti relativi superano 5, sposta la finestra
    pos_frets = [f for f in frets if f > 0]
    shift = 0
    if pos_frets and max(pos_frets) > 5:
        shift = max(pos_frets) - 5
        base = base + shift
        frets = [f - shift if f > 0 else f for f in frets]

    str_gap = grid_w / 5.0
    fret_gap = grid_h / 5.0
    gx = x + (cell_w - grid_w) / 2.0
    top = y_bottom + 22.0 + grid_h  # base del nome -> spazio per X/O e nome

    # nome accordo
    c.setFont("Helvetica-Bold", 10.5)
    c.setFillColor(INK)
    c.drawCentredString(x + cell_w / 2.0, top + 13.5, name)

    # griglia
    c.setStrokeColor(GRID)
    c.setLineWidth(0.7)
    for i in range(6):  # corde verticali (i=0 = 6a corda, sinistra)
        cx = gx + i * str_gap
        c.line(cx, top, cx, top - grid_h)
    for j in range(6):  # tasti orizzontali
        yy = top - j * fret_gap
        c.line(gx, yy, gx + grid_w, yy)
    # capotasto (spesso) se prima posizione
    if base == 1:
        c.setLineWidth(2.6)
        c.line(gx, top, gx + grid_w, top)
    else:
        c.setFont("Helvetica", 6.5)
        c.setFillColor(GRID)
        c.drawRightString(gx - 3.5, top - fret_gap * 0.65, f"{base}fr")

    # X / O sopra il capotasto
    for i, f in enumerate(frets):
        cx = gx + i * str_gap
        if f == -1:
            c.setStrokeColor(GRID)
            c.setLineWidth(0.9)
            c.line(cx - 2.3, top + 3.2, cx + 2.3, top + 7.8)
            c.line(cx - 2.3, top + 7.8, cx + 2.3, top + 3.2)
        elif f == 0:
            c.setStrokeColor(GRID)
            c.setLineWidth(0.9)
            c.circle(cx, top + 5.5, 2.4, stroke=1, fill=0)

    # barré
    barre_strings: set[int] = set()
    for b in barres:
        idxs = [i for i, f in enumerate(frets) if f == b]
        if len(idxs) >= 2:
            cx0 = gx + min(idxs) * str_gap
            cx1 = gx + max(idxs) * str_gap
            cy = top - (b - 0.5) * fret_gap
            c.setFillColor(DOT)
            c.roundRect(cx0 - 3.4, cy - 3.2, (cx1 - cx0) + 6.8, 6.4, 3.2, stroke=0, fill=1)
            barre_strings.update(idxs)
            fin = fingers[max(idxs)] if max(idxs) < len(fingers) else 0
            if fin:
                c.setFillColor(HexColor("#FFFFFF"))
                c.setFont("Helvetica-Bold", 5.8)
                c.drawCentredString(cx0 - 3.4 + 3.6, cy - 2.0, str(fin))

    # puntini
    for i, f in enumerate(frets):
        if f <= 0 or i in barre_strings:
            continue
        if f - shift < 1 or f - shift > 5:
            continue
        cx = gx + i * str_gap
        cy = top - (f - 0.5) * fret_gap
        c.setFillColor(DOT)
        c.circle(cx, cy, 3.3, stroke=0, fill=1)
        fin = fingers[i] if i < len(fingers) else 0
        if fin:
            c.setFillColor(HexColor("#FFFFFF"))
            c.setFont("Helvetica-Bold", 5.8)
            c.drawCentredString(cx, cy - 2.0, str(fin))


def _wrap(c: canvas.Canvas, text: str, font: str, size: float, max_w: float) -> list[str]:
    """Spezza il testo in righe che stanno in max_w punti."""
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if c.stringWidth(test, font, size) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [""]


def render_pdf(out_dir: str | Path, title: str | None = None, with_tab: bool = True,
               tuning: str | None = None, capo: int = 0,
               include_ug: bool = True, source_url: str | None = None) -> Path:
    out = Path(out_dir)
    chords = json.loads((out / "chords.json").read_text(encoding="utf-8"))
    meta_path = out / "tab.json"
    tabs_meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    open_strings = parse_tuning(tuning) if tuning else (tabs_meta.get("tuning") or STD)
    capo = int(capo or tabs_meta.get("capo") or 0)
    bars = chords["bars"]
    if not title:
        title = out.name.replace("-", " ").title()
    for a, b in (("\uff02", '"'), ("\u201c", '"'), ("\u201d", '"'), ("\u2022", "-"), ("\u2013", "-")):
        title = title.replace(a, b)

    # accordi unici in ordine di prima comparsa
    seen: list[str] = []
    for b in bars:
        c = b["chord"]
        if c and not c.upper().startswith("N") and c not in seen:
            seen.append(c)

    db = load_db()
    pdf_path = out / "chordsheet.pdf"
    c = canvas.Canvas(str(pdf_path), pagesize=A4)
    c.setTitle(f"{title} - accordi e diteggiature")
    c.setAuthor("guitar-me")
    fl = Flow(c)

    # ---------------- header
    c.setFont("Helvetica-Bold", 16)
    c.setFillColor(INK)
    c.drawString(fl.margin, fl.y - 4, title[:70])
    fl.y -= 24
    key = chords.get("key", "?")
    sub = (f"Tonalita: {key}   BPM: {chords.get('tempo', '?')}   "
           f"Metro: {chords.get('beats_per_bar', 4)}/4 (assunto)   Battute: {len(bars)}   "
           f"Accordatura: {open_text(open_strings)}   Capo: {capo if capo else 'nessuno'}")
    fl.text(fl.margin, sub, size=9)
    fl.y -= 13
    note = ("Accordi stimati automaticamente dall'audio (bozza da verificare a orecchio). "
            "Diteggiature in accordatura standard: chords-db.")
    fl.text(fl.margin, note, size=7.5, color=LIGHT)
    fl.y -= 11
    extra_bits = [f"Generato il {datetime.date.today().isoformat()}",
                  "guitar-me (Basic Pitch + librosa + Viterbi, locale)"]
    if source_url:
        extra_bits.insert(0, source_url)
    c.setFont("Helvetica", 7)
    c.setFillColor(LIGHT)
    c.drawString(fl.margin, fl.y, "   ".join(extra_bits)[:150])
    fl.y -= 20

    # ---------------- galleria diteggiature
    fl.ensure(40)
    fl.text(fl.margin, "Diteggiature degli accordi", size=12, bold=True, color=INK)
    fl.y -= 22
    cell_w, cell_h = 86.0, 82.0
    per_row = int(fl.usable_w // cell_w) or 6
    rows = (len(seen) + per_row - 1) // per_row
    for r in range(rows):
        fl.ensure(cell_h)
        for i in range(per_row):
            k = r * per_row + i
            if k >= len(seen):
                break
            name = seen[k]
            diagram_name = transpose_name(name, -capo) if capo else name
            pos = lookup(diagram_name, db) or lookup(name, db)
            x = fl.margin + i * cell_w
            fl.c.setFillColor(SOFT_BG)
            fl.c.roundRect(x + 2, fl.y - cell_h + 2, cell_w - 4, cell_h - 4, 4, stroke=0, fill=1)
            if pos:
                draw_diagram(c, x, fl.y - cell_h + 2, diagram_name, pos, cell_w=cell_w)
            else:
                c.setFont("Helvetica-Bold", 10.5)
                c.setFillColor(INK)
                c.drawCentredString(x + cell_w / 2, fl.y - cell_h / 2, name)
                c.setFont("Helvetica", 6.5)
                c.setFillColor(LIGHT)
                c.drawCentredString(x + cell_w / 2, fl.y - cell_h / 2 - 10, "senza diteggiatura")
        fl.y -= cell_h
    fl.y -= 8

    # ---------------- giro per battuta
    fl.ensure(50)
    fl.text(fl.margin, "Giro armonico per battuta", size=12, bold=True, color=INK)
    fl.y -= 14
    bar_w, bar_h = 86.0, 22.0
    per_row = int(fl.usable_w // bar_w) or 6
    rows = (len(bars) + per_row - 1) // per_row
    for r in range(rows):
        fl.ensure(bar_h)
        for i in range(per_row):
            k = r * per_row + i
            if k >= len(bars):
                break
            b = bars[k]
            x = fl.margin + i * bar_w
            c.setStrokeColor(LIGHT)
            c.setLineWidth(0.5)
            c.roundRect(x + 1.5, fl.y - bar_h + 2, bar_w - 3, bar_h - 3, 2.5, stroke=1, fill=0)
            c.setFont("Helvetica", 6.2)
            c.setFillColor(LIGHT)
            c.drawString(x + 5, fl.y - 6, str(b["bar"]))
            label = b["chord"]
            c.setFont("Helvetica-Bold", 9.5)
            c.setFillColor(INK if not label.upper().startswith("N") else LIGHT)
            c.drawCentredString(x + bar_w / 2 + 4, fl.y - 14.5, label if not label.upper().startswith("N") else "-")
        fl.y -= bar_h
    fl.y -= 10
    ug_path = out / "ug.json"
    if include_ug and ug_path.exists():
        try:
            ug_data = json.loads(ug_path.read_text(encoding="utf-8"))
        except Exception:
            ug_data = None
        if ug_data:
            fl.ensure(78)
            fl.text(fl.margin, "Verifica Ultimate Guitar", size=12, bold=True, color=INK)
            fl.y -= 14
            head = (f"{ug_data.get('song', '')} - {ug_data.get('artist', '')} "
                    f"(Chords v{ug_data.get('version', '?')}, {ug_data.get('rating', 0):.2f}/5 "
                    f"da {ug_data.get('votes', 0)} voti)")
            c.setFont("Helvetica-Bold", 8)
            c.setFillColor(GRID)
            c.drawString(fl.margin, fl.y, head)
            fl.y -= 10
            c.setFont("Helvetica", 7.5)
            c.setFillColor(GRID)
            c.drawString(fl.margin, fl.y, str(ug_data.get("url", "")))
            fl.y -= 10
            comp = ug_data.get("comparison") or {}
            if comp:
                line = (f"Accordi UG: {len(ug_data.get('unique_chords', []))} unici, tonalita UG stimata "
                        f"{ug_data.get('ug_key', '?')}; nostra stima dall'audio: {ug_data.get('our_key', '?')}")
                c.drawString(fl.margin, fl.y, line[:150])
                fl.y -= 10
                line2 = (f"Trasponendo UG di {comp.get('shift', 0):+d} semitoni: "
                         f"{comp.get('root_overlap', 0)}/{comp.get('root_total', 0)} fondamentali in comune, "
                         f"{comp.get('full_overlap', 0)}/{comp.get('full_total', 0)} accordi con la stessa qualita'")
                c.drawString(fl.margin, fl.y, line2[:150])
                fl.y -= 10
            else:
                c.drawString(fl.margin, fl.y,
                             f"Tonalita UG stimata dagli accordi: {ug_data.get('ug_key', '?')}")
                fl.y -= 10
            # accordi UG per sezione (senza testi): riempie la pagina con la progressione reale
            sections = ug_data.get("sections") or []
            if sections:
                fl.y -= 4
                fl.text(fl.margin, "Accordi UG per sezione (senza testi)", size=9.5, bold=True, color=INK)
                fl.y -= 12
                for name, rows in sections:
                    fl.ensure(24)
                    c.setFont("Helvetica-Bold", 7.2)
                    c.setFillColor(INK)
                    c.drawString(fl.margin, fl.y, f"[{name}]")
                    fl.y -= 9.5
                    text = "  |  ".join(" ".join(row) for row in rows)
                    for chunk in _wrap(c, text, "Helvetica", 7.2, fl.usable_w):
                        fl.ensure(10)
                        c.setFont("Helvetica", 7.2)
                        c.setFillColor(GRID)
                        c.drawString(fl.margin, fl.y, chunk)
                        fl.y -= 8.8
                fl.y -= 4
    if seen:
        names = ", ".join(seen)
        fl.ensure(20)
        fl.c.setFont("Helvetica-Oblique", 7.5)
        fl.c.setFillColor(LIGHT)
        # nota: chords-db, accordatura standard, capo (se presente) = forme relative al capo
        extra = "Forme relative al capo." if capo else ""
        fl.c.drawString(fl.margin, fl.y, f"Accordi usati ({len(seen)}): {names[:115]}{'...' if len(names) > 115 else ''}")
        if extra:
            fl.y -= 9
            fl.c.drawString(fl.margin, fl.y, extra)
    fl.footer()

    # ---------------- appendice tab
    if with_tab and (out / "tab.txt").exists():
        fl.new_page()
        fl.text(fl.margin, "Appendice - Tablatura ASCII", size=11, bold=True, color=INK)
        fl.y -= 13
        tab_lines = (out / "tab.txt").read_text(encoding="utf-8").splitlines()
        line_h = 7.3
        font_size = 6.1
        for line in tab_lines:
            fl.ensure(line_h)
            c.setFont("Courier", font_size)
            c.setFillColor(GRID)
            c.drawString(fl.margin, fl.y, line[:118])
            fl.y -= line_h
        fl.footer()

    c.save()
    return pdf_path


def main() -> int:
    ap = argparse.ArgumentParser(description="chord sheet PDF con diteggiature")
    ap.add_argument("out_dir")
    ap.add_argument("--title", default=None)
    ap.add_argument("--with-tab", action="store_true", help="(compatibilita': la tab e' gia' inclusa)")
    ap.add_argument("--no-tab", action="store_true", help="non aggiungere l'appendice con la tab ASCII")
    ap.add_argument("--tuning", default=None)
    ap.add_argument("--capo", type=int, default=0)
    ap.add_argument("--source-url", default=None, help="URL del video (riga info)")
    a = ap.parse_args()
    p = render_pdf(a.out_dir, a.title, not a.no_tab, a.tuning, a.capo,
                   source_url=a.source_url)
    print(f"[chordsheet] {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
