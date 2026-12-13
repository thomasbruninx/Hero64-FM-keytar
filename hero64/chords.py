"""Built-in chord maps, note labels, and custom chord entries."""

import re
from dataclasses import dataclass

from .controller import DEFAULT_CHORDS, FRET_MASKS

PITCH_NAMES = ("C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B")
NATURAL_PITCHES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
DEFAULT_PRESET = "c-major"


@dataclass(frozen=True)
class ChordPreset:
    name: str
    chords: tuple[tuple[int, ...], ...]


def _voiced_preset(name: str, singles: tuple[tuple[int, ...], ...]) -> ChordPreset:
    chords = [()]
    for mask in range(1, 64):
        root, *additional = (index for index, bit in enumerate(FRET_MASKS) if mask & bit)
        chord = singles[root]
        # Extra fingers double different voices at the octave, preserving the harmony.
        upper_voices = set()
        for index in additional:
            octaves, voice = divmod(index - root - 1, len(chord))
            upper_voices.add(chord[voice] + 12 * (octaves + 1))
        chords.append(tuple(sorted(set(chord) | upper_voices)))
    return ChordPreset(name, tuple(chords))


PRESETS = {
    DEFAULT_PRESET: ChordPreset("C Major", DEFAULT_CHORDS),
    "a-minor": _voiced_preset("A Minor", (
        (57, 60, 64), (59, 62, 65), (60, 64, 67),
        (62, 65, 69), (64, 68, 71, 74), (65, 69, 72),
    )),
    "e-blues": _voiced_preset("E Blues", (
        (52, 56, 59, 62), (57, 61, 64, 67), (59, 63, 66, 69),
        (52, 56, 62, 66), (57, 61, 67, 71), (59, 63, 69, 73),
    )),
    "jazz-sevenths": _voiced_preset("Jazz Sevenths", (
        (50, 53, 57, 60), (55, 59, 62, 65), (60, 64, 67, 71),
        (57, 60, 64, 67), (53, 57, 60, 64), (52, 55, 59, 62),
    )),
    "power-chords": _voiced_preset("Power Chords", tuple(
        (root, root + 7) for root in (48, 50, 52, 53, 55, 57)
    )),
}


def note_name(note: int) -> str:
    return f"{PITCH_NAMES[note % 12]}{note // 12 - 1}"


def parse_chord(text: str) -> tuple[int, ...]:
    """Accept MIDI numbers and scientific pitch notation, with C4 at MIDI 60."""
    pitches = set()
    for part in re.split(r"[,\s]+", text.strip()):
        if not part:
            continue
        if re.fullmatch(r"[0-9]{1,3}", part):
            pitch = int(part)
        else:
            match = re.fullmatch(r"([A-Ga-g])([#b♯♭]?)(-?[0-9]{1,2})", part)
            if match is None:
                raise ValueError(f"{part!r} is not a note. Use names like C4 or MIDI numbers like 60.")
            letter, accidental, octave = match.groups()
            offset = {"#": 1, "♯": 1, "b": -1, "♭": -1, "": 0}[accidental]
            pitch = (int(octave) + 1) * 12 + NATURAL_PITCHES[letter.upper()] + offset
        if not 0 <= pitch <= 127:
            raise ValueError(f"{part!r} is outside MIDI's 0–127 note range.")
        pitches.add(pitch)
    return tuple(sorted(pitches))
