"""Step 2 - Tempo, key and chord estimation from the transcribed notes.

    python chords.py <out_dir>

Reads <out_dir>/notes.json (from transcribe.py), tracks beats on the original audio
(path stored in notes.json) and runs a template + Viterbi chord recogniser on a
note-derived chroma (cleaner than raw audio chroma for solo fingerstyle guitar).

Writes:
    <out_dir>/chords.json  tempo, key, beats, per-beat and per-bar chords
    <out_dir>/chords.txt   human readable bar chart
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

QUALITIES: dict[str, list[int]] = {
    "": [0, 4, 7],
    "m": [0, 3, 7],
    "7": [0, 4, 7, 10],
    "maj7": [0, 4, 7, 11],
    "m7": [0, 3, 7, 10],
    "m7b5": [0, 3, 6, 10],
    "dim": [0, 3, 6],
    "aug": [0, 4, 8],
    "sus4": [0, 5, 7],
    "sus2": [0, 2, 7],
}

# Krumhansl-Schmuckler key profiles
MAJ_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MIN_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def build_templates() -> tuple[list[tuple[int, str]], np.ndarray]:
    chords: list[tuple[int, str]] = []
    rows: list[np.ndarray] = []
    for root in range(12):
        for q, intervals in QUALITIES.items():
            v = np.zeros(12)
            for i in intervals:
                v[(root + i) % 12] = 1.0
            v[root] = 1.4          # bass note counts more in a strummed/plucked chord
            rows.append(v / np.linalg.norm(v))
            chords.append((root, q))
    return chords, np.vstack(rows)


def notes_chroma(notes: list[dict], frame_times: np.ndarray) -> np.ndarray:
    """12 x T chroma: each active note contributes amp * overlap to its pitch class."""
    chroma = np.zeros((12, len(frame_times)))
    if len(frame_times) == 0:
        return chroma
    t0, t1 = frame_times[0], frame_times[-1]
    dt = frame_times[1] - frame_times[0] if len(frame_times) > 1 else 0.01
    for n in notes:
        if n["end"] < t0 or n["start"] > t1 or n["pitch"] > 84:
            continue
        a = max(n["start"], t0)
        b = min(n["end"], t1)
        if b <= a:
            continue
        i0 = int((a - t0) / dt)
        i1 = max(i0 + 1, int(round((b - t0) / dt)))
        i1 = min(i1, len(frame_times))
        w = n["amp"] * max(0.25, (b - a))  # longer notes weigh more, but not linearly
        chroma[n["pitch"] % 12, i0:i1] += w
    return chroma


def detect_key(global_chroma: np.ndarray) -> tuple[str, str, float]:
    best = ("C", "major", -2.0)
    g = global_chroma - global_chroma.mean()
    for root in range(12):
        for name, prof in (("major", MAJ_PROFILE), ("minor", MIN_PROFILE)):
            p = np.roll(prof, root)
            p = p - p.mean()
            denom = np.linalg.norm(g) * np.linalg.norm(p)
            corr = float(np.dot(g, p) / denom) if denom > 1e-9 else 0.0
            if corr > best[2]:
                best = (NOTE_NAMES[root], name, corr)
    return best


def viterbi_chords(beat_chroma: np.ndarray, chords: list[tuple[int, str]],
                   templates: np.ndarray, key_root: int, is_major: bool,
                   change_penalty: float = 0.12) -> list[tuple[int, str]]:
    """beat_chroma: 12 x B normalised-ish chroma per beat."""
    b = beat_chroma.shape[1]
    if b == 0:
        return []
    norms = np.linalg.norm(beat_chroma, axis=0)
    nz = norms > 1e-9
    E = np.zeros((len(chords), b))
    if nz.any():
        E[:, nz] = templates @ (beat_chroma[:, nz] / norms[nz])
    # diatonic bonus: chords whose notes belong to the key scale
    scale = [0, 2, 4, 5, 7, 9, 11] if is_major else [0, 2, 3, 5, 7, 8, 10]
    scale_pc = {(key_root + i) % 12 for i in scale}
    for ci, (root, q) in enumerate(chords):
        pc = {(root + i) % 12 for i in QUALITIES[q]}
        if q in ("", "m", "maj7", "m7", "7") and pc <= scale_pc:
            E[ci, :] += 0.05
    # complexity prior
    for ci, (root, q) in enumerate(chords):
        E[ci, :] -= 0.01 * len(QUALITIES[q])

    score = E[:, 0].copy()
    back = np.zeros((len(chords), b), dtype=np.int32)
    idx = np.arange(len(chords))
    for t in range(1, b):
        trans = score[:, None] - change_penalty * (1 - np.eye(len(chords)))
        best_prev = np.argmax(trans, axis=0)
        score = trans[best_prev, idx] + E[:, t]
        back[:, t] = best_prev
    path = np.zeros(b, dtype=np.int32)
    path[-1] = int(np.argmax(score))
    for t in range(b - 1, 0, -1):
        path[t - 1] = back[path[t], t]
    return [chords[i] for i in path]


def chord_name(ch: tuple[int, str] | None) -> str:
    if ch is None:
        return "N.C."
    return NOTE_NAMES[ch[0]] + ch[1]


def estimate(notes_json: Path, beats_per_bar: int = 4) -> dict:
    data = json.loads(notes_json.read_text(encoding="utf-8"))
    notes = data["notes"]
    audio_path = data.get("audio")

    import librosa

    y, sr = librosa.load(audio_path, sr=22050, mono=True)
    duration = len(y) / sr

    # --- tempo + beats -----------------------------------------------------
    hop = 512
    onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
    tempo, beat_frames = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr,
                                                 hop_length=hop, trim=False)
    tempo = float(np.atleast_1d(tempo)[0])
    beat_times = librosa.frames_to_time(beat_frames, sr=sr, hop_length=hop)
    beat_times = np.asarray(beat_times)
    if len(beat_times) < 2:
        beat_times = np.array([0.0, duration])

    # --- note chroma -------------------------------------------------------
    dt = 0.02
    frame_times = np.arange(0, duration, dt)
    chroma = notes_chroma(notes, frame_times)

    # per-beat chroma (average over the beat interval)
    beat_chroma = np.zeros((12, len(beat_times)))
    for i, t in enumerate(beat_times):
        t_next = beat_times[i + 1] if i + 1 < len(beat_times) else duration
        i0 = int(t / dt)
        i1 = max(i0 + 1, int(t_next / dt))
        seg = chroma[:, i0:i1]
        if seg.size:
            beat_chroma[:, i] = seg.mean(axis=1)

    # global chroma for key detection
    glob = chroma.mean(axis=1) if chroma.size else np.zeros(12)
    key_name, key_mode, key_corr = detect_key(glob)
    key_root = NOTE_NAMES.index(key_name)

    chords, templates = build_templates()
    path = viterbi_chords(beat_chroma, chords, templates, key_root, key_mode == "major")

    # silence per beat -> N.C.
    beat_energy = beat_chroma.sum(axis=0)
    energy_thr = max(1e-6, 0.02 * float(beat_energy.max() or 1.0))
    seq: list[tuple[int, str] | None] = [None if beat_energy[i] < energy_thr else p
                                         for i, p in enumerate(path)]

    per_beat = [{"time": round(float(t), 2), "chord": chord_name(c)} for t, c in zip(beat_times, seq)]

    # --- bar-level chords ---------------------------------------------------
    # Fingerstyle note chroma is noisy beat by beat: average the chroma over the
    # whole bar and run a second, slower Viterbi on a reduced vocabulary.
    core_quals = {"": [0, 4, 7], "m": [0, 3, 7], "7": [0, 4, 7, 10],
                  "m7": [0, 3, 7, 10], "maj7": [0, 4, 7, 11], "dim": [0, 3, 6]}
    bar_chords: list[tuple[int, str]] = []
    bar_templates = []
    for root in range(12):
        for q, intervals in core_quals.items():
            v = np.zeros(12)
            for i in intervals:
                v[(root + i) % 12] = 1.0
            v[root] = 1.4
            bar_templates.append(v / np.linalg.norm(v))
            bar_chords.append((root, q))
    bar_templates = np.vstack(bar_templates)

    n_bars = (len(beat_times) + beats_per_bar - 1) // beats_per_bar
    bar_chroma = np.zeros((12, n_bars))
    for bi in range(n_bars):
        lo, hi = bi * beats_per_bar, min((bi + 1) * beats_per_bar, len(beat_times))
        seg = beat_chroma[:, lo:hi]
        # weight each beat by its energy so quiet beats do not dominate
        w = seg.sum(axis=0, keepdims=True)
        bar_chroma[:, bi] = (seg * w).sum(axis=1) / max(float(w.sum()), 1e-9)
    bar_energy = bar_chroma.sum(axis=0)
    bar_seq = viterbi_chords(bar_chroma, bar_chords, bar_templates, key_root,
                             key_mode == "major", change_penalty=0.30)

    bars: list[dict] = []
    for bi in range(n_bars):
        chunk = [chord_name(c) for c in seq[bi * beats_per_bar:(bi + 1) * beats_per_bar]]
        # if fewer than 2 beats of the bar carry signal, prefer the smoothed bar chord
        bar_chord = chord_name(bar_seq[bi]) if bar_energy[bi] >= energy_thr * beats_per_bar * 0.3 else "N.C."
        bars.append({
            "bar": bi + 1,
            "start": round(float(beat_times[min(bi * beats_per_bar, len(beat_times) - 1)]), 2),
            "chords": chunk,
            "chord": bar_chord,
        })

    return {
        "tempo": round(tempo, 1),
        "beats_per_bar": beats_per_bar,
        "key": f"{key_name} {key_mode}",
        "key_corr": round(key_corr, 3),
        "duration": round(duration, 2),
        "beat_times": [round(float(t), 3) for t in beat_times],
        "per_beat": per_beat,
        "bars": bars,
    }


def render_text(res: dict) -> str:
    lines = [
        f"Tonalita stimata : {res['key']} (corr {res['key_corr']})",
        f"BPM              : {res['tempo']}",
        f"Metro            : {res['beats_per_bar']}/4 (assunto)",
        f"Durata           : {res['duration']} s",
        "",
        "Accordi per battuta:",
    ]
    row = []
    for b in res["bars"]:
        row.append(f"{b['bar']:>3}: {b['chord']:<7}")
        if len(row) == 4:
            lines.append("  ".join(row))
            row = []
    if row:
        lines.append("  ".join(row))
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="tempo / key / chords from notes.json")
    ap.add_argument("out_dir")
    ap.add_argument("--beats-per-bar", type=int, default=4)
    a = ap.parse_args()
    out = Path(a.out_dir)
    res = estimate(out / "notes.json", a.beats_per_bar)
    (out / "chords.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    txt = render_text(res)
    (out / "chords.txt").write_text(txt, encoding="utf-8")
    print("[chords] " + txt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
