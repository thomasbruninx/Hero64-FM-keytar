"""Portable user presets and local storage, separate from the factory maps."""

import json
from dataclasses import dataclass, replace
from uuid import uuid4

from .chords import DEFAULT_PRESET, PRESETS, ChordPreset
from .guitar_shapes import GuitarShape, chord_catalog

FORMAT = "hero64-chord-preset"
VERSION = 1
SETTINGS_PREFIX = "userPresets/"
ChordMap = tuple[tuple[int, ...], ...]
ShapeMap = tuple[GuitarShape | None, ...]
NO_SHAPES: ShapeMap = (None,) * 64


@dataclass(frozen=True)
class UserPreset(ChordPreset):
    defaults: ChordMap
    shapes: ShapeMap = NO_SHAPES
    default_shapes: ShapeMap = NO_SHAPES


def _name(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or not value.strip().isprintable():
        raise ValueError("Enter a preset name on a single line.")
    return value.strip()


def _notes(value: object) -> tuple[int, ...]:
    if not isinstance(value, list) or not all(type(note) is int and 0 <= note <= 127 for note in value):
        raise ValueError("Chord notes must be MIDI numbers from 0 to 127.")
    return tuple(sorted(set(value)))


def _chord_map(value: object) -> ChordMap:
    if not isinstance(value, list) or len(value) != 64:
        raise ValueError("A chord map must include 64 entries, starting with an empty entry for no frets.")
    chords = tuple(_notes(chord) for chord in value)
    if chords[0]:
        raise ValueError("The no-fret chord entry must be empty.")
    return chords


def _encode_shapes(shapes: ShapeMap) -> dict:
    return {str(mask): {"root": shape.root, "quality": shape.quality,
                        "frets": shape.frets, "fingers": shape.fingers}
            for mask, shape in enumerate(shapes) if shape is not None}


def _decode_shapes(value: object, chords: ChordMap) -> ShapeMap:
    if not isinstance(value, dict) or not value:
        return NO_SHAPES
    catalog = chord_catalog()
    shapes: list[GuitarShape | None] = [None] * 64
    for mask in range(1, 64):
        entry = value.get(str(mask))
        if not isinstance(entry, dict):
            continue
        root, quality, frets, fingers = (entry.get(field) for field in ("root", "quality", "frets", "fingers"))
        if not (isinstance(root, str) and isinstance(quality, str) and isinstance(frets, list)
                and len(frets) == 6 and all(type(fret) is int for fret in frets)
                and isinstance(fingers, list) and len(fingers) == 6
                and all(type(finger) is int for finger in fingers)):
            continue
        fret_positions, fingering = tuple(frets), tuple(fingers)
        shapes[mask] = next((shape for shape in catalog.get(root, {}).get(quality, ())
                             if shape.frets == fret_positions and shape.fingers == fingering
                             and shape.pitches == chords[mask]), None)
    return tuple(shapes)


def export_preset(preset: UserPreset) -> str:
    return json.dumps({
        "format": FORMAT,
        "version": VERSION,
        "name": preset.name,
        "chords": preset.chords,
        "defaults": preset.defaults,
        "shapes": _encode_shapes(preset.shapes),
        "defaultShapes": _encode_shapes(preset.default_shapes),
    }, ensure_ascii=False, indent=2) + "\n"


def import_preset(content: str) -> UserPreset:
    try:
        data = json.loads(content)
    except (ValueError, RecursionError) as exc:
        raise ValueError("This file is not valid preset JSON.") from exc
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("This file is not a Hero64 chord preset.")
    if type(data.get("version")) is not int or data["version"] != VERSION:
        raise ValueError("This Hero64 preset format version is unsupported.")
    name = _name(data.get("name"))
    chords = _chord_map(data.get("chords"))
    defaults = _chord_map(data["defaults"]) if "defaults" in data else chords
    shapes = _decode_shapes(data.get("shapes"), chords)
    default_shapes = _decode_shapes(data.get("defaultShapes"), defaults)
    if "defaults" not in data and "defaultShapes" not in data:
        default_shapes = shapes
    return UserPreset(name, chords, defaults, shapes, default_shapes)


class PresetLibrary:
    def __init__(self, settings):
        self.settings = settings
        self.users: dict[str, UserPreset] = {}
        for setting in settings.allKeys():
            if setting.startswith(SETTINGS_PREFIX):
                key = setting.removeprefix(SETTINGS_PREFIX)
                if key in PRESETS:
                    continue
                try:
                    self.users[key] = import_preset(settings.value(setting))
                except (TypeError, ValueError):
                    continue

        selected = settings.value("chordPreset", DEFAULT_PRESET)
        if not isinstance(selected, str):
            selected = DEFAULT_PRESET
        if not settings.value("factoryEditsMigrated", False, type=bool):
            selected = self._migrate_factory_edits(selected)
        self.selected = selected if selected in PRESETS or selected in self.users else DEFAULT_PRESET

    def _migrate_factory_edits(self, selected: str) -> str:
        for key, base in PRESETS.items():
            previous_key = "chords" if key == DEFAULT_PRESET else f"chordMaps/{key}"
            try:
                overrides = json.loads(self.settings.value(previous_key, "{}"))
            except (TypeError, ValueError):
                continue
            if not isinstance(overrides, dict):
                continue
            chords = list(base.chords)
            for mask in range(1, 64):
                if str(mask) in overrides:
                    try:
                        chords[mask] = _notes(overrides[str(mask)])
                    except ValueError:
                        continue
            if tuple(chords) != base.chords:
                copy_key = f"legacy-{key}"
                if copy_key not in self.users:
                    self._save(copy_key, UserPreset(self._unique_name(f"{base.name} (custom)"),
                                                    tuple(chords), base.chords))
                if key == selected:
                    selected = copy_key
        self.settings.setValue("chordPreset", selected)
        self.settings.setValue("factoryEditsMigrated", True)
        return selected

    def _unique_name(self, candidate: str) -> str:
        name = _name(candidate)
        existing = {preset.name.casefold() for preset in (*PRESETS.values(), *self.users.values())}
        unique = name
        counter = 2
        while unique.casefold() in existing:
            unique = f"{name} ({counter})"
            counter += 1
        return unique

    def _save(self, key: str, preset: UserPreset) -> None:
        self.settings.setValue(SETTINGS_PREFIX + key, export_preset(preset))
        self.users[key] = preset

    def add(self, preset: UserPreset) -> str:
        key = f"user-{uuid4().hex}"
        self._save(key, replace(preset, name=self._unique_name(preset.name)))
        return key

    def edit(self, key: str, chords: ChordMap, shapes: ShapeMap) -> None:
        preset = self.users.get(key)
        if preset is None or key in PRESETS:
            raise ValueError("Built-in presets are read-only.")
        self._save(key, replace(preset, chords=chords, shapes=shapes))

    def get(self, key: str) -> ChordPreset:
        if key in PRESETS:
            return PRESETS[key]
        return self.users[key]
