import json
import unittest
from dataclasses import replace

from hero64.chords import PRESETS
from hero64.guitar_shapes import chord_catalog
from hero64.presets import NO_SHAPES, UserPreset, export_preset, import_preset


class PresetFileTests(unittest.TestCase):
    def setUp(self):
        defaults = PRESETS["c-major"].chords
        chords = list(defaults)
        chords[1] = (48, 55, 62)
        chords[3] = ()
        self.preset = UserPreset("Octave ✦", tuple(chords), defaults)

    def test_roundtrip_preserves_custom_chords_mutes_and_reset_values(self):
        self.assertEqual(import_preset(export_preset(self.preset)), self.preset)

    def test_import_without_reset_values_uses_imported_chords(self):
        data = json.loads(export_preset(self.preset))
        del data["defaults"]
        self.assertEqual(import_preset(json.dumps(data)).defaults, self.preset.chords)

    def test_rejects_bad_formats_versions_and_chord_notes(self):
        for key, value in (("format", "other-app"), ("version", True), ("version", 2),
                           ("name", "\n"), ("chords", [[]] * 63), ("defaults", [[False]] * 64)):
            data = json.loads(export_preset(self.preset))
            data[key] = value
            with self.subTest(key=key, value=value[:1] if isinstance(value, list) else value):
                with self.assertRaises(ValueError):
                    import_preset(json.dumps(data))

    def test_rejects_a_nonempty_no_fret_chord(self):
        data = json.loads(export_preset(self.preset))
        data["chords"][0] = [60]
        with self.assertRaisesRegex(ValueError, "no-fret"):
            import_preset(json.dumps(data))

    def test_roundtrip_preserves_selected_and_reset_guitar_shapes(self):
        open_c, barre_c, *_ = chord_catalog()["C"]["major"]
        chords, defaults = list(self.preset.chords), list(self.preset.defaults)
        chords[1], defaults[1] = barre_c.pitches, open_c.pitches
        shapes, default_shapes = list(NO_SHAPES), list(NO_SHAPES)
        shapes[1], default_shapes[1] = barre_c, open_c
        preset = UserPreset("C shapes", tuple(chords), tuple(defaults), tuple(shapes), tuple(default_shapes))
        self.assertEqual(import_preset(export_preset(preset)), preset)

    def test_mismatched_shape_metadata_is_dropped_without_changing_notes(self):
        shapes = list(NO_SHAPES)
        shapes[1] = chord_catalog()["C"]["major"][0]
        preset = replace(self.preset, shapes=tuple(shapes))
        self.assertEqual(import_preset(export_preset(preset)), self.preset)

    def test_legacy_presets_load_without_guitar_shapes(self):
        data = json.loads(export_preset(self.preset))
        del data["shapes"], data["defaultShapes"]
        self.assertEqual(import_preset(json.dumps(data)), self.preset)
