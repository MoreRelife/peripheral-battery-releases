"""Vendor battery readers. The caller selects collections using profiles.py."""

import re
import time
from contextlib import contextmanager
from datetime import datetime
from functools import reduce
from operator import xor

from .hid_battery import report_lengths
from .profiles import KEY, LOGI_MULTI, MOUSE, ROG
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


def rog(h, rid, sub, offset, scale):
    length = report_lengths(h.get_report_descriptor(), 0x90).get(rid, 0)
    if 12 <= length <= 128:
        q = bytes((rid, 0x12, sub))
        r = ask(h, q.ljust(length, b"\0"), q if rid else q[1:], 500)
        if not rid:
            r = b"\0" + r
        if len(r) >= 12 and any(r[3:]):
            return r[offset] * scale if sub != 7 or r[offset] else None


def razer(h, kind):
    if report_lengths(h.get_report_descriptor(), 0xB0).get(0) != 91:
        return None
    for tid in (0x9F,) if kind == KEY else (0x1F, 0x3F, 0xFF, 0x08, 0x9F):
        q = bytearray(90)
        q[1] = tid
        q[5:8] = b"\x02\x07\x80"
        q[88] = reduce(xor, q[2:88])
        h.send_feature_report(b"\0" + q)
        time.sleep(0.025)
        r = bytes(h.get_feature_report(0, 91))
        if len(r) == 91:
            r = r[1:]
        if len(r) == 90 and r[0] == 2 and r[1:8] == q[1:8] and reduce(xor, r[2:89]) == 0:
            return round(r[9] * 100 / 255)


READERS = {
    "mckey": mckey,
    "nano": nano,
    "g3": g3,
    "modern": modern,
    "via": via,
    "evision": evision,
    "glw": glw,
    "mchose": mchose,
    "rog": rog,
    "razer": razer,
}


def result(kind, name, identity, level, status="timeout"):
    if type(level) is int and 0 <= level <= 100:
        return Observation(
            kind, "ok", level, datetime.now().strftime("%H:%M:%S"), model=name, identity=identity
        )
    return Observation(kind, status, model=name, identity=identity)


def hidpp(h, slots, identity, short=False, deadline=None):
    """Discover device type via feature 0005, then ask only for battery status."""
    for slot in slots:
        if deadline is not None and time.monotonic() >= deadline:
            break

        def call(feature, fn, payload=b"", *, slot=slot):
            header = bytes((0x10 if short else 0x11, slot, feature, fn * 16 + 11))
            frame = (header + payload).ljust(7 if short else 20, bytes(1))
            if deadline is not None and time.monotonic() >= deadline:
                return b""
            if h.write(frame) != len(frame):
                return b""
            end = time.monotonic() + 0.28
            if deadline is not None:
                end = min(end, deadline)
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
                if packet[:4] == header:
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
        yield result(kind, title, identity + str(slot), level, "unsupported")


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
