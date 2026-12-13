import unittest

from hero64.chords import parse_chord
from hero64.guitar_shapes import chord_catalog, matching_shape, suggested_shape


class GuitarShapesTests(unittest.TestCase):
    def test_full_catalog_has_standard_tuning_shapes_for_all_twelve_roots(self):
        catalog = chord_catalog()
        self.assertEqual(len(catalog), 12)
        self.assertEqual(sum(len(shapes) for group in catalog.values() for shapes in group.values()), 3283)
        self.assertTrue(all({"major", "minor"} <= group.keys() for group in catalog.values()))

    def test_open_c_major_preserves_string_mutes_and_doubled_octaves(self):
        open_c = chord_catalog()["C"]["major"][0]
        self.assertEqual(open_c.frets, (-1, 3, 2, 0, 1, 0))
        self.assertEqual(open_c.notes, (48, 52, 55, 60, 64))
        self.assertEqual(open_c.fingers, (0, 3, 2, 0, 1, 0))

    def test_up_the_neck_shape_uses_absolute_fret_numbers_and_pitches(self):
        barre_c = chord_catalog()["C"]["major"][1]
        self.assertEqual(barre_c.base_fret, 3)
        self.assertEqual(barre_c.frets, (-1, 3, 5, 5, 5, 3))
        self.assertEqual(barre_c.barres, (3,))
        self.assertEqual(barre_c.notes, (48, 55, 60, 64, 67))

    def test_open_strings_stay_at_their_original_pitch_in_shifted_shapes(self):
        shape = next(shape for group in chord_catalog().values() for shapes in group.values()
                     for shape in shapes if shape.base_fret > 1 and shape.frets[0] == 0)
        self.assertEqual(shape.notes[0], 40)

    def test_open_c_is_recognized_from_previously_saved_pitches(self):
        open_c = chord_catalog()["C"]["major"][0]
        self.assertEqual(matching_shape((48, 52, 55, 60, 64)), open_c)

    def test_matching_requires_the_exact_voicing(self):
        self.assertIsNone(matching_shape((60, 64, 67)))
        self.assertIsNone(matching_shape(()))

    def test_suggests_standard_shapes_for_plain_triads(self):
        examples = (
            ("A3 C4 E4", "A", "minor", (-1, 0, 2, 2, 1, 0)),
            ("E3 G#3 B3", "E", "major", (0, 2, 2, 1, 0, 0)),
            ("C4 E4 G4", "C", "major", (-1, 3, 2, 0, 1, 0)),
            ("G3 B3 D4", "G", "major", (3, 2, 0, 0, 0, 3)),
            ("D4 F4 A4", "D", "minor", (-1, -1, 0, 2, 3, 1)),
            ("E3 G3 B3", "E", "minor", (0, 2, 2, 0, 0, 0)),
            ("F3 A3 C4", "F", "major", (1, 3, 3, 2, 1, 1)),
        )
        for notes, root, quality, frets in examples:
            with self.subTest(notes=notes):
                pitches = parse_chord(notes)
                shape = suggested_shape(pitches)
                self.assertIsNotNone(shape)
                self.assertEqual((shape.root, shape.quality, shape.frets), (root, quality, frets))
                self.assertEqual({note % 12 for note in shape.notes}, {note % 12 for note in pitches})

    def test_does_not_suggest_a_shape_with_different_chord_tones(self):
        self.assertIsNone(suggested_shape((36, 37, 38)))
        self.assertIsNone(suggested_shape(()))
