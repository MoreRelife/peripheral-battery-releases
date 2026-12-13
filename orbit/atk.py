"""Read-only CompX battery and active mouse profile queries."""

import ctypes as C
import time
from ctypes import wintypes as W
from datetime import datetime

from .hid_battery import parse_descriptor
from .profiles import WIRED_COMPX
from .state import Observation


def _get_frame(command, offset=0, count=0):
    frame = bytes((8, command, 0, 0, offset, count)) + bytes(10)
    return frame + bytes([(0x55 - sum(frame)) & 255])


BATTERY = _get_frame(4)
IDENTITY = _get_frame(0x10)
SETTINGS = _get_frame(8, 0, 6)
STAGES = tuple(_get_frame(8, 12 + slot * 4, 4) for slot in range(8))
ALLOWED_GETS = frozenset((BATTERY, IDENTITY, SETTINGS, *STAGES))
RATES = {8: 125, 4: 250, 2: 500, 1: 1000, 16: 2000, 32: 4000, 64: 8000}
# Match the USB interface AND the mouse behind it before decoding a stage.
# Each profile lists allowed (CID, MID) pairs, encoding and upper bound.
PERFORMANCE_MODELS = {
    (0x373B, 0x11D9): ({(1, 21)}, "ultra", 42000),
    (0x373B, 0x120A): ({(1, 21)}, "ultra", 42000),
    (0x373B, 0x11B6): ({(1, 3)}, "ultra", 42000),
    (0x373B, 0x1273): ({(2, 126)}, "ultra", 42000),
    (0x373B, 0x101A): ({(2, 38)}, "step50", 36000),
    (0x3554, 0xF58A): ({(2, 7), (2, 8)}, "step50", 30000),
    (0x3554, 0xF58C): ({(2, 27), (2, 28)}, "step50", 30000),
}


def send_atk_query(path: bytes, packet: bytes) -> int:
    if packet not in ALLOWED_GETS:
        raise ValueError("Unexpected ATK query")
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
    return BATTERY


def atk_decode(packet: bytes) -> int:
    if len(packet) != 17 or packet[:2] != b"\x08\x04" or packet == atk_request():
        raise InvalidReply("ATK response header mismatch")
    if packet[6] > 100:
        raise InvalidReply("ATK invalid percentage")
    return packet[6]


def _read_setting(handle, path, control, request):
    """Use the existing vendor collection. Only accept the requested record."""
    if request not in ALLOWED_GETS or request == BATTERY:
        raise ValueError("Unexpected mouse setting")
    sent = send_atk_query(path, request) if control else handle.write(request)
    if sent != 17:
        return None
    end = time.monotonic() + 0.15
    while (remaining := end - time.monotonic()) > 0:
        reply = bytes(handle.read(65, max(1, int(remaining * 1000))))
        if not reply:
            break
        if (
            len(reply) != 17 or reply == request or reply[:5] != request[:5]
            or sum(reply) % 256 != 0x55 or not 2 <= reply[5] <= 10
        ):
            continue
        if request == IDENTITY or reply[5] == request[5]:
            return reply[6 : 6 + reply[5]]
    return None


def _axis_dpi(low, flags, encoding):
    counter = (flags >> 2) * 256 + low
    if encoding == "step50":
        if flags & 2:
            return 0
        value = 50 * (counter + 1)
    else:
        value = 10050 + 50 * counter if flags & 2 else 10 * (counter + 1)
    return value * (2 if flags & 1 else 1)


def read_performance(handle, entry, control):
    """Query only the active stage. Never retrieve key bindings or macro data."""
    if (
        not entry
        or entry.get("bus_type") not in (None, 0, 1)
        or (entry.get("usage_page"), entry.get("usage")) != (0xFF02, 2)
    ):
        return {}
    profile = PERFORMANCE_MODELS.get((entry.get("vendor_id"), entry.get("product_id")))
    if not profile:
        return {}
    identities, encoding, limit = profile

    def query(request):
        return _read_setting(handle, entry["path"], control, request)

    values = {}
    try:
        # The shared 8K dongle ID alone cannot identify the sensor or its DPI encoding.
        identity = query(IDENTITY)
        if not identity or tuple(identity[:2]) not in identities:
            return values
        row = query(SETTINGS)
        if not row or len(row) != 6:
            return values
        if sum(row[:2]) % 256 == 0x55 and row[0] in RATES:
            values.update(polling_hz=RATES[row[0]], polling_source="device")
        if (
            sum(row[2:4]) % 256 != 0x55 or sum(row[4:6]) % 256 != 0x55
            or not row[4] < row[2] <= len(STAGES)
        ):
            return values
        record = query(STAGES[row[4]])
        if record and len(record) == 4 and sum(record) % 256 == 0x55:
            x = _axis_dpi(record[0], record[2] & 15, encoding)
            y = _axis_dpi(record[1], record[2] >> 4, encoding)
            if 10 <= x <= limit and 10 <= y <= limit:
                values.update(dpi=x, dpi_y=y)
    except (OSError, ValueError, TypeError):
        # Optional telemetry must never turn a good battery reply into a failure.
        pass
    return values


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
                sent = send_atk_query(path, request)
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
                settings = read_performance(handle, entry, control) if 2 <= packet[5] <= 10 else {}
                return Observation(
                    "mouse",
                    "ok",
                    percent,
                    datetime.now().strftime("%H:%M:%S"),
                    charging=bool(packet[7]) if wired and packet[7] in (0, 1) else None,
                    **settings,
                )
        return Observation("mouse", "timeout")
    except OSError as error:
        return Observation("mouse", "error", detail=type(error).__name__)
    finally:
        handle.close()
