"""Vendor battery readers. The caller selects collections using profiles.py."""

import re
import time
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from functools import reduce
from operator import xor

from .hid_battery import report_lengths
from .profiles import (
    KEY, LOGI_MULTI, MOUSE, RAZER_FAST_POLL, RAZER_KEY, RAZER_MOUSE,
    RAZER_NO_BATTERY, RAZER_WIRED_KEYS, ROG,
)
from .state import Observation


@contextmanager
def opened(entry):
    import hid

    h = hid.device()
    h.open_path(entry["path"])
    try:
        yield h
    finally:
        h.close()


def ask(h, frame, prefix, wait=350):
    if h.write(frame) != len(frame):
        return b""
    end = time.monotonic() + wait / 1000
    while time.monotonic() < end:
        packet = bytes(h.read(128, max(1, int((end - time.monotonic()) * 1000))))
        if not packet or packet.startswith(prefix):
            return packet
    return b""


def via(h):
    r = ask(h, bytes.fromhex("00 08 00 07").ljust(33, b"\0"), b"\x08\x00\x07", 600)
    if len(r) == 32 and 1 <= r[3] <= 100:
        return r[3]


def evision(h, unnumbered=False):
    q = bytes.fromhex("04 01 00 1A")
    frame = (bytes(1) + q).ljust(65, bytes(1)) if unnumbered else q.ljust(32, bytes(1))
    r = ask(h, frame, q, 1400)
    if len(r) >= 10 and not any(r[5:7]) and r[9] <= 2 and r[8] <= 100 and any(r[8:10]):
        return r[8]


def nano(h):
    if report_lengths(h.get_report_descriptor(), 0xB0).get(0) != 9:
        return
    h.send_feature_report(bytes([0, 0x82]) + bytes(7))
    r = bytes(h.read(128, 350))
    if r[:2] == bytes([0, 0x82]):
        r = r[1:]
    if len(r) >= 11 and r[0] == 0x82 and r[9] and 1 <= r[8] & 127 <= 100:
        return r[8] & 127


def mckey(h):
    if report_lengths(h.get_report_descriptor(), 0x90).get(0x13) != 20:
        return
    q = bytes.fromhex("13 4a 01") + bytes(16) + bytes([0x5E])
    r = ask(h, q, q[:4])
    if len(r) == 20 and r != q and sum(r[:-1]) & 255 == r[-1] and r[5] <= 100:
        return r[5]


def g3(h):
    if report_lengths(h.get_report_descriptor(), 0x90).get(0) != 65:
        return
    q = bytes.fromhex("00 55 30 A5 0B 2E 01 01 01").ljust(65, bytes(1))
    r = ask(h, q, bytes([0xAA, 0x30]))
    if len(r) >= 10 and 1 <= r[8] <= 100 and r[9] <= 1:
        return r[8]


def modern(h, keyboard):
    size = report_lengths(h.get_report_descriptor(), 0x90).get(0x4D, 0)
    if not 64 <= size <= 128:
        return
    q = bytes.fromhex("4d 01 01 00 00 09 00 00 08").ljust(size, bytes(1))
    r = ask(h, q, q[:2], 450)
    if len(r) < 23 or r[4:6] != q[4:6] or r[8:10] != bytes([0x37, 0x38]):
        return
    n = r[3]
    if n < 14 or 8 + n >= len(r) or reduce(xor, r[2 : 9 + n]):
        return
    if keyboard and (n < 20 or r[10:12] != bytes([0x23, 0x20])):
        return
    if r[18] in (1, 2) and r[20] <= 100:
        return r[20]


def glw(h):
    r = ask(h, bytes.fromhex("00 55 05 00 38 38").ljust(65, b"\0"), b"\xaa\x05")
    if len(r) >= 64 and r[4:7] == b"\x38\0\0" and sum(r[4:64]) % 256 == r[3]:
        return r[40] & 127


def mchose(h, vid):
    sizes = report_lengths(h.get_report_descriptor(), 0xB0)
    for report in (0x12, 0x11):
        if sizes.get(report) != 65:
            continue
        h.send_feature_report(bytes([report, 0xF9]) + b"\xff" * 63)
        time.sleep(0.12)
        r = bytes(h.get_feature_report(report, 65))
        if len(r) >= 13 and r[:2] == bytes([report, 0xF9]):
            partner = int.from_bytes(r[2:4], "little") ^ 65535
            if partner in (vid, 0x3837, 0x41E4):
                return r[11] ^ 255


@contextmanager
def a7x_session(tag):
    """Serialize this app's independent probes of one receiver, across processes."""
    import os

    if os.name != "nt":
        yield
        return
    import ctypes as c
    from ctypes import wintypes as w

    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [c.c_void_p, w.BOOL, w.LPCWSTR]
    kernel.CreateMutexW.restype = w.HANDLE
    kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    kernel.WaitForSingleObject.restype = w.DWORD
    kernel.ReleaseMutex.argtypes = [w.HANDLE]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    mutex = kernel.CreateMutexW(None, False, "Local\\PeripheralBattery-A7X-" + tag)
    if not mutex:
        raise c.WinError(c.get_last_error())
    try:
        # WAIT_ABANDONED also grants ownership after a terminated worker.
        if kernel.WaitForSingleObject(mutex, 3000) not in (0, 0x80):
            raise TimeoutError("A7X receiver busy")
        try:
            yield
        finally:
            kernel.ReleaseMutex(mutex)
    finally:
        kernel.CloseHandle(mutex)


_A7X_LONG_CHARGE = b"\x12\xf9" + b"\xff" * 63
_A7X_SHORT_CHARGE = b"\x11\xf9" + b"\xff" * 19


def mchose_a7x(h, *, deadline=None, after_profile=False):
    # The 3837:1009 receiver accepts the same battery GET on two feature
    # reports. Both share a reply buffer with the profile GET.
    sizes = report_lengths(h.get_report_descriptor(), 0xB0)
    if sizes.get(0x12) != 65:
        return None
    fallback = _A7X_SHORT_CHARGE if sizes.get(0x11) == 21 else _A7X_LONG_CHARGE
    # Once the profile is confirmed the receiver is awake. Read the short
    # reply sooner, before an unrelated driver can replace it. If it still
    # collides, switch back to the long report on a different cadence.
    # Leave time even for four settings reads: 0.88 + 2.05 + 0.82 = 3.75 s.
    attempts = ((fallback, 0.32), (_A7X_LONG_CHARGE, 0.50)) if after_profile else (
        (_A7X_LONG_CHARGE, 0.28), (fallback, 0.60)
    )
    for query, delay in attempts:
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining < 0.24:
                break
            delay = min(delay, remaining)
        try:
            if h.send_feature_report(query) != len(query):
                continue
            time.sleep(delay)
            reply = bytes(h.get_feature_report(query[0], len(query)))
        except OSError:
            continue
        if len(reply) != len(query) or reply[:2] != query[:2] or reply == query:
            continue
        vendor = int.from_bytes(reply[2:4], "little") ^ 0xFFFF
        product = int.from_bytes(reply[4:6], "little") ^ 0xFFFF
        level = reply[11] ^ 0xFF
        # The paired A7X reports 4011, distinct from the USB receiver ID.
        if (vendor, product) == (0x3837, 0x4011) and level <= 100:
            return level
    return None


_A7X_CONFIG_GET = b"\x12\x98" + b"\xff" * 63  # inverted 0x67, no profile switch
_A7X_HZ = (125, 500, 1000, 2000, 4000, 8000)


def _a7x_active_settings(reply):
    if len(reply) != 65 or reply[:2] != _A7X_CONFIG_GET[:2]:
        return None
    # PID 1009 is the A7X receiver. Payload byte 1 describes the cable,
    # byte 2 the active receiver. The rate and stage are zero-based.
    profile, link, count = (reply[i] ^ 0xFF for i in (2, 4, 18))
    slot, rate = link & 15, link >> 4
    if not 0 <= slot < count <= 6 or rate >= len(_A7X_HZ):
        return None

    def axis(offset):
        start = 2 + offset + slot * 2
        return int.from_bytes(reply[start:start + 2], "little") ^ 0xFFFF

    x = axis(4)
    y = axis(51) if reply[52] ^ 0xFF else x
    if not (50 <= x <= 42000 and 50 <= y <= 42000):
        return None
    return profile, slot, count, x, y, _A7X_HZ[rate]


def a7x_settings(h, *, deadline=None):
    # Only compare valid replies from this scan. A shared-buffer echo or
    # unrelated packet is not a new setting. A different *valid* snapshot
    # replaces the candidate, so alternating profiles cannot be confirmed.
    if report_lengths(h.get_report_descriptor(), 0xB0).get(0x12) != 65:
        return {}
    previous = None
    stop = time.monotonic() + 2.35
    if deadline is not None:
        stop = min(stop, deadline)
    for delay in (0.45, 0.45, 0.55, 0.60):
        if time.monotonic() + delay > stop:
            break
        try:
            if h.send_feature_report(_A7X_CONFIG_GET) != 65:
                break
            time.sleep(delay)
            current = _a7x_active_settings(bytes(h.get_feature_report(0x12, 65)))
        except OSError:
            continue
        if current is None:
            continue
        if current == previous:
            _, _, _, x, y, hz = current
            return dict(dpi=x, dpi_y=y, polling_hz=hz, polling_source="device")
        previous = current
    return {}


def rs7_polling_hz(h):
    # USB 373B:1318 has unnumbered 384-byte reports. hidapi includes
    # a leading zero ID on writes only. GET keyboard value, custom channel 46.
    desc = h.get_report_descriptor()
    if any(report_lengths(desc, tag) != {0: 385} for tag in (0x80, 0x90)):
        return None
    request = b"\x00\x02\x96\x46".ljust(385, b"\x00")
    if h.write(request) != len(request):
        return None
    reply = bytes(h.read(385, 400))
    if len(reply) != 384 or reply[:3] != request[1:4] or reply == request[1:]:
        return None
    return {0: 8000, 1: 4000, 2: 2000, 3: 1000}.get(reply[3])


def rog(h, rid, sub, offset, scale):
    length = report_lengths(h.get_report_descriptor(), 0x90).get(rid, 0)
    if 12 <= length <= 128:
        q = bytes((rid, 0x12, sub))
        r = ask(h, q.ljust(length, b"\0"), q if rid else q[1:], 500)
        if not rid:
            r = b"\0" + r
        if len(r) >= 12 and any(r[3:]):
            return r[offset] * scale if sub != 7 or r[offset] else None


def _razer_get(h, tid, field):
    # Fixed GETs only. 0x85 means different things in the mouse and device classes.
    size, group, command = {
        "battery": (2, 7, 0x80), "dpi": (7, 4, 0x85),
        "rate": (1, 0, 0x85), "fast_rate": (1, 0, 0xC0),
    }[field]
    q = bytearray(90)
    q[1] = tid
    q[5:8] = bytes((size, group, command))
    q[88] = reduce(xor, q[2:88])
    h.send_feature_report(b"\0" + q)
    time.sleep(0.025)
    r = bytes(h.get_feature_report(0, 91))
    if len(r) == 91 and r[0] == 0:
        r = r[1:]
    if (
        len(r) == 90 and r[0] == 2 and r[1:5] == q[1:5] and r[6:8] == q[6:8]
        and (r[5] == size or (field == "fast_rate" and r[5] == 2))
        and reduce(xor, r[2:89]) == 0
    ):
        return r[8:15]


def _razer_battery(h, kind):
    for tid in (0x9F,) if kind == KEY else (0x1F, 0x3F, 0xFF, 0x08, 0x9F):
        reply = _razer_get(h, tid, "battery")
        if reply:
            return round(reply[1] * 100 / 255)


def razer(h, kind):
    if report_lengths(h.get_report_descriptor(), 0xB0).get(0) == 91:
        return _razer_battery(h, kind)


def razer_reading(h, pid, kind, name, tag, battery=None):
    """Keep a system battery reading even when the optional vendor GETs fail."""
    if (pid not in (RAZER_MOUSE if kind == MOUSE else RAZER_KEY)
            or report_lengths(h.get_report_descriptor(), 0xB0).get(0) != 91):
        return None
    if battery is None:
        level = None
        if pid not in RAZER_NO_BATTERY:
            try:
                level = _razer_battery(h, kind)
            except IO_ERRORS:
                pass
        battery = result(kind, name, tag, level, "unsupported" if pid in RAZER_NO_BATTERY else "timeout")
    if kind == KEY and pid not in RAZER_FAST_POLL:
        return battery
    fast = pid in RAZER_FAST_POLL
    tid = 0x1F
    if kind == KEY and pid not in RAZER_WIRED_KEYS:
        tid = 0x9F
    elif pid in (0x007D, 0x0084):
        tid = 0x3F
    elif pid in (0x007A, 0x007B, 0x0083, 0x0088, 0x008A, 0x0098, 0x00A3):
        tid = 0xFF
    try:
        response = _razer_get(h, tid, "fast_rate" if fast else "rate")
        if response:
            divisor = response[1] if fast else response[0]
            if divisor in ((1, 2, 4, 8, 16, 32, 64) if fast else (1, 2, 8)):
                hz = (8000 if fast else 1000) // divisor
                battery = replace(battery, polling_hz=hz, polling_source="device")
    except IO_ERRORS:
        pass
    if kind == MOUSE:
        try:
            dpi_tid = {0x0088: 0x1F, 0x0091: 0xFF}.get(pid, tid)
            response = _razer_get(h, dpi_tid, "dpi")
            if response and response[0] == 0:
                x = int.from_bytes(response[1:3], "big")
                y = int.from_bytes(response[3:5], "big")
                if 50 <= x <= 65000 and 50 <= y <= 65000:
                    battery = replace(battery, dpi=x, dpi_y=y)
        except IO_ERRORS:
            pass
    return battery


READERS = {
    "mckey": mckey,
    "nano": nano,
    "g3": g3,
    "modern": modern,
    "via": via,
    "evision": evision,
    "glw": glw,
    "mchose": mchose,
    "mchose_a7x": mchose_a7x,
    "rog": rog,
}


def result(kind, name, identity, level, status="timeout"):
    if type(level) is int and 0 <= level <= 100:
        return Observation(
            kind, "ok", level, datetime.now().strftime("%H:%M:%S"), model=name, identity=identity
        )
    return Observation(kind, status, model=name, identity=identity)


def hidpp_settings(kind, lookup, call):
    """Read current HID++ settings only when the device advertises the feature."""
    settings = {}
    try:
        rate = lookup(0x8061)
        if rate:
            report = call(rate, 2)
            if report and report[0] <= 6:
                settings.update(polling_hz=125 << report[0], polling_source="device")
        else:
            rate = lookup(0x8060)
            report = call(rate, 1) if rate else b""
            if report and report[0] in (1, 2, 4, 8):
                settings.update(polling_hz=1000 // report[0], polling_source="device")
        if kind == MOUSE:
            extended = lookup(0x2202)
            sensor = extended or lookup(0x2201)
            if sensor:
                report = call(sensor, 5 if extended else 2)
                if len(report) >= 3 and report[0] == 0:
                    x = int.from_bytes(report[1:3], "big")
                    if 50 <= x <= 65500:
                        settings["dpi"] = x
                        if extended and len(report) >= 9:
                            y = int.from_bytes(report[5:7], "big")
                            if 50 <= y <= 65500:
                                settings["dpi_y"] = y
    except IO_ERRORS:
        pass
    return settings


def hidpp(h, slots, identity, short=False, deadline=None):
    """Discover device type, battery and optional sensor/reporting features."""
    for slot in slots:
        if deadline is not None and time.monotonic() >= deadline:
            break

        limit = deadline

        def call(feature, fn, payload=b"", *, slot=slot):
            header = bytes((0x10 if short else 0x11, slot, feature, fn * 16 + 11))
            frame = (header + payload).ljust(7 if short else 20, bytes(1))
            if limit is not None and time.monotonic() >= limit:
                return b""
            if h.write(frame) != len(frame):
                return b""
            end = time.monotonic() + 0.28
            if limit is not None:
                end = min(end, limit)
            while time.monotonic() < end:
                packet = bytes(h.read(64, max(1, int(1000 * (end - time.monotonic())))))
                if not packet:
                    return b""
                if (
                    packet[:2] == header[:2]
                    and packet[2:3] in (bytes([0xFF]), bytes([0x8F]))
                    and packet[3:5] == header[2:]
                ):
                    return b""
                # A keyboard type or a 125 Hz rate can be an all-zero payload.
                # Reject an echoed feature lookup, not valid zero-valued replies.
                if packet[:4] == header and (feature != 0 or packet != frame):
                    break
            else:
                return b""
            if len(packet) >= 7:
                return packet[4:]
            return b""

        def lookup(number):
            info = call(0, 0, number.to_bytes(2, "big"))
            return info[0] if info else 0

        device = lookup(5)
        if not device:
            continue
        typ = call(device, 2)
        if not typ or typ[0] not in (0, 2, 3, 4, 5):
            continue
        kind = KEY if typ[0] in (0, 2) else MOUSE
        title = "Logitech " + ("键盘" if kind == KEY else "鼠标")
        length = call(device, 0)
        if length and 0 < length[0] <= 60 and not short:
            name = b""
            while len(name) < length[0]:
                piece = call(device, 1, bytes([len(name)]))
                if not piece:
                    break
                name += piece
            if len(name) >= length[0]:
                title = name[: length[0]].decode("utf-8", "replace").strip(" \0") or title
        level = None
        for feature, fn in ((0x1004, 1), (0x1000, 0)):
            index = lookup(feature)
            status = call(index, fn) if index else b""
            if status and 0 < status[0] <= 100:
                level = status[0]
                break
        reading = result(kind, title, identity + str(slot), level, "unsupported")
        limit = time.monotonic() + 0.16
        if deadline is not None:
            limit = min(deadline, limit)
        yield replace(reading, **hidpp_settings(kind, lookup, call))


IO_ERRORS = (OSError, ValueError, IndexError, AttributeError, OverflowError, TypeError)


def rog_omni(entries, tag):
    channels = {}
    for e in entries:
        if e.get("interface_number") != 2:
            continue
        match = re.search(rb"&col0([123])#", e["path"].lower())
        if match:
            channels[int(match[1])] = e
    if 1 not in channels:
        return
    with opened(channels[1]) as h:
        length = report_lengths(h.get_report_descriptor(), 0x90).get(1, 0)
        if not 12 <= length <= 128:
            return
        q = bytes([1, 160, 0])
        reply = ask(h, q.ljust(length, bytes(1)), q, 500)
    for start in range(5, len(reply) - 1, 4):
        pid = int.from_bytes(reply[start : start + 2], "little")
        if not pid:
            break
        for (kind, name, offset, factor), ids in ROG.items():
            channel = 2 if kind == KEY else 3
            if pid not in ids or channel not in channels:
                continue
            try:
                with opened(channels[channel]) as h:
                    level = rog(h, channel, 1 if kind == KEY else 7, offset, factor)
            except IO_ERRORS:
                level = None
            yield result(kind, "ROG " + name, tag + str(channel), level)


def logi(entries, tag):
    # Only HID++ collections. Don't use the ordinary HID input endpoints.
    channels = {}
    for entry in entries:
        pair = entry.get("usage_page"), entry.get("usage")
        if pair == (0xFF00, 1) or (pair == (0xFF43, 0x301) and entry["product_id"] == 0xC54F):
            channels[True] = entry
        if pair in ((0xFF00, 2), (0xFF43, 0x202)) or (
            pair == (0xFF43, 0x302) and entry["product_id"] == 0xC54F
        ):
            channels[False] = entry
    p = entries[0]["product_id"]
    multi = p in LOGI_MULTI
    slots = range(1, 7) if multi else ((1,) if p == 0xC54F else (1, 255))
    # Leave startup and teardown time within the worker's five second limit.
    deadline = time.monotonic() + 3.5
    found = set()
    for short in (False, True):
        if short not in channels:
            continue
        try:
            with opened(channels[short]) as h:
                for reading in hidpp(h, slots, tag, short, deadline):
                    if reading.status == "ok":
                        found.add(reading.device)
                    yield reading
        except IO_ERRORS:
            continue
        if len(found) == 2 or (found and not multi):
            break
