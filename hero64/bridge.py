"""Shared MIDI routing and reconnect loop for the CLI and control panel."""

import sys
import time
from collections.abc import Callable
from threading import Event

from . import receiver
from .controller import GuitarState, decode_report

PORT_NAME = "Hero64 FM Keytar"
INPUT_TIMEOUT = 0.75


def midi_output():
    try:
        import rtmidi
    except ImportError as exc:
        raise RuntimeError(f"Could not load python-rtmidi ({exc}). Install the project dependencies.") from exc
    return rtmidi.MidiOut()


def open_port(midi, port: str | None, name: str = PORT_NAME) -> str:
    if port is None:
        if sys.platform == "win32":
            raise RuntimeError("Create a virtual MIDI cable and select it as the MIDI destination.")
        midi.open_virtual_port(name)
        return name

    ports = midi.get_ports()
    if port in ports:
        index = ports.index(port)
    elif port.isascii() and port.isdecimal() and len(port) < 10:
        index = int(port)
    else:
        index = -1
    if not 0 <= index < len(ports):
        raise RuntimeError(f"MIDI destination {port!r} was not found. Refresh the list of available ports.")
    midi.open_port(index)
    return ports[index]


def device_name(device: dict) -> str:
    name = (device.get("product_string") or "Guitar Hero Live").strip()
    serial = device.get("serial_number") or "unavailable"
    return f"{name} ({receiver.VID:04x}:{receiver.PID:04x}, serial {serial})"


def send_midi(midi, message: list[int]) -> None:
    try:
        midi.send_message(message)
    except OSError as exc:
        raise RuntimeError(f"MIDI output failed: {exc}") from exc


def stream(
    hid,
    serial: str | None,
    on_state: Callable[[GuitarState | None], None],
    on_status: Callable[[str], None],
    stop: Event,
) -> None:
    last_status = None
    while not stop.is_set():
        candidates = [device for device in receiver.devices(hid)
                      if serial is None or device.get("serial_number") == serial]
        if len(candidates) > 1:
            raise RuntimeError("Multiple receivers found. Run hero64 --list-devices and select one with --serial.")
        if not candidates:
            status = "Waiting for a Guitar Hero Live PS3/Wii U USB receiver…"
        else:
            device = candidates[0]
            try:
                with receiver.reports(hid, device) as packets:
                    last_input = None
                    unexpected_length = None
                    status = f"Opened {device_name(device)}. Pair the guitar and play."
                    if status != last_status:
                        on_status(status)
                    last_status = status
                    for packet in packets:
                        if stop.is_set():
                            return
                        now = time.monotonic()
                        state = decode_report(packet)
                        if state is not None:
                            last_input = now
                            on_state(state)
                            continue
                        if packet and len(packet) != unexpected_length:
                            unexpected_length = len(packet)
                            on_status(f"Unexpected HID report length {len(packet)} bytes.")
                        if last_input is not None and now - last_input >= INPUT_TIMEOUT:
                            on_state(None)
                            last_input = None
            except OSError as exc:
                status = f"Receiver unavailable ({exc}). Retrying…"
            finally:
                on_state(None)
        if status != last_status:
            on_status(status)
            last_status = status
        stop.wait(1)
