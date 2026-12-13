"""Read declared battery fields without subscribing to any HID input stream."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Field:
    kind: int
    report: int
    offset: int
    length: int
    maximum: int
    shift: int
    bits: int
    usage: int


STRENGTH = 0x060020
RELATIVE_CHARGE = 0x850064


def parse_descriptor(data):
    """Parse once for both report lengths and isolated battery fields.

    Ignore a malformed descriptor in full. Partial sizes must never select
    a vendor command or classify a mixed report as battery-only.
    """
    # HID short item tags: usage page, logical min/max, report size/id/count.
    globals_ = {0: 0, 1: 0, 2: 0, 7: 0, 8: 0, 9: 0}
    stack, usage, positions, found = [], [], {}, []
    data_bits = {}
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
                if not value & 1:
                    data_bits[key] = data_bits.get(key, 0) + size * count
                if (
                    tag in (8, 11)
                    and 7 <= size <= 16
                    and count == 1
                    and value & 7 == 2
                    and globals_[1] == 0
                    and globals_[2] < (1 << size)
                    and (
                        (usage == [STRENGTH] and globals_[2] in (100, 255, 1000, 1023, 65535))
                        or (usage == [RELATIVE_CHARGE] and globals_[2] == 100)
                    )
                    and globals_[8] <= 255
                ):
                    found.append((key, start, globals_[2], size, usage[0]))
            usage = []
    if stack:
        return {}, []
    return positions, [
        Field(*key, start // 8 + 1, (positions[key] + 7) // 8 + 1, maximum,
              start % 8, size, code)
        for key, start, maximum, size, code in found
        if positions[key] <= 1024 and (key[0] != 8 or data_bits[key] == size)
    ]


def fields(data):
    return parse_descriptor(data)[1]


def report_lengths(descriptor, tag):
    """Map report IDs to Windows hidapi byte lengths, including the ID byte."""
    positions, _ = parse_descriptor(descriptor)
    return {rid: 1 + (bits + 7) // 8 for (kind, rid), bits in positions.items() if kind == tag >> 4}


def read_battery(h):
    """Return a single unambiguous percentage and its declared HID usage."""
    levels = {}
    reports = {}
    for field in sorted(fields(h.get_report_descriptor()), key=lambda f: -f.kind):
        key = field.kind, field.report
        try:
            if key not in reports:
                getter = h.get_feature_report if field.kind == 11 else h.get_input_report
                reports[key] = bytes(getter(field.report, field.length))
            packet = reports[key]
        except (OSError, AttributeError, ValueError, TypeError):
            continue
        if not field.report and len(packet) == field.length - 1:
            packet = b"\0" + packet
        if len(packet) != field.length or packet[0] != field.report:
            continue
        raw = int.from_bytes(packet[field.offset:field.offset + 3], "little")
        level = (raw >> field.shift) & ((1 << field.bits) - 1)
        if level <= field.maximum:
            label = "HID Battery Strength" if field.usage == STRENGTH else "HID Relative State of Charge"
            levels.setdefault(round(level * 100 / field.maximum), label)
    if len(levels) == 1:
        return next(iter(levels.items()))
    return None, ""


def read_strength(h):
    return read_battery(h)[0]
