"""CompX mouse battery queries, including the A9 Air control transfer."""

import ctypes as C
import time
from ctypes import wintypes as W
from datetime import datetime

from .hid_battery import parse_descriptor
from .profiles import WIRED_COMPX
from .state import Observation


def send_atk_battery(path: bytes, packet: bytes) -> int:
    if packet != atk_request():
        raise ValueError("Only the fixed ATK battery GET is allowed")
    kernel = C.WinDLL("kernel32", use_last_error=True)
    hid = C.WinDLL("hid", use_last_error=True)
    kernel.CreateFileW.argtypes = [
        W.LPCWSTR,
        W.DWORD,
        W.DWORD,
        C.c_void_p,
        W.DWORD,
        W.DWORD,
        W.HANDLE,
    ]
    kernel.CreateFileW.restype = W.HANDLE
    kernel.CloseHandle.argtypes = [W.HANDLE]
    kernel.CloseHandle.restype = W.BOOL
    hid.HidD_SetOutputReport.argtypes = [W.HANDLE, C.c_void_p, W.ULONG]
    hid.HidD_SetOutputReport.restype = W.BOOLEAN
    fd = kernel.CreateFileW(path.decode("utf-8"), 0xC0000000, 3, None, 3, 0, None)
    if fd == C.c_void_p(-1).value:
        raise C.WinError(C.get_last_error())
    try:
        buffer = C.create_string_buffer(packet, len(packet))
        if not hid.HidD_SetOutputReport(fd, buffer, len(packet)):
            raise C.WinError(C.get_last_error())
        return len(packet)
    finally:
        kernel.CloseHandle(fd)


class InvalidReply(ValueError):
    pass


def atk_request() -> bytes:
    packet = bytearray(17)
    packet[0] = 8
    packet[1] = 4
    packet[16] = 0x49
    return bytes(packet)


def atk_decode(packet: bytes) -> int:
    if len(packet) != 17 or packet[:2] != b"\x08\x04" or packet == atk_request():
        raise InvalidReply("ATK response header mismatch")
    if packet[6] > 100:
        raise InvalidReply("ATK invalid percentage")
    return packet[6]


def poll_mouse(entry=None) -> Observation:
    import hid

    path = (
        entry["path"]
        if entry
        else next(
            (
                entry["path"]
                for entry in hid.enumerate(0x373B, 0x11D9)
                if entry.get("usage_page") == 0xFF02 and entry.get("usage") == 2
            ),
            None,
        )
    )
    if path is None:
        return Observation("mouse", "absent")
    handle = hid.device()
    try:
        handle.open_path(path)
        if entry:
            positions, _ = parse_descriptor(handle.get_report_descriptor())
            # Report 8 must have a 16-byte payload for both INPUT and OUTPUT.
            if any(positions.get((kind, 8)) != 128 for kind in (8, 9)):
                return Observation("mouse", "unsupported")
        handle.set_nonblocking(True)
        for _ in range(16):
            if not handle.read(65):
                break
        handle.set_nonblocking(False)
        request = atk_request()
        control = entry is None or entry["product_id"] in (0x11D9, 0x1278)
        for attempt in range(2):
            if control or (attempt and entry["product_id"] == 0x12A7):
                sent = send_atk_battery(path, request)
            else:
                sent = handle.write(request)
            if sent < len(request):
                return Observation("mouse", "error", detail="Incomplete HID query")
            deadline = time.monotonic() + 0.28
            while time.monotonic() < deadline:
                packet = handle.read(65, max(1, int((deadline - time.monotonic()) * 1000)))
                if not packet:
                    break
                try:
                    if entry and entry["product_id"] != 0x11D9 and sum(packet) & 255 != 0x55:
                        continue
                    percent = atk_decode(bytes(packet))
                except InvalidReply:
                    continue
                # Charging is a separate CompX flag, never implied by a USB cable.
                wired = entry and (entry["vendor_id"], entry["product_id"]) in WIRED_COMPX
                return Observation(
                    "mouse",
                    "ok",
                    percent,
                    datetime.now().strftime("%H:%M:%S"),
                    charging=bool(packet[7]) if wired and packet[7] in (0, 1) else None,
                )
        return Observation("mouse", "timeout")
    except OSError as error:
        return Observation("mouse", "error", detail=type(error).__name__)
    finally:
        handle.close()
