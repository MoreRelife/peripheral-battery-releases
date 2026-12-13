"""Generic HID Battery Strength reader. Only declared, byte-aligned battery
fields are queried. Never subscribe to keyboard or pointer input streams.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Field:
    kind: int
    report: int
    offset: int
    length: int
    maximum: int


def parse_descriptor(data):
    """Parse once for both report lengths and isolated battery fields.

    Ignore a malformed descriptor in full. Partial sizes must never select
    a vendor command or classify a mixed report as battery-only.
    """
    # HID short item tags: usage page, logical min/max, report size/id/count.
    globals_ = {0: 0, 1: 0, 2: 0, 7: 0, 8: 0, 9: 0}
    stack, usage, positions, found = [], [], {}, []
    pos = 0
    while pos < len(data):
        code = data[pos]
        if code == 254:
            if pos + 2 >= len(data):
                return {}, []
            pos += 3 + data[pos + 1]
            if pos > len(data):
                return {}, []
            continue
        n = (0, 1, 2, 4)[code & 3]
        payload = data[pos + 1 : pos + 1 + n]
        if len(payload) != n:
            return {}, []
        pos += 1 + n
        value = int.from_bytes(payload, "little")
        tag, typ = code >> 4, (code >> 2) & 3
        if typ == 1:
            if tag in globals_:
                globals_[tag] = value
            elif tag == 10:
                stack.append(globals_.copy())
            elif tag == 11:
                if not stack:
                    return {}, []
                globals_ = stack.pop()
        elif typ == 2 and tag == 0:
            usage.append(value if n == 4 else (globals_[0] << 16) | value)
        elif typ == 0:
            if tag in (8, 9, 11):
                key = (tag, globals_[8])
                start = positions.get(key, 0)
                size, count = globals_[7], globals_[9]
                positions[key] = start + size * count
                if (
                    tag in (8, 11)
                    and size == 8
                    and count == 1
                    and start % 8 == 0
                    and value & 7 == 2
                    and globals_[1] == 0
                    and globals_[2] in (100, 255)
                    and usage == [0x60020]
                    and globals_[8] <= 255
                ):
                    found.append((key, start // 8, globals_[2]))
            usage = []
    if stack:
        return {}, []
    return positions, [
        Field(*key, offset + 1, (positions[key] + 7) // 8 + 1, maximum)
        for key, offset, maximum in found
        if 8 <= positions[key] <= 1024
    ]


def fields(data):
    return parse_descriptor(data)[1]


def report_lengths(descriptor, tag):
    """Map report IDs to Windows hidapi byte lengths, including the ID byte."""
    positions, _ = parse_descriptor(descriptor)
    return {rid: 1 + (bits + 7) // 8 for (kind, rid), bits in positions.items() if kind == tag >> 4}


def read_strength(h):
    for field in sorted(fields(h.get_report_descriptor()), key=lambda f: -f.kind):
        # An input GET is allowed only for a dedicated battery-only report.
        if field.kind == 8 and field.length != 2:
            continue
        getter = h.get_feature_report if field.kind == 11 else h.get_input_report
        try:
            packet = bytes(getter(field.report, field.length))
        except OSError:
            continue
        if not field.report and len(packet) == field.length - 1:
            packet = b"\0" + packet
        if len(packet) != field.length or packet[0] != field.report:
            continue
        level = packet[field.offset]
        if level <= field.maximum:
            return round(level * 100 / field.maximum)
