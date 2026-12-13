"""USB HID transport for the shared PS3/Wii U receiver."""

import importlib
import os
import sys
import time
from array import array
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager

VID, PID = 0x12BA, 0x074B
# USB HID SET_REPORT, value 0x0202 (output report type, ID 2).
POKE = bytes.fromhex("02 08 20 00 00 00 00 00")
POKE_INTERVAL = 5.0


def load_hid():
    try:
        # Keep the kernel HID driver attached on Linux.
        return importlib.import_module("hidraw" if sys.platform.startswith("linux") else "hid")
    except ImportError as exc:
        raise RuntimeError(f"Could not load HIDAPI ({exc}). Install the project dependencies.") from exc


def devices(hid) -> list[dict]:
    found = hid.enumerate(VID, PID)
    gamepads = [device for device in found
                if device["usage_page"] == 1 and device["usage"] == 5]
    return gamepads or found


def _keepalive_writer(stack: ExitStack, info: dict):
    path = info["path"]
    if sys.platform == "win32":
        return _windows_writer(stack, path)

    if sys.platform.startswith("linux"):
        import fcntl

        handle = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        stack.callback(os.close, handle)
        # HIDIOCSOUTPUT(8) on the supported Linux wheel architectures.
        # This uses USB control even when the device has an interrupt OUT endpoint.
        command = 0xC000480B | (len(POKE) << 16)

        def poke() -> None:
            if fcntl.ioctl(handle, command, bytearray(POKE)) != len(POKE):
                raise OSError("Short HID keep-alive write")

        return poke

    if sys.platform == "darwin":
        return _macos_writer(stack, info.get("serial_number"))

    raise RuntimeError(f"USB transport is unavailable on {sys.platform}.")


def _macos_writer(stack: ExitStack, serial: str | None):
    import libusb_package
    from usb.core import Device
    from usb.util import dispose_resources

    backend = libusb_package.get_libusb1_backend()
    if backend is None:
        raise RuntimeError("Could not load libusb for the macOS keep-alive.")

    for usb_id in backend.enumerate_devices():
        descriptor = backend.get_device_descriptor(usb_id)
        if (descriptor.idVendor, descriptor.idProduct) != (VID, PID):
            continue
        if serial:
            usb_device = Device(usb_id, backend)
            try:
                if usb_device.serial_number != serial:
                    continue
            finally:
                dispose_resources(usb_device)
        handle = backend.open_device(usb_id)
        stack.callback(backend.close_device, handle)
        break
    else:
        raise OSError("USB receiver disappeared before it could be opened")

    payload = array("B", POKE)

    def poke() -> None:
        # Send SET_REPORT on endpoint zero without claiming the HID interface.
        # macOS still owns the interface and delivers input to HIDAPI.
        if backend.ctrl_transfer(handle, 0x21, 0x09, 0x0202, 0, payload, 500) != len(payload):
            raise OSError("Short USB keep-alive write")

    return poke


def _windows_writer(stack: ExitStack, path: bytes):
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel.CreateFileW
    create_file.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                            wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create_file.restype = wintypes.HANDLE
    close_handle = kernel.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL
    handle = create_file(path.decode("utf-8"), 0xC0000000, 3, None, 3, 0x40000000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    stack.callback(close_handle, handle)

    # HidD_SetOutputReport uses a leading ID byte and the eight-byte payload.
    set_report = ctypes.WinDLL("hid", use_last_error=True).HidD_SetOutputReport
    set_report.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.ULONG]
    set_report.restype = ctypes.c_ubyte
    buffer = ctypes.create_string_buffer(POKE[:1] + POKE, len(POKE) + 1)

    def poke() -> None:
        if not set_report(handle, buffer, len(buffer)):
            raise ctypes.WinError(ctypes.get_last_error())

    return poke


@contextmanager
def reports(hid, info: dict) -> Iterator[Iterator[bytes]]:
    with ExitStack() as stack:
        device = hid.device()
        device.open_path(info["path"])
        stack.callback(device.close)
        poke = _keepalive_writer(stack, info)
        poke()

        def read() -> Iterator[bytes]:
            next_poke = time.monotonic() + POKE_INTERVAL
            while True:
                now = time.monotonic()
                if now >= next_poke:
                    poke()
                    next_poke = now + POKE_INTERVAL
                yield bytes(device.read(64, 50))

        yield read()
