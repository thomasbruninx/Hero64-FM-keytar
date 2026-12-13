"""Decode receiver reports and translate changes into MIDI channel messages."""

import time
from collections.abc import Callable
from dataclasses import dataclass, replace

FRET_NAMES = ("White 1", "Black 1", "White 2", "Black 2", "White 3", "Black 3")
FRET_MASKS = (0x01, 0x02, 0x10, 0x04, 0x20, 0x08)
DEFAULT_NOTES = (60, 62, 64, 65, 67, 69)
DEFAULT_CHORD_SETTLE_MS = 45


def fret_names(mask: int) -> str:
    return " + ".join(name for name, bit in zip(FRET_NAMES, FRET_MASKS) if mask & bit)


def _default_chords() -> tuple[tuple[int, ...], ...]:
    triads = ((60, 64, 67), (62, 65, 69), (64, 67, 71),
              (65, 69, 72), (67, 71, 74), (69, 72, 76))
    chords = [()]
    for mask in range(1, 64):
        held = [index for index, bit in enumerate(FRET_MASKS) if mask & bit]
        root, *additional = held
        # Start with a C-major-scale triad and add the other held pitches.
        chords.append(tuple(sorted(set(triads[root]) | {DEFAULT_NOTES[i] for i in additional})))
    return tuple(chords)


DEFAULT_CHORDS = _default_chords()


@dataclass(frozen=True)
class GuitarState:
    frets: int
    strum: int
    whammy: int
    hat: int
    hero_power: bool
    pause: bool = False

    def describe(self) -> str:
        frets = fret_names(self.frets) or "-"
        strum = {-1: "up", 0: "-", 1: "down"}[self.strum]
        return (f"frets={frets} | strum={strum} | whammy={self.whammy} | "
                f"d-pad={self.hat} | Hero Power={int(self.hero_power)} | Pause={int(self.pause)}")


def decode_report(report: bytes) -> GuitarState | None:
    """HIDAPI strips the synthetic zero report ID on Windows."""
    if len(report) != 27:
        return None
    frets, buttons, hat, _, strum_axis, _, whammy = report[:7]
    strum = {0x00: -1, 0xFF: 1}.get(strum_axis, 0)
    return GuitarState(frets & 0x3F, strum, whammy, hat & 0x0F,
                       hero_power=bool(buttons & 0x01), pause=bool(buttons & 0x02))


@dataclass(frozen=True)
class Mapping:
    notes: tuple[int, ...] = DEFAULT_NOTES
    channel: int = 1
    velocity: int = 100
    mode: str = "strum"
    open_note: int | None = None
    whammy_rest: int = 128
    whammy_full: int = 255
    auto_chord: bool = False
    chords: tuple[tuple[int, ...], ...] = DEFAULT_CHORDS
    chord_settle_ms: int = DEFAULT_CHORD_SETTLE_MS
    hold_notes: bool = False

    def octave_range(self) -> tuple[int, int]:
        pitches = (
            [note for chord in self.chords for note in chord]
            if self.auto_chord else list(self.notes)
        )
        if self.open_note is not None:
            pitches.append(self.open_note)
        if not pitches:
            return -10, 10
        return -(min(pitches) // 12), (127 - max(pitches)) // 12


class Keytar:
    def __init__(self, send: Callable[[list[int]], None], mapping: Mapping):
        self.send = send
        self.mapping = mapping
        self.channel = mapping.channel - 1
        self.octave = 0
        self.previous: GuitarState | None = None
        self.sounding: set[int] = set()
        self.bend = 8192
        self.modulation = 0
        self.chord_changed_at = 0.0
        self.tap_pending = False
        self.strummed_frets = 0
        self.octave_range = mapping.octave_range()

    def configure(self, mapping: Mapping) -> None:
        if mapping == self.mapping:
            return
        if mapping.hold_notes and replace(mapping, hold_notes=False) == self.mapping:
            self.mapping = mapping
            return
        previous = self.previous
        self.reset()
        self.previous = previous
        self.mapping = mapping
        self.channel = mapping.channel - 1
        self.octave_range = low, high = mapping.octave_range()
        self.octave = max(low, min(high, self.octave))

    def _send(self, status: int, first: int, second: int) -> None:
        self.send([status | self.channel, first, second])

    def _stop_notes(self, notes: set[int]) -> None:
        for note in sorted(notes):
            self._send(0x80, note, 0)
            self.sounding.remove(note)

    def _start_notes(self, notes: set[int]) -> None:
        for note in sorted(notes):
            self._send(0x90, note, self.mapping.velocity)
            self.sounding.add(note)

    def _pitch_bend(self, value: int) -> None:
        if self.bend != value:
            self._send(0xE0, value & 0x7F, value >> 7)
            self.bend = value

    def _mod_wheel(self, value: int) -> None:
        if self.modulation != value:
            self._send(0xB0, 1, value)
            self.modulation = value

    def update(self, state: GuitarState, now: float | None = None) -> None:
        previous = self.previous
        self.previous = state
        if previous is not None and state.hat != previous.hat:
            step = {0: 1, 4: -1}.get(state.hat, 0)
            octave = self.octave + step
            low, high = self.octave_range
            if step and low <= octave <= high:
                if not self.mapping.hold_notes:
                    self._stop_notes(self.sounding.copy())
                self.octave = octave

        rest, full = self.mapping.whammy_rest, self.mapping.whammy_full
        travel = max(0.0, min(1.0, (state.whammy - rest) / (full - rest)))
        self._pitch_bend(8192 + round(8191 * travel))
        self._mod_wheel(127 if state.hero_power else 0)

        if self.mapping.hold_notes and state.pause and (previous is None or not previous.pause):
            self.release_notes()
            return

        if self.mapping.auto_chord:
            pitches = self.mapping.chords[state.frets]
        else:
            pitches = (note for mask, note in zip(FRET_MASKS, self.mapping.notes)
                       if state.frets & mask)
        notes = {note + 12 * self.octave for note in pitches}

        if self.mapping.mode == "tap":
            self._tap(state.frets, previous.frets if previous else 0, notes, now)
            return

        if state.strum and not state.frets and self.mapping.open_note is not None:
            notes.add(self.mapping.open_note + 12 * self.octave)
        strummed = state.strum != 0 and (previous is None or state.strum != previous.strum)
        if strummed:
            self._stop_notes(self.sounding.copy())
            self._start_notes(notes)
            self.strummed_frets = state.frets
        elif self.mapping.hold_notes:
            return
        elif self.mapping.auto_chord and self.strummed_frets:
            if self.strummed_frets & state.frets != self.strummed_frets:
                self._stop_notes(self.sounding.copy())
        else:
            self._stop_notes(self.sounding - notes)

    def _tap(self, frets: int, previous_frets: int, notes: set[int], now: float | None) -> None:
        if self.mapping.hold_notes:
            if frets != previous_frets:
                # Only a new fret press triggers a latched note or chord.
                self.tap_pending = bool(frets & ~previous_frets)
            if not self.tap_pending:
                return

        if self.mapping.auto_chord and frets:
            now = time.monotonic() if now is None else now
            if frets != previous_frets:
                self.chord_changed_at = now
            if (now - self.chord_changed_at) * 1000 < self.mapping.chord_settle_ms:
                return

        self.tap_pending = False
        if self.mapping.hold_notes and notes == self.sounding:
            self._stop_notes(self.sounding.copy())
        self._stop_notes(self.sounding - notes)
        self._start_notes(notes - self.sounding)

    def release_notes(self) -> None:
        self.tap_pending = False
        self.strummed_frets = 0
        self._stop_notes(self.sounding.copy())

    def reset(self) -> None:
        """Release this bridge's notes and controllers, preserving the selected octave."""
        self.previous = None
        self.chord_changed_at = 0.0
        self.release_notes()
        self._pitch_bend(8192)
        self._mod_wheel(0)
