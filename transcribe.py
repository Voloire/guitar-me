"""Step 1 - Note transcription with Spotify Basic Pitch.

    python transcribe.py <audio> <out_dir>

Writes:
    <out_dir>/notes.mid    multi-note MIDI
    <out_dir>/notes.json   [{start, end, pitch, amp}, ...] (seconds, MIDI pitch)
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

# Default range = chitarra in accordatura standard (E2 = 40 .. E6+19 = 88), con margine.
MIN_FREQ = 75.0    # ~D2
MAX_FREQ = 1400.0  # ~F6


def midi_hz(m: float) -> float:
    return 440.0 * 2.0 ** ((m - 69) / 12.0)


def freq_range(open_strings: list[int], max_fret: int = 19) -> tuple[float, float]:
    """Range di frequenze da passare a Basic Pitch per una data accordatura."""
    lo = min(open_strings)
    hi = max(open_strings) + max_fret
    return midi_hz(lo) * 0.94, midi_hz(hi) * 1.03


def transcribe(audio_path: str | Path, out_dir: str | Path,
               onset_threshold: float = 0.5, frame_threshold: float = 0.3,
               minimum_note_length_ms: float = 60.0,
               min_freq: float | None = None, max_freq: float | None = None) -> list[dict]:
    from basic_pitch import ICASSP_2022_MODEL_PATH
    from basic_pitch.inference import predict

    audio_path = Path(audio_path).expanduser()
    out_dir = Path(out_dir).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    _, midi_data, note_events = predict(
        str(audio_path),
        ICASSP_2022_MODEL_PATH,
        onset_threshold=onset_threshold,
        frame_threshold=frame_threshold,
        minimum_note_length=minimum_note_length_ms,
        minimum_frequency=MIN_FREQ if min_freq is None else min_freq,
        maximum_frequency=MAX_FREQ if max_freq is None else max_freq,
        melodia_trick=True,
    )
    midi_path = out_dir / "notes.mid"
    midi_data.write(str(midi_path))

    notes = [
        {"start": round(float(s), 4), "end": round(float(e), 4),
         "pitch": int(p), "amp": round(float(a), 3)}
        for s, e, p, a, _bend in note_events
    ]
    notes.sort(key=lambda n: (n["start"], n["pitch"]))
    (out_dir / "notes.json").write_text(
        json.dumps({"audio": str(audio_path), "notes": notes}, indent=1), encoding="utf-8")

    print(f"[transcribe] {len(notes)} note in {time.time() - t0:.1f}s -> {midi_path}")
    return notes


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("audio")
    ap.add_argument("out_dir")
    ap.add_argument("--onset", type=float, default=0.5)
    ap.add_argument("--frame", type=float, default=0.3)
    ap.add_argument("--min-ms", type=float, default=60.0)
    ap.add_argument("--tuning", default=None, help="preset o 6 note (per il range di frequenze)")
    a = ap.parse_args()
    lo, hi = (None, None)
    if a.tuning:
        from tuning import parse_tuning
        lo, hi = freq_range(parse_tuning(a.tuning))
    transcribe(a.audio, a.out_dir, a.onset, a.frame, a.min_ms, lo, hi)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
