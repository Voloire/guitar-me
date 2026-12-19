"""Accordature (open strings, MIDI) e capotasto: parsing di specifiche e utilità.

    parse_tuning("standard" | "drop d" | "DADGAD" | "E-A-D-G-B-E" | "40,45,50,55,59,64") -> [40,45,50,55,59,64]

Le corde sono ordinate dalla 6a (più grave) alla 1a (più acuta).
"""
from __future__ import annotations

STD = [40, 45, 50, 55, 59, 64]  # E2 A2 D3 G3 B3 E4
MAX_FRET = 19

NOTE_PC = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5,
           "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}
PC_NAME = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

PRESETS: dict[str, list[int]] = {
    "standard": STD,
    "std": STD,
    "eadgbe": STD,
    "drop d": [38, 45, 50, 55, 59, 64],        # D2 A2 D3 G3 B3 E4
    "dadgad": [38, 45, 50, 55, 57, 62],        # D2 A2 D3 G3 A3 D4
    "open g": [38, 43, 50, 55, 59, 62],        # D2 G2 D3 G3 B3 D4
    "open d": [38, 45, 50, 54, 57, 62],        # D2 A2 D3 F#3 A3 D4
    "open e": [40, 47, 52, 56, 59, 64],        # E2 B2 E3 G#3 B3 E4
    "open c": [36, 43, 48, 52, 55, 60],        # C2 G2 C3 E3 G3 C4
    "drop c": [36, 43, 48, 53, 57, 62],        # C2 G2 C3 F3 A3 D4
    "drop c#": [37, 44, 49, 54, 58, 63],
    "drop b": [35, 42, 47, 52, 56, 61],
    "eb standard": [39, 44, 49, 54, 58, 63],   # mezza nota sotto
    "half step down": [39, 44, 49, 54, 58, 63],
    "eb": [39, 44, 49, 54, 58, 63],
    "d standard": [38, 43, 48, 53, 57, 62],    # un tono sotto
    "full step down": [38, 43, 48, 53, 57, 62],
    "c standard": [36, 41, 46, 51, 55, 60],
}

PRESET_LABELS = {
    "standard": "Standard E-A-D-G-B-E",
    "drop d": "Drop D (D-A-D-G-B-E)",
    "dadgad": "DADGAD",
    "open g": "Open G (D-G-D-G-B-D)",
    "open d": "Open D (D-A-D-F#-A-D)",
    "open e": "Open E (E-B-E-G#-B-E)",
    "open c": "Open C (C-G-C-E-G-C)",
    "drop c": "Drop C (C-G-C-F-A-D)",
    "drop c#": "Drop C# (C#-G#-C#-F#-A#-D#)",
    "drop b": "Drop B (B-F#-B-E-G#-C#)",
    "eb standard": "Eb standard (mezza nota sotto)",
    "d standard": "D standard (un tono sotto)",
    "c standard": "C standard",
}

_LOWER = {k.lower(): v for k, v in PRESETS.items()}


def _normalise_notes_text(text: str) -> str:
    return (text.replace("♯", "#").replace("♭", "b").replace("–", "-")
            .replace("—", "-").replace(" ", "-"))


def _nearest_midi(pc: int, ref: int) -> int:
    """MIDI più vicino a `ref` con classe di altezza `pc` (scarto max ±6)."""
    return ref + ((pc - ref + 6) % 12) - 6


def parse_tuning(spec: str | None) -> list[int]:
    """'standard' | preset | 'E-A-D-G-B-E' | 'DADGAD' | '40,45,50,55,59,64' -> 6 MIDI open strings."""
    if spec is None:
        return list(STD)
    s = spec.strip()
    if not s:
        return list(STD)
    for cand in (s.strip().lower(), _normalise_notes_text(s).lower()):
        if cand in _LOWER:
            return list(_LOWER[cand])
    # MIDI espliciti
    if all(t.strip().isdigit() for t in s.replace("-", ",").split(",") if t.strip()):
        nums = [int(t) for t in s.replace("-", ",").split(",") if t.strip()]
        if len(nums) == 6:
            return nums
        raise ValueError(f"servono 6 corde, trovate {len(nums)}: {spec!r}")
    # lista di note separate da - , / spazi  (oppure 'DADGAD' senza separatori)
    raw = _normalise_notes_text(s)
    tokens = [t for t in raw.replace(",", "-").replace("/", "-").split("-") if t]
    if len(tokens) == 1 and len(tokens[0]) == 6 and tokens[0].isalpha():
        tokens = list(tokens[0])
    tokens = [t[0].upper() + t[1:] for t in tokens]
    if len(tokens) != 6 or any(t not in NOTE_PC for t in tokens):
        raise ValueError(f"accordatura non riconosciuta: {spec!r}\n"
                         "  usa un preset (standard, drop d, dadgad, open g, open d, eb standard, ...) "
                         "oppure 6 note tipo 'D-A-D-G-A-D' o '40,45,50,55,59,64'")
    return [_nearest_midi(NOTE_PC[t], ref) for t, ref in zip(tokens, STD)]


def tuning_label(open_strings: list[int]) -> str:
    """Nome leggibile: preset se coincide, altrimenti le 6 note."""
    for key, label in PRESET_LABELS.items():
        if PRESETS[key] == open_strings:
            return label
    return "-".join(PC_NAME[m % 12] for m in open_strings)


def open_text(open_strings: list[int]) -> str:
    return "-".join(PC_NAME[m % 12] for m in open_strings)
