"""Standard-tuning guitar chord voicings bundled from chords-db."""

import json
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files

from .chords import parse_chord


@dataclass(frozen=True)
class GuitarShape:
    root: str
    quality: str
    frets: tuple[int, ...]  # Absolute frets. -1 is muted and 0 is open.
    fingers: tuple[int, ...]
    base_fret: int
    barres: tuple[int, ...]  # Absolute frets where the fingers form barres.
    notes: tuple[int, ...]  # MIDI pitches in string order.

    @property
    def tab(self) -> str:
        return "  ".join("×" if fret < 0 else str(fret) for fret in self.frets)

    @property
    def label(self) -> str:
        root = self.root.replace("#", "♯").replace("b", "♭")
        quality = f" {self.quality}" if self.quality in ("major", "minor") else self.quality
        return f"{root}{quality} · {self.tab}"

    @property
    def pitches(self) -> tuple[int, ...]:
        """One MIDI note per distinct pitch, as played by the keytar."""
        return tuple(sorted(set(self.notes)))


ChordCatalog = dict[str, dict[str, tuple[GuitarShape, ...]]]


@lru_cache(maxsize=1)
def chord_catalog() -> ChordCatalog:
    data = json.loads(files("hero64").joinpath("data", "guitar-chords.json").read_text(encoding="utf-8"))
    tuning = tuple(parse_chord(name)[0] for name in data["tunings"]["standard"])
    catalog: ChordCatalog = {root: {} for root in data["keys"]}
    for group in data["chords"].values():
        for chord in group:
            root, quality = chord["key"], chord["suffix"]
            positions = []
            for position in chord["positions"]:
                base = position["baseFret"]
                frets = tuple(fret + base - 1 if fret > 0 else fret for fret in position["frets"])
                notes = tuple(pitch + fret for pitch, fret in zip(tuning, frets) if fret >= 0)
                barres = tuple(fret + base - 1 for fret in position["barres"])
                positions.append(GuitarShape(root, quality, frets, tuple(position["fingers"]),
                                            base, barres, notes))
            catalog[root][quality] = tuple(positions)
    return catalog


@lru_cache(maxsize=1)
def _shape_index() -> dict[tuple[int, ...], GuitarShape]:
    ranked = {}
    for root, group in chord_catalog().items():
        root_pitch = parse_chord(f"{root}4")[0] % 12
        for quality, shapes in group.items():
            for shape in shapes:
                pitches = shape.pitches
                # Prefer root-position triads and low, open fingerings when several
                # shapes produce exactly the same pitches.
                rank = (pitches[0] % 12 != root_pitch, "/" in quality,
                        quality not in ("major", "minor"), shape.base_fret, 0 not in shape.frets)
                previous = ranked.get(pitches)
                if previous is None or rank < previous[0]:
                    ranked[pitches] = (rank, shape)
    return {pitches: shape for pitches, (_, shape) in ranked.items()}


def matching_shape(pitches: tuple[int, ...]) -> GuitarShape | None:
    """Find a catalog fingering for the exact MIDI pitches, including octaves."""
    return _shape_index().get(pitches)


@lru_cache(maxsize=1)
def _harmony_index() -> dict[frozenset[int], list[tuple[int, GuitarShape]]]:
    grouped = defaultdict(list)
    for root, group in chord_catalog().items():
        root_pitch = parse_chord(f"{root}4")[0] % 12
        for shapes in group.values():
            for shape in shapes:
                pitch_classes = frozenset(note % 12 for note in shape.notes)
                grouped[pitch_classes].append((root_pitch, shape))
    return grouped


def suggested_shape(pitches: tuple[int, ...]) -> GuitarShape | None:
    """Find a standard fingering with the same chord tones, regardless of octaves."""
    pitch_classes = frozenset(note % 12 for note in pitches)
    candidates = _harmony_index().get(pitch_classes)
    if not candidates:
        return None

    bass = min(pitches) % 12

    def rank(candidate: tuple[int, GuitarShape]) -> tuple:
        root, shape = candidate
        return (root != bass, min(shape.notes) % 12 != bass, "/" in shape.quality,
                shape.quality not in ("major", "minor"), shape.base_fret, 0 not in shape.frets)

    return min(candidates, key=rank)[1]
