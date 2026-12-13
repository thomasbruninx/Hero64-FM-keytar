import unittest

from hero64.chords import DEFAULT_PRESET, PRESETS, note_name, parse_chord
from hero64.controller import DEFAULT_CHORDS, GuitarState, Keytar, Mapping, decode_report


def guitar(frets=0, strum=0, whammy=128, hat=15, hero_power=False, pause=False):
    return GuitarState(frets, strum, whammy, hat, hero_power, pause)


class ReportTests(unittest.TestCase):
    def test_decodes_combined_input(self):
        packet = bytes.fromhex("13 03 04 80 ff 80 ff") + bytes(20)
        self.assertEqual(decode_report(packet), guitar(0x13, 1, 255, 4, True, True))

    def test_ghtv_bit_is_distinct_from_pause(self):
        packet = bytes.fromhex("00 04 0f 80 80 80 80") + bytes(20)
        self.assertEqual(decode_report(packet), guitar())

    def test_rejects_incomplete_report(self):
        self.assertIsNone(decode_report(bytes(26)))


class KeytarTests(unittest.TestCase):
    def setUp(self):
        self.messages = []
        self.keytar = Keytar(self.messages.append, Mapping())

    def test_chord_releases_individual_frets_and_retriggers(self):
        self.keytar.update(guitar(0x11))
        self.keytar.update(guitar(0x11, 1))
        self.keytar.update(guitar(0x11, 1))
        self.keytar.update(guitar(0x10))
        self.keytar.update(guitar(0x10, -1))
        self.keytar.update(guitar())
        self.assertEqual(self.messages, [
            [0x90, 60, 100], [0x90, 64, 100],
            [0x80, 60, 0],
            [0x80, 64, 0], [0x90, 64, 100],
            [0x80, 64, 0],
        ])

    def test_tap_mode_transposes_held_frets_once_per_octave_press(self):
        self.keytar = Keytar(self.messages.append, Mapping(mode="tap", channel=16))
        self.keytar.update(guitar(0x02))
        self.keytar.update(guitar(0x02, hat=0))
        self.keytar.update(guitar(0x02, hat=0))
        self.keytar.update(guitar())
        self.assertEqual(self.messages, [
            [0x9F, 62, 100], [0x8F, 62, 0],
            [0x9F, 74, 100], [0x8F, 74, 0],
        ])

    def test_open_note_ends_when_strum_returns_to_center(self):
        self.keytar = Keytar(self.messages.append, Mapping(open_note=48))
        self.keytar.update(guitar(strum=-1))
        self.keytar.update(guitar())
        self.assertEqual(self.messages, [[0x90, 48, 100], [0x80, 48, 0]])

    def test_expression_and_reset(self):
        self.keytar.update(guitar(1, 1, 255, hero_power=True))
        self.keytar.reset()
        self.keytar.reset()
        self.assertEqual(self.messages, [
            [0xE0, 127, 127], [0xB0, 1, 127], [0x90, 60, 100],
            [0x80, 60, 0], [0xE0, 0, 64], [0xB0, 1, 0],
        ])

    def test_inverted_whammy_calibration(self):
        self.keytar = Keytar(self.messages.append, Mapping(whammy_rest=210, whammy_full=30))
        self.keytar.update(guitar(whammy=210))
        self.keytar.update(guitar(whammy=30))
        self.keytar.update(guitar(whammy=210))
        self.assertEqual(self.messages, [[0xE0, 127, 127], [0xE0, 0, 64]])

    def test_strummed_chord_uses_the_exact_grip_and_releases_as_a_unit(self):
        chords = list(DEFAULT_CHORDS)
        chords[0x03] = (48, 55, 62)
        self.keytar.configure(Mapping(auto_chord=True, chords=tuple(chords)))
        self.keytar.update(guitar(0x03))
        self.keytar.update(guitar(0x03, strum=1))
        self.keytar.update(guitar(0x03))
        self.keytar.update(guitar(0x01))
        self.assertEqual(self.messages, [
            [0x90, 48, 100], [0x90, 55, 100], [0x90, 62, 100],
            [0x80, 48, 0], [0x80, 55, 0], [0x80, 62, 0],
        ])

    def test_tap_chord_waits_for_a_complete_grip_and_releases_immediately(self):
        self.keytar.configure(Mapping(mode="tap", auto_chord=True, chord_settle_ms=45))
        self.keytar.update(guitar(0x01), now=1.00)
        self.keytar.update(guitar(0x03), now=1.03)
        self.keytar.update(guitar(0x03), now=1.07)
        self.assertEqual(self.messages, [])
        self.keytar.update(guitar(0x03), now=1.08)
        self.keytar.update(guitar(), now=1.09)
        chord = DEFAULT_CHORDS[0x03]
        self.assertEqual(self.messages, [[0x90, n, 100] for n in chord] + [
            [0x80, n, 0] for n in chord
        ])

    def test_changing_channel_and_mode_releases_the_old_channel(self):
        self.keytar.update(guitar(0x01, strum=1))
        self.keytar.configure(Mapping(mode="tap", auto_chord=True, channel=2, chord_settle_ms=0))
        self.keytar.update(guitar(0x01, strum=1))
        self.assertEqual(self.messages, [
            [0x90, 60, 100], [0x80, 60, 0],
            [0x91, 60, 100], [0x91, 64, 100], [0x91, 67, 100],
        ])

    def test_tap_hold_ignores_partial_and_complete_fret_release(self):
        self.keytar.configure(Mapping(mode="tap", auto_chord=True, hold_notes=True))
        first, second = DEFAULT_CHORDS[0x03], DEFAULT_CHORDS[0x04]
        self.keytar.update(guitar(0x01), now=1.00)
        self.keytar.update(guitar(0x03), now=1.03)
        self.keytar.update(guitar(0x03), now=1.10)
        self.keytar.update(guitar(0x02), now=1.15)
        self.keytar.update(guitar(0x02), now=1.30)
        self.keytar.update(guitar(), now=1.35)
        self.assertEqual(self.messages, [[0x90, note, 100] for note in first])
        self.keytar.update(guitar(0x04), now=1.40)
        self.keytar.update(guitar(0x04), now=1.50)
        self.assertEqual(self.messages, [[0x90, note, 100] for note in first]
                         + [[0x80, note, 0] for note in first]
                         + [[0x90, note, 100] for note in second])

    def test_tap_hold_can_retrigger_the_same_note_and_release_it_while_held(self):
        self.keytar.configure(Mapping(mode="tap", hold_notes=True))
        self.keytar.update(guitar(1))
        self.keytar.update(guitar())
        self.keytar.update(guitar(1))
        self.keytar.release_notes()
        self.keytar.update(guitar(1))
        self.assertEqual(self.messages, [
            [0x90, 60, 100], [0x80, 60, 0],
            [0x90, 60, 100], [0x80, 60, 0],
        ])

    def test_strum_hold_changes_notes_only_on_a_new_strum(self):
        self.keytar.configure(Mapping(hold_notes=True))
        self.keytar.update(guitar(1, strum=1))
        self.keytar.update(guitar())
        self.keytar.update(guitar(2))
        self.assertEqual(self.messages, [[0x90, 60, 100]])
        self.keytar.update(guitar(2, strum=-1))
        self.keytar.update(guitar())
        self.keytar.update(guitar(strum=1))
        self.assertEqual(self.messages, [
            [0x90, 60, 100], [0x80, 60, 0], [0x90, 62, 100], [0x80, 62, 0],
        ])

    def test_enabling_hold_keeps_active_notes_and_disabling_it_releases_them(self):
        self.keytar.configure(Mapping(mode="tap"))
        self.keytar.update(guitar(1))
        self.keytar.configure(Mapping(mode="tap", hold_notes=True))
        self.keytar.update(guitar())
        self.assertEqual(self.messages, [[0x90, 60, 100]])
        self.keytar.configure(Mapping(mode="tap"))
        self.assertEqual(self.messages, [[0x90, 60, 100], [0x80, 60, 0]])

    def test_reset_clears_held_notes_on_their_midi_channel(self):
        self.keytar.configure(Mapping(mode="tap", hold_notes=True, channel=3))
        self.keytar.update(guitar(1))
        self.keytar.update(guitar())
        self.keytar.reset()
        self.assertEqual(self.messages, [[0x92, 60, 100], [0x82, 60, 0]])

    def test_pause_releases_a_latched_chord_and_cancels_pending_taps(self):
        self.keytar.configure(Mapping(mode="tap", auto_chord=True, hold_notes=True))
        self.keytar.update(guitar(1), now=1.00)
        self.keytar.update(guitar(1), now=1.08)
        self.keytar.update(guitar(), now=1.10)
        self.keytar.update(guitar(2), now=1.12)
        self.keytar.update(guitar(2, pause=True), now=1.13)
        self.keytar.update(guitar(2, pause=True), now=1.20)
        self.keytar.update(guitar(2), now=1.30)
        chord = DEFAULT_CHORDS[1]
        self.assertEqual(self.messages, [[0x90, note, 100] for note in chord]
                         + [[0x80, note, 0] for note in chord])

    def test_pause_press_wins_over_a_simultaneous_strum(self):
        self.keytar.configure(Mapping(hold_notes=True))
        self.keytar.update(guitar(1, strum=1))
        self.keytar.update(guitar(), now=1.0)
        self.keytar.update(guitar(2, strum=-1, pause=True))
        self.keytar.update(guitar(2, strum=-1))
        self.keytar.update(guitar())
        self.keytar.update(guitar(2, strum=1))
        self.assertEqual(self.messages, [[0x90, 60, 100], [0x80, 60, 0], [0x90, 62, 100]])

    def test_pause_does_not_interrupt_regular_tap_mode(self):
        self.keytar.configure(Mapping(mode="tap"))
        self.keytar.update(guitar(1))
        self.keytar.update(guitar(1, pause=True))
        self.assertEqual(self.messages, [[0x90, 60, 100]])


class ChordMapTests(unittest.TestCase):
    def test_every_nonempty_grip_has_a_default_chord(self):
        self.assertEqual(len(DEFAULT_CHORDS), 64)
        self.assertEqual(DEFAULT_CHORDS[0], ())
        self.assertTrue(all(len(chord) >= 3 for chord in DEFAULT_CHORDS[1:]))

    def test_presets_cover_every_grip_and_keep_the_original_c_major_map(self):
        self.assertEqual(PRESETS[DEFAULT_PRESET].chords, DEFAULT_CHORDS)
        for key, preset in PRESETS.items():
            with self.subTest(preset=key):
                self.assertEqual(len(preset.chords), 64)
                self.assertEqual(preset.chords[0], ())
                self.assertTrue(all(len(chord) >= 2 for chord in preset.chords[1:]))
                self.assertTrue(all(0 <= note <= 127 for chord in preset.chords for note in chord))

    def test_blues_and_jazz_put_common_progressions_on_the_first_three_frets(self):
        first_three = (0x01, 0x02, 0x10)
        blues = PRESETS["e-blues"].chords
        jazz = PRESETS["jazz-sevenths"].chords
        self.assertEqual(tuple(blues[mask] for mask in first_three),
                         ((52, 56, 59, 62), (57, 61, 64, 67), (59, 63, 66, 69)))
        self.assertEqual(tuple(jazz[mask] for mask in first_three),
                         ((50, 53, 57, 60), (55, 59, 62, 65), (60, 64, 67, 71)))

    def test_power_chord_combinations_only_stack_octaves_and_fifths(self):
        for chord in PRESETS["power-chords"].chords[1:]:
            self.assertEqual({(note - chord[0]) % 12 for note in chord}, {0, 7})

    def test_manual_chord_entry_accepts_names_numbers_and_mute(self):
        self.assertEqual(parse_chord("C4, 64, Gb4 67 C4"), (60, 64, 66, 67))
        self.assertEqual(parse_chord(""), ())
        self.assertEqual(tuple(parse_chord(note_name(note))[0] for note in range(128)),
                         tuple(range(128)))
        for invalid in ("128", "C10", "H4"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_chord(invalid)
