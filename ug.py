"""Mini-client Ultimate Guitar (solo stdlib): cerca la trascrizione di un brano, estrae gli
accordi e li confronta con quelli stimati dall'audio (chords.json).

    python ug.py "etta james at last" --out <dir> [--chords-json path]

La pagina UG incorpora lo store JSON in <div class="js-store" data-content="...">: si legge con
urllib + User-Agent da browser, senza login. Regole di scelta (dalla skill ultimate-guitar):
rilevanza sul titolo (e artista se presente nella query), soglia voti 1000 -> 100 -> 0,
rating piu' alto a parita' di voti.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://www.ultimate-guitar.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0 Safari/537.36")
NOTE = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT_TO_SHARP = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}
MAJ_PROFILE = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
MIN_PROFILE = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]
INTERVALS = {"": [0, 4, 7], "m": [0, 3, 7], "7": [0, 4, 7, 10], "maj7": [0, 4, 7, 11],
             "m7": [0, 3, 7, 10], "dim": [0, 3, 6], "dim7": [0, 3, 6, 9], "m7b5": [0, 3, 6, 10],
             "aug": [0, 4, 8], "sus2": [0, 2, 7], "sus4": [0, 5, 7], "6": [0, 4, 7, 9],
             "m6": [0, 3, 7, 9], "9": [0, 4, 7, 10, 14], "add9": [0, 4, 7, 14], "5": [0, 7]}


# ----------------------------------------------------------------------------- http / store
def _get(url: str, timeout: float = 25.0) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": BASE + "/",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


def _store(page_html: str) -> dict:
    m = re.search(r'<div[^>]+class="[^"]*js-store[^"]*"[^>]*data-content="(.*?)"', page_html, re.S)
    if not m:
        m = re.search(r'data-content="(.*?)"[^>]*class="[^"]*js-store', page_html, re.S)
    if not m:
        raise ValueError("js-store non trovato nella pagina UG")
    return json.loads(html.unescape(m.group(1))).get("store", {})


# ----------------------------------------------------------------------------- search / best
def _norm_tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t]


def relevant(results: list[dict], query: str) -> list[dict]:
    q = set(_norm_tokens(query))
    out = []
    for r in results:
        if r.get("type") != "Chords" or "/pro/" in (r.get("tab_url") or ""):
            continue
        song = set(_norm_tokens(r.get("song_name") or ""))
        if not song or not song <= q:
            continue
        artist = _norm_tokens(r.get("artist_name") or "")
        artist_hit = all(t in q for t in artist) if artist else True
        out.append((artist_hit, r))
    # prima le versioni dell'artista citato, poi le altre
    return [r for hit, r in sorted(out, key=lambda x: not x[0]) if True] if out else []


def search(query: str) -> list[dict]:
    url = f"{BASE}/search.php?search_type=title&value={urllib.parse.quote_plus(query)}"
    store = _store(_get(url))
    data = store.get("page", {}).get("data", {})
    return data.get("results") or []


def best(query: str) -> dict | None:
    """Versione Chords piu' affidabile: soglia voti 1000 -> 100 -> 0, poi rating."""

    def score(r: dict) -> tuple[float, int]:
        return (float(r.get("rating") or 0), int(r.get("votes") or 0))

    results = relevant(search(query), query)
    if not results:
        return None
    for min_votes in (1000, 100, 0):
        ok = [r for r in results if int(r.get("votes") or 0) >= min_votes]
        if ok:
            if min_votes < 1000:
                print(f"[ultimate-guitar] nessuna versione con >=1000 voti: soglia abbassata a {min_votes}",
                      file=sys.stderr)
            return max(ok, key=score)
    return None


# ----------------------------------------------------------------------------- tab parsing
def _chord_of(token: str) -> str:
    """'F7/A', 'C7#5#9', 'Gm7add4', 'Ebmaj7' -> stringa accorciata per il confronto."""
    t = token.strip()
    if not t:
        return ""
    # radice
    m = re.match(r"^([A-G][#b♯♭]?)(.*)$", t)
    if not m:
        return t
    root = m.group(1).replace("♯", "#").replace("♭", "b")
    root = FLAT_TO_SHARP.get(root, root)
    rest = m.group(2)
    # slash chord: la parte dopo / conta come basso, la qualità e' quella prima
    rest = rest.split("/")[0]
    q = "maj"
    if rest.startswith("maj"):
        q = "maj7" if re.search(r"maj7|maj9", rest) else "maj"
    elif rest.startswith("m"):
        q = "m7" if re.search(r"m7|m9|m11|m6|madd|mmaj", rest) else "min"
    elif rest.startswith("dim"):
        q = "dim"
    elif rest.startswith("aug") or "+" in rest:
        q = "aug"
    elif rest.startswith("sus2"):
        q = "sus2"
    elif rest.startswith("sus"):
        q = "sus4"
    elif rest.startswith("7") or rest.startswith("9") or rest.startswith("11") or rest.startswith("13"):
        q = "7"
    else:
        q = "maj"
    return root + ("" if q == "maj" else ("m" if q == "min" else q))


def parse_wiki(content: str) -> dict:
    """Sezioni -> lista di righe di accordi (token originali)."""
    sections: list[tuple[str, list[list[str]]]] = []
    cur_name = "(intro)"
    cur_lines: list[list[str]] = []
    section_order: dict[str, int] = {}

    def flush():
        nonlocal cur_lines
        if cur_lines:
            if cur_name in section_order:
                idx = section_order[cur_name]
                sections[idx][1].extend(cur_lines)
            else:
                section_order[cur_name] = len(sections)
                sections.append((cur_name, cur_lines))
            cur_lines = []

    for line in content.replace("\r", "").split("\n"):
        s = line.strip()
        m = re.match(r"^\[([A-Za-z][A-Za-z0-9 /#-]{0,30})\]$", s)
        if m and m.group(1).lower() not in ("tab", "ch", "verse", "start"):
            if m.group(1).lower() in ("end",):
                continue
            flush()
            cur_name = m.group(1).strip()
            continue
        chords = re.findall(r"\[ch\](.*?)\[/ch\]", line)
        if chords:
            if cur_name == "(intro)" and not cur_lines and not sections:
                cur_name = "Intro"
            cur_lines.append([c.strip() for c in chords if c.strip()])
    flush()
    return {"sections": sections}


def fetch_tab(url: str) -> dict:
    page_html = _get(url)
    store = _store(page_html)
    data = store.get("page", {}).get("data", {})
    tab = data.get("tab", {})
    tv = data.get("tab_view", {})
    content = ((tv.get("wiki_tab") or {}).get("content")) or ""
    parsed = parse_wiki(content)
    unique: list[str] = []
    for _name, lines in parsed["sections"]:
        for line in lines:
            for c in line:
                if c not in unique:
                    unique.append(c)
    return {
        "url": tab.get("tab_url") or url,
        "song": tab.get("song_name") or "",
        "artist": tab.get("artist_name") or "",
        "type": tab.get("type") or "",
        "version": tab.get("version"),
        "rating": float(tab.get("rating") or 0),
        "votes": int(tab.get("votes") or 0),
        "tonality_ug": tab.get("tonality_name") or "",
        "sections": parsed["sections"],
        "unique_chords": unique,
        "applicature": tv.get("applicature") or {},
    }


# ----------------------------------------------------------------------------- comparison
def _pc(name: str) -> int | None:
    m = re.match(r"^([A-G][#b]?)", name.strip())
    if not m:
        return None
    n = m.group(1)
    n = FLAT_TO_SHARP.get(n, n)
    return NOTE.index(n) if n in NOTE else None


def _family(name: str) -> str:
    n = _chord_of(name)
    if n.endswith("maj7") or n.endswith("maj"):
        return "maj"
    if n.endswith("m7") or n.endswith("m"):
        return "min"
    for f in ("7", "dim", "aug", "sus2", "sus4"):
        if n.endswith(f):
            return f
    return "maj"


def estimate_key(chords: list[str]) -> str:
    """Krumhansl sul profilo dei toni degli accordi pesati per frequenza."""
    if not chords:
        return "?"
    chroma = [0.0] * 12
    for name in chords:
        root = _pc(name)
        if root is None:
            continue
        tok = _chord_of(name)
        q = tok[len(tok) - 1:] if tok[-2:] in ("m7", "maj7") or tok[-3:] == "dim" or tok[-3:] == "aug" or tok[-4:] in ("sus2", "sus4") else tok[-1]
        # intervalli in base al nome
        raw = name.split("/")[0]
        qn = "maj"
        if re.match(r"^[A-G][#b]?m(?!aj)", raw):
            qn = "min"
        if "maj7" in raw:
            qn = "maj7"
        elif re.search(r"m7", raw):
            qn = "m7"
        elif "dim" in raw:
            qn = "dim"
        elif "sus2" in raw:
            qn = "sus2"
        elif "sus4" in raw or "sus" in raw:
            qn = "sus4"
        elif re.search(r"7|9|11|13", raw):
            qn = "7"
        for iv in INTERVALS.get(qn, [0, 4, 7]):
            chroma[(root + iv) % 12] += 1.0
    best = ("?", -2.0)
    g = [c - sum(chroma) / 12 for c in chroma]
    for r in range(12):
        for mode, prof in (("major", MAJ_PROFILE), ("minor", MIN_PROFILE)):
            p = [prof[(i - r) % 12] for i in range(12)]
            mean = sum(p) / 12
            p = [x - mean for x in p]
            num = sum(a * b for a, b in zip(g, p))
            den = (sum(a * a for a in g) ** 0.5) * (sum(b * b for b in p) ** 0.5)
            corr = num / den if den else 0
            if corr > best[1]:
                best = (f"{NOTE[r]} {mode}", corr)
    return best[0]


def compare(our_chords: list[str], ug_chords: list[str]) -> dict:
    """Cerca la trasposizione (semitoni) di UG che massimizza gli accordi in comune con i nostri."""
    our_roots = {_pc(c) for c in our_chords} - {None}
    our_full = {(_pc(c), _family(c)) for c in our_chords} - {None}
    ug_roots = {_pc(c) for c in ug_chords} - {None}
    ug_full = {(_pc(c), _family(c)) for c in ug_chords} - {None}
    best = {"shift": 0, "root_overlap": -1, "full_overlap": 0,
            "root_total": len(our_roots), "full_total": len(our_full)}
    for shift in range(-11, 12):
        sh_roots = {(r + shift) % 12 for r in ug_roots}
        sh_full = {((r + shift) % 12, f) for (r, f) in ug_full}
        ro = len(our_roots & sh_roots)
        fo = len(our_full & sh_full)
        key = (ro, fo, -abs(shift))
        cur_key = (best["root_overlap"], best["full_overlap"], -abs(best["shift"]))
        if key > cur_key:
            best = {"shift": shift, "root_overlap": ro, "full_overlap": fo,
                    "root_total": len(our_roots), "full_total": len(our_full)}
    return best


# ----------------------------------------------------------------------------- report
def analyse(query: str, chords_json: Path | None = None) -> dict | None:
    """Cerca, scarica la versione migliore, confronta (se c'e' chords.json) e ritorna i dati."""
    res = best(query)
    if not res:
        return None
    tab = fetch_tab(res["tab_url"])
    tab["query"] = query
    tab["ug_key"] = estimate_key(tab["unique_chords"])
    if chords_json and chords_json.exists():
        cj = json.loads(chords_json.read_text(encoding="utf-8"))
        our_chords = []
        for b in cj.get("bars", []):
            c = b.get("chord")
            if c and not c.upper().startswith("N") and c not in our_chords:
                our_chords.append(c)
        tab["our_key"] = cj.get("key", "?")
        tab["our_chords"] = our_chords
        tab["comparison"] = compare(our_chords, tab["unique_chords"])
    return tab


def render_report(tab: dict) -> str:
    lines = [
        "Ultimate Guitar - verifica della trascrizione",
        f"ricerca: {tab['query']!r}",
        f"versione scelta: {tab['song']} - {tab['artist']} (Chords v{tab.get('version')}, "
        f"{tab['rating']:.2f}/5 da {tab['votes']} voti)",
        f"URL: {tab['url']}",
        f"accordi UG: {len(tab['unique_chords'])} unici; tonalita stimata dagli accordi UG: {tab['ug_key']}",
    ]
    if tab.get("comparison"):
        c = tab["comparison"]
        ours = tab.get("our_chords", [])
        lines.append(f"nostra stima dall'audio: {tab.get('our_key', '?')}, "
                     f"{len(ours)} accordi unici nelle battute: {', '.join(ours)}")
        lines.append(
            f"confronto: trasponendo UG di {c['shift']:+d} semitoni -> "
            f"{c['root_overlap']}/{c['root_total']} fondamentali in comune, "
            f"{c['full_overlap']}/{c['full_total']} accordi con la stessa qualita'")
    lines.append("")
    lines.append("Accordi UG per sezione (senza testi):")
    for name, rows in tab["sections"]:
        lines.append(f"[{name}]")
        for row in rows:
            lines.append("  " + "  ".join(row))
    lines.append("")
    lines.append("Accordi unici UG: " + ", ".join(tab["unique_chords"]))
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="cerca accordi UG e confronta con chords.json")
    ap.add_argument("query")
    ap.add_argument("--out", default=".", help="cartella dove scrivere ug.txt")
    ap.add_argument("--chords-json", default=None, help="chords.json della pipeline")
    a = ap.parse_args()
    cj = Path(a.chords_json) if a.chords_json else None
    tab = analyse(a.query, cj)
    if not tab:
        print(f"[ultimate-guitar] nessuna versione Chords trovata per {a.query!r}")
        return 1
    rep = render_report(tab)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "ug.txt").write_text(rep, encoding="utf-8")
    print(rep)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
