"""Command-line entry point and reconnect loop."""

import argparse
import signal
import sys
from contextlib import ExitStack
from threading import Event

from . import bridge, receiver
from .chords import DEFAULT_PRESET, PRESETS
from .controller import DEFAULT_CHORD_SETTLE_MS, DEFAULT_NOTES, GuitarState, Keytar, Mapping


def bounded_int(low: int, high: int):
    def parse(value: str) -> int:
        try:
            number = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError("expected an integer") from None
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"expected a value from {low} to {high}")
        return number

    return parse


def arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Play a DAW instrument with a Guitar Hero Live guitar.")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--list-devices", action="store_true", help="list matching USB receivers")
    actions.add_argument("--list-ports", action="store_true", help="list available MIDI destinations")
    actions.add_argument("--monitor", action="store_true", help="print changed guitar controls without MIDI")
    parser.add_argument("--serial", help="select a receiver by its serial number")
    parser.add_argument("--port", help="send to an existing MIDI destination by name or listed index")
    parser.add_argument("--name", default=bridge.PORT_NAME, help="virtual MIDI source name (default: %(default)s)")
    parser.add_argument("--mode", choices=("strum", "tap"), default="strum", help="note trigger (default: %(default)s)")
    parser.add_argument("--notes", type=bounded_int(0, 127), nargs=6, default=DEFAULT_NOTES,
                        metavar="NOTE", help="MIDI notes in order: White 1, Black 1, White 2, Black 2, White 3, Black 3")
    parser.add_argument("--auto-chord", action="store_true", help="play a chord for each fret combination")
    parser.add_argument("--hold-notes", action="store_true", help="hold notes after releasing the frets")
    parser.add_argument("--chord-preset", choices=PRESETS, default=DEFAULT_PRESET,
                        help="map for --auto-chord (default: %(default)s)")
    parser.add_argument("--chord-settle-ms", type=bounded_int(0, 250), default=DEFAULT_CHORD_SETTLE_MS,
                        help="fret settling time in tap auto-chord mode (default: %(default)s)")
    parser.add_argument("--open-note", type=bounded_int(0, 127), help="optional note for a strum with no frets")
    parser.add_argument("--channel", type=bounded_int(1, 16), default=1, help="MIDI channel (default: %(default)s)")
    parser.add_argument("--velocity", type=bounded_int(1, 127), default=100, help="note velocity (default: %(default)s)")
    parser.add_argument("--whammy-rest", type=bounded_int(0, 255), default=128,
                        help="raw value at rest (default: %(default)s)")
    parser.add_argument("--whammy-full", type=bounded_int(0, 255), default=255,
                        help="raw value at full travel (default: %(default)s)")
    args = parser.parse_args(argv)
    if args.whammy_rest == args.whammy_full:
        parser.error("--whammy-rest and --whammy-full must differ")
    if args.mode == "tap" and args.open_note is not None:
        parser.error("--open-note requires --mode strum")
    return args


def _status(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _interrupt_on_term(_signum, _frame) -> None:
    raise KeyboardInterrupt


def main(argv: list[str] | None = None) -> int:
    args = arguments(argv)
    signal.signal(signal.SIGTERM, _interrupt_on_term)
    try:
        with ExitStack() as stack:
            if args.list_ports:
                midi = bridge.midi_output()
                ports = midi.get_ports()
                for index, port in enumerate(ports):
                    print(f"{index}: {port}")
                if not ports:
                    print("No MIDI destinations found.")
                return 0

            hid = receiver.load_hid()
            if args.list_devices:
                found = receiver.devices(hid)
                for device in found:
                    print(bridge.device_name(device))
                if not found:
                    print("No Guitar Hero Live PS3/Wii U receivers found.")
                return 0

            keytar = None
            if not args.monitor:
                midi = bridge.midi_output()
                name = bridge.open_port(midi, args.port, args.name)
                stack.callback(midi.close_port)
                mapping = Mapping(
                    notes=tuple(args.notes),
                    channel=args.channel,
                    velocity=args.velocity,
                    mode=args.mode,
                    open_note=args.open_note,
                    whammy_rest=args.whammy_rest,
                    whammy_full=args.whammy_full,
                    auto_chord=args.auto_chord,
                    chords=PRESETS[args.chord_preset].chords,
                    chord_settle_ms=args.chord_settle_ms,
                    hold_notes=args.hold_notes,
                )
                keytar = Keytar(lambda message: bridge.send_midi(midi, message), mapping)
                _status(f"MIDI → {name} | channel {args.channel} | {args.mode} mode")
            last_state = None

            def on_state(state: GuitarState | None) -> None:
                nonlocal last_state
                if keytar is not None:
                    if state is None:
                        keytar.reset()
                    else:
                        keytar.update(state)
                elif state != last_state:
                    last_state = state
                    if state is not None:
                        print(state.describe(), flush=True)

            bridge.stream(hid, args.serial, on_state, _status, Event())
    except KeyboardInterrupt:
        _status("Stopped.")
    except (OSError, RuntimeError) as exc:
        _status(f"hero64: {exc}")
        return 1
    return 0
