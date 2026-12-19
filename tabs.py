"""Step 3 - Guitar tablature rendering (accordatura configurabile, capotasto opzionale).

    python tabs.py <out_dir> [--tuning "E-A-D-G-B-E"|preset] [--capo 0]

Reads <out_dir>/notes.json and <out_dir>/chords.json, assigns every note cluster to
strings/frets with a small Viterbi/beam search (playability: fret span, hand movement),
quantises to a 16th-note grid built on the detected beats and writes:

    <out_dir>/tab.txt     ASCII tab, one bar per block, chord on top
    <out_dir>/tab.json    machine readable events

The tuning spec comes from tuning.py (presets or 6 note names). With a capo the fret
numbers are relative to the capo (capo fret = 0) and the sounding pitch is
open_string + capo + fret.
"""
from __future__ import annotations

import argparse
import itertools
import json
from pathlib import Path

from tuning import MAX_FRET, PC_NAME, STD, open_text, parse_tuning, tuning_label

MAX_SPAN = 4          # comfortable chord stretch
CLUSTER_GAP = 0.06    # seconds, notes closer than this are one cluster
SUB = 4               # subdivisions per beat (16ths in 4/4)
BELL = 60             # beam size in the DP

# "e B G D A E" per l'accordatura standard, in ordine 6a -> 1a
STD_LABELS = ["E", "A", "D", "G", "B", "e"]


def string_labels(open_strings: list[int]) -> list[str]:
    if open_strings == STD:
        return list(STD_LABELS)
    return [PC_NAME[m % 12] for m in open_strings]


def pitch_options(pitch: int, open_strings: list[int], capo: int) -> list[tuple[int, int]]:
    """(stringa 0..5 dalla 6a, tasto relativo al capo) che suonano `pitch`."""
    opts = []
    for s, op in enumerate(open_strings):
        f = pitch - (op + capo)
        if 0 <= f <= MAX_FRET:
            opts.append((s, f))
    return opts


def cluster_notes(notes: list[dict], open_strings: list[int], capo: int):
    lo = min(open_strings) + capo
    hi = max(open_strings) + capo + MAX_FRET
    usable, dropped = [], 0
    for n in notes:
        if n["pitch"] < lo or n["pitch"] > hi or n["end"] - n["start"] < 0.03:
            dropped += 1
            continue
        usable.append(n)
    usable.sort(key=lambda n: (n["start"], n["pitch"]))
    clusters: list[dict] = []
    for n in usable:
        if clusters and n["start"] - clusters[-1]["time"] <= CLUSTER_GAP:
            c = clusters[-1]
            if n["pitch"] not in c["pitches"]:
                c["pitches"].append(n["pitch"])
            else:
                idx = c["pitches"].index(n["pitch"])
                if n["amp"] > c["amps"][idx]:
                    c["amps"][idx] = n["amp"]
        else:
            clusters.append({"time": n["start"], "pitches": [n["pitch"]], "amps": [n["amp"]]})
    for c in clusters:
        c["pitches"].sort()
    return clusters, dropped


def voicings_for(pitches: list[int], open_strings: list[int], capo: int) -> list[dict]:
    """All playable fingerings for one cluster, sorted by intrinsic cost."""
    if not pitches:
        return []
    per_note = [pitch_options(p, open_strings, capo) for p in pitches]
    if any(not o for o in per_note):
        return []
    out = []
    for combo in itertools.product(*per_note):
        strings = [s for s, _ in combo]
        if len(set(strings)) != len(strings):
            continue
        frets = [f for _, f in combo]
        span = max(frets) - min(frets) if len(frets) > 1 else 0
        if span > MAX_SPAN:
            continue
        mean_fret = sum(frets) / len(frets)
        cost = 0.8 * span + 0.12 * mean_fret
        if len(pitches) > 1 and strings[0] > 2:
            cost += 0.4
        out.append({"strings": tuple(strings), "frets": tuple(frets),
                    "span": span, "mean_fret": mean_fret, "cost": cost})
    out.sort(key=lambda v: v["cost"])
    return out[:40]


def assign_fingerings(clusters: list[dict], open_strings: list[int], capo: int) -> list[dict]:
    """Beam-search over clusters: keeps playable, positionally smooth fingerings."""
    prev: list[dict] = []
    history: list[list[dict]] = []
    for c in clusters:
        vos = voicings_for(c["pitches"], open_strings, capo)
        if not vos:
            history.append(prev)
            continue
        cur: list[dict] = []
        for v in vos:
            if not prev:
                cur.append({"v": v, "total": v["cost"], "back": None})
                continue
            best_prev, best_score = None, 1e18
            for st in prev:
                pv = st["v"]
                t = (0.35 * abs(pv["mean_fret"] - v["mean_fret"])
                     + 0.05 * abs(pv["span"] - v["span"])
                     + 0.25 * len(set(pv["strings"]) ^ set(v["strings"])))
                sc = st["total"] + v["cost"] + t
                if sc < best_score:
                    best_score, best_prev = sc, st
            cur.append({"v": v, "total": best_score, "back": best_prev})
        cur.sort(key=lambda s: s["total"])
        prev = cur[:BELL]
        history.append(prev)
    chosen: list[dict | None] = [None] * len(clusters)
    if not prev:
        return chosen
    node = prev[0]
    for i in range(len(clusters) - 1, -1, -1):
        if not clusters[i]["pitches"]:
            continue
        chosen[i] = node["v"] if node else None
        node = node["back"] if node else None
        if node is None:
            for j in range(i - 1, -1, -1):
                vos = voicings_for(clusters[j]["pitches"], open_strings, capo)
                chosen[j] = vos[0] if vos else None
            break
    return chosen


def build_grid(beat_times: list[float], last_time: float) -> tuple[list[float], float]:
    bt = list(beat_times)
    if len(bt) < 2:
        bt = [0.0, 0.5]
    period = (bt[-1] - bt[0]) / (len(bt) - 1)
    if period <= 0:
        period = 0.5
    while bt[-1] < last_time + period * 0.5:
        bt.append(bt[-1] + period)
    grid: list[float] = []
    for i in range(len(bt) - 1):
        a, b = bt[i], bt[i + 1]
        for k in range(SUB):
            grid.append(a + (b - a) * k / SUB)
    grid.append(bt[-1])
    return grid, period


def render_tab(notes: list[dict], beat_times: list[float], bars_chords: list[dict],
               beats_per_bar: int = 4, open_strings: list[int] | None = None,
               capo: int = 0) -> tuple[str, dict]:
    open_strings = list(open_strings) if open_strings else list(STD)
    labels = string_labels(open_strings)
    clusters, dropped = cluster_notes(notes, open_strings, capo)
    tun = f"{open_text(open_strings)} ({tuning_label(open_strings)})"
    capo_txt = f"capo al tasto {capo}, tasti relativi al capo" if capo else "nessun capo"
    if not clusters:
        head = f"# Accordatura: {tun} - {capo_txt}\n"
        return head + "Nessuna nota suonabile con questa accordatura.\n", {"events": [], "dropped": dropped, "bars": 0}
    fingerings = assign_fingerings(clusters, open_strings, capo)
    last_time = max(c["time"] for c in clusters)
    grid, period = build_grid(beat_times, last_time)
    cols_per_bar = beats_per_bar * SUB
    n_bars = (len(grid) - 1 + cols_per_bar - 1) // cols_per_bar
    slots: list[list[dict[int, int]]] = [[{} for _ in range(cols_per_bar)] for _ in range(n_bars)]

    events = []
    for c, v in zip(clusters, fingerings):
        if not v:
            continue
        ci = min(range(len(grid)), key=lambda i: abs(grid[i] - c["time"]))
        bar, col = divmod(ci, cols_per_bar)
        if bar >= n_bars:
            bar, col = n_bars - 1, cols_per_bar - 1
        steps = 0
        while any(s in slots[bar][col] for s in v["strings"]) and steps < cols_per_bar * 2:
            col += 1
            if col >= cols_per_bar:
                col = 0
                bar += 1
                if bar >= n_bars:
                    slots.append([{} for _ in range(cols_per_bar)])
                    n_bars += 1
            steps += 1
        for s, f in zip(v["strings"], v["frets"]):
            slots[bar][col][s] = f
        events.append({
            "time": round(c["time"], 3), "bar": bar + 1, "col": col,
            "notes": [{"string": 6 - s, "fret": f} for s, f in zip(v["strings"], v["frets"])],
        })

    lines: list[str] = []
    for b in range(n_bars):
        chord = bars_chords[b]["chord"] if b < len(bars_chords) else ""
        beats_ch = bars_chords[b]["chords"] if b < len(bars_chords) else []
        label = chord
        if beats_ch and len(set(beats_ch)) > 1:
            label = " > ".join(beats_ch)
        width = cols_per_bar * 3 + 6
        lines.append(f"Bar {b + 1:>3}  [{label}]".ljust(max(width, len(label) + 12)))
        rows = {s: [] for s in range(6)}
        for col in range(cols_per_bar):
            cell = slots[b][col]
            for s in range(6):
                tok = str(cell[s]) if s in cell else ""
                rows[s].append("-" * (3 - len(tok)) + tok if tok else "---")
        for s in range(5, -1, -1):  # high e on top
            lines.append(f"{labels[s]}|{''.join(rows[s])}|")
        lines.append("")
    header = (f"# Tablatura automatica - accordatura {tun}, {capo_txt}\n"
              f"# Griglia 1/16, {beats_per_bar}/4 assunto, {n_bars} battute\n"
              f"# Note usate: {sum(len(c['pitches']) for c in clusters)}  "
              f"scartate: {dropped}\n\n")
    return header + "\n".join(lines), {
        "events": events, "dropped": dropped, "bars": n_bars,
        "tuning": open_strings, "tuning_label": tuning_label(open_strings), "capo": capo,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="ASCII guitar tab from notes.json")
    ap.add_argument("out_dir")
    ap.add_argument("--tuning", default=None, help="preset o 6 note (default standard)")
    ap.add_argument("--capo", type=int, default=0, help="capotasto in tasti (0 = nessuno)")
    a = ap.parse_args()
    out = Path(a.out_dir)
    open_strings = parse_tuning(a.tuning)
    notes = json.loads((out / "notes.json").read_text(encoding="utf-8"))["notes"]
    chords = json.loads((out / "chords.json").read_text(encoding="utf-8"))
    tab, meta = render_tab(notes, chords["beat_times"], chords["bars"], chords.get("beats_per_bar", 4),
                           open_strings, a.capo)
    (out / "tab.txt").write_text(tab, encoding="utf-8")
    (out / "tab.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"[tabs] {meta['bars']} battute, {len(meta['events'])} eventi -> {out / 'tab.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
