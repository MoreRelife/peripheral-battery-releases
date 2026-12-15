"""Group physical devices, resolve battery sources and select one per class."""

import hashlib
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from . import windows_devices
from .atk import poll_mouse
from .hid_battery import read_battery
from .profiles import (
    COMPX,
    KEY,
    LOGI_MULTI,
    MOUSE,
    RAZER_DIRECT,
    RAZER_KEY,
    RAZER_MOUSE,
    RS7_PIKACHU,
    WIRED_COMPX,
    WIRED_KEYBOARDS,
    is_a7x_ultra,
    is_rs7_wired,
    profiles,
)
from .protocols import (
    IO_ERRORS, READERS, a7x_session, a7x_settings, logi, opened, razer_reading, result, rog_omni,
    rs7_polling_hz,
)
from .state import Observation, is_evo80


def role(entries, info, matched):
    # A named/confirmed vendor interface takes precedence over emulated inputs.
    if len(matched) == 1:
        return next(iter(matched))
    if len(matched) > 1:
        return None
    categories = info.get("categories", set())
    if len(categories) == 1:
        return next(iter(categories))
    kinds = set(info.get("kinds", set()))
    for e in entries:
        if e.get("usage_page") == 1 and e.get("usage") in (2, 6):
            kinds.add(MOUSE if e["usage"] == 2 else KEY)
    if len(kinds) == 1:
        return next(iter(kinds))
    if len(kinds) == 2 or info.get("bluetooth") or info.get("levels"):
        names = " ".join([e.get("product_string") or "" for e in entries] + info.get("names", []))
        words = re.findall(r"\b(mouse|keyboard)\b|(鼠标|键盘|滑鼠|鍵盤)", names.lower())
        roles = {MOUSE if (a or b) in ("mouse", "鼠标", "滑鼠") else KEY for a, b in words}
        if len(roles) == 1:
            return next(iter(roles))


def system_name(info, entries, kind):
    fallback = ""
    for text in info.get("names", []) + [e.get("product_string") for e in entries]:
        if text and text.lower() not in (
            "hid keyboard device",
            "hid-compliant mouse",
            "usb input device",
            "bluetooth le device",
            "bluetooth low energy gatt compliant hid device",
            "bluetooth hid device",
            "hid keyboard",
            "hid mouse",
            "battery service",
            "hid 键盘设备",
            "符合 hid 标准的鼠标",
            "蓝牙 hid 设备",
            "电池服务",
        ):
            name = " ".join(text.split())[:72]
            if strip_transport(name):
                return name
            fallback = fallback or name
    return fallback or ("键盘" if kind == KEY else "鼠标")


def is_named_wireless(entries, title):
    # Show a named but unreadable wireless product only if it is unambiguous.
    # A generic USB receiver alone isn't evidence that a peripheral is paired.
    text = " ".join([title] + [e.get("product_string") or "" for e in entries]).casefold()
    if not re.search(r"wireless|2[.]4\s*g|无线|無線|bluetooth|lightspeed|hyperspeed|蓝牙|藍牙", text):
        return False
    if re.search(r"headset|audio|gamepad|controller|耳机|手柄", text):
        return False
    # Require a product name in addition to generic receiver/transport terms.
    name = strip_transport(title)
    return bool(name and re.search(r"mouse|keyboard|键盘|鼠标|滑鼠|鍵盤|[a-z]\d", title.casefold()))


def strip_transport(name):
    return re.sub(
        r"\b(?:usb|wireless|wired|receiver|dongle|bluetooth|ble|bt|2\.4\s*g(?:hz)?|"
        r"mouse|keyboard|gaming|lightspeed|hyperspeed)\b|接收器|无线|無線|蓝牙|藍牙|鼠标|键盘|滑鼠|鍵盤",
        " ", name.casefold(),
    ).strip(" ._-()")


def cable_profile(entries):
    """Identify known cables even if the vendor collection is not exposed."""
    for entry in entries:
        if entry.get("bus_type") not in (None, 0, 1):
            continue
        pair = entry["vendor_id"], entry["product_id"]
        if pair in WIRED_COMPX:
            return MOUSE, COMPX[pair]
        if pair in WIRED_KEYBOARDS:
            return KEY, WIRED_KEYBOARDS[pair]
    return None


def connection_type(entries, kind, cable):
    if not entries or any(e.get("bus_type") not in (None, 0, 1) for e in entries):
        return ""
    if cable:
        return "wired"
    # The A7X 3837:1009 receiver presents a USB mouse to the host without
    # mentioning the wireless link in its product string.
    if kind == MOUSE and any(is_a7x_ultra(e) for e in entries):
        return "receiver"
    names = " ".join(e.get("product_string") or "" for e in entries).lower()
    ids = {(e["vendor_id"], e["product_id"]) for e in entries}
    for vid, pid in ids:
        if vid == 0x1532 and pid in RAZER_MOUSE | RAZER_KEY:
            return "wired" if pid in RAZER_DIRECT else "receiver"
    if ids.intersection(COMPX) or (0x36B0, 0x3002) in ids or (0x36B0, 0x3071) in ids:
        return "receiver"
    if re.search(r"receiver|dongle|接收器|2[.]4\s*g|无线接收", names):
        return "receiver"
    if re.search(r"bluetooth|wireless|无线|蓝牙|lightspeed|hyperspeed", names):
        return ""
    if re.search(r"\bwired\b|\bcable\b|有线", names):
        return "wired"
    # An unknown USB receiver may present as an ordinary USB keyboard.
    # Report only the bus, with no inference about a battery or charging.
    if kind and any(
        e.get("usage_page") == 1
        and e.get("usage") == (2 if kind == MOUSE else 6)
        and e.get("bus_type") == 1
        for e in entries
    ):
        return "usb"
    if re.search(r"\busb\b", names) and re.search(r"keyboard|mouse|键盘|鼠标", names):
        return "usb"
    return ""


def device_family(reading):
    # EVO80 appends the selected Bluetooth slot to its advertised name.
    if reading.device == KEY and is_evo80(reading.model):
        return (KEY, "evo80")
    model = strip_transport(reading.model)
    # Normalize connection suffixes only when a model identifier remains.
    if re.search(r"[a-z]", model) and re.search(r"\d", model):
        return (reading.device, " ".join(model.split()))
    return (reading.device, reading.model.casefold())


def preferred(candidates):
    """One card per device class. Keep a valid reply over a timeout."""
    candidates = list(candidates)
    direct = {
        device_family(v)
        for v in candidates
        if v.connection in ("wired", "bluetooth") and v.model and v.model not in ("鼠标", "键盘")
    }
    best = {}
    for value in candidates:
        # A matching receiver can stay plugged in after a transport switch.
        if value.connection == "receiver" and device_family(value) in direct:
            continue
        old = best.get(value.device)
        if old is None or priority(value) > priority(old):
            best[value.device] = value
    return list(best.values())


def priority(reading):
    # An ordinary USB input without a battery must not hide another device's reading.
    return (
        reading.percent is not None and reading.status == "ok",
        reading.connection == "wired",
        reading.connection == "bluetooth",
        reading.connection != "usb",
        reading.dpi is not None or reading.polling_source == "device",
    )


def with_connection(reading, connection):
    # EVO80 tri-mode PCB specifications, not a measurement of input events.
    # https://www.qwertykeys.com/products/evo80
    if reading.device == KEY and is_evo80(reading.model) and reading.polling_hz is None:
        hz = {"receiver": 1000, "wired": 1000, "bluetooth": 125}.get(connection)
        if hz:
            return replace(reading, connection=connection, polling_hz=hz, polling_source="spec")
    return replace(reading, connection=connection)


def rs7_reading(entries, tag):
    keyboard = Observation(KEY, "ok", model=RS7_PIKACHU, identity=tag,
                           connection="wired", usb_powered=True)
    controls = [
        e for e in entries if is_rs7_wired(e)
        and (e.get("interface_number"), e.get("usage_page"), e.get("usage")) == (1, 0xFF60, 0x61)
    ]
    # Never open a key or pointer collection. A busy control endpoint does
    # not mean the USB keyboard itself disconnected.
    if len(controls) == 1:
        try:
            with opened(controls[0]) as h:
                hz = rs7_polling_hz(h)
            if hz is not None:
                return replace(keyboard, polling_hz=hz, polling_source="device")
        except IO_ERRORS:
            pass
    return keyboard


def probe_physical(job):
    group, entries, info = job
    tag = hashlib.sha256(group.encode()).hexdigest()[:16]
    # Bluetooth may reuse a USB VID/PID. Resolve transport before looking
    # at any proprietary USB profile, even if Windows lacks a percentage.
    if info.get("bluetooth") or any(windows_devices.bluetooth_hid(e) for e in entries):
        return probe_bluetooth(entries, info, tag)
    if any(is_rs7_wired(e) for e in entries):
        # Confirm the keyboard is present before using its settings interface.
        if any(
            is_rs7_wired(e) and (e.get("usage_page"), e.get("usage")) == (1, 6)
            for e in entries
        ):
            return [rs7_reading(entries, tag)]
        return []
    jobs = [(e, *m) for e in entries for m in profiles(e)]
    if info.get("non_input") and not info.get("categories") and not jobs:
        return []
    roles = {m[1] for m in jobs}
    cable = cable_profile(entries)
    if cable:
        kind, title = cable
    else:
        kind = role(entries, info, roles)
        title = jobs[0][2] if jobs else system_name(info, entries, kind)
    connection = connection_type(entries, kind, cable)
    if connection in ("wired", "usb") and not jobs and not cable:
        product = system_name({}, entries, kind)
        if product not in ("鼠标", "键盘"):
            title = product
    readings = probe_sources(entries, info, jobs, tag, kind, title, connection)
    return [with_connection(reading, connection) for reading in readings]


def standard_level(entries):
    levels = {}
    for entry in entries:
        if entry.get("usage_page") not in (1, 6, 12, 0x84, 0x85) or not entry.get("path"):
            continue
        try:
            with opened(entry) as h:
                level, source = read_battery(h)
            if level is not None:
                levels.setdefault(level, source)
        except IO_ERRORS:
            continue
    return next(iter(levels.items())) if len(levels) == 1 else (None, "")


def published_level(info, entries):
    levels = {n for n in info.get("levels", ()) if type(n) is int and 0 <= n <= 100}
    if len(levels) == 1:
        return next(iter(levels)), "Windows"
    return standard_level(entries)


def probe_bluetooth(entries, info, tag):
    connected = info.get("connected")
    # Pairing leaves cached nodes and battery data behind. A bare PnP
    # record without either a connected container or active HID is not live.
    if connected is False or (connected is not True and not entries):
        return []
    kind = role(entries, info, set())
    title = system_name(info, entries, kind)
    if info.get("non_input") and not info.get("categories"):
        return []
    if is_evo80(title):
        kind = KEY
    if kind is None:
        return []
    level, source = published_level(info, entries)
    reading = result(kind, title, tag, level, "unsupported")
    return [with_connection(replace(reading, detail=source), "bluetooth")]


def with_performance(battery, reading):
    return replace(battery, dpi=reading.dpi, dpi_y=reading.dpi_y,
                   polling_hz=reading.polling_hz, polling_source=reading.polling_source)


def probe_sources(entries, info, jobs, tag, kind, title, connection):
    # A published charge belongs to the whole container, not every HID collection.
    multi = any(
        (e["vendor_id"], e["product_id"]) == (0x0B05, 0x1ACE)
        or (e["vendor_id"] == 0x046D and e["product_id"] in LOGI_MULTI)
        for e in entries
    )
    if multi:
        if any((e["vendor_id"], e["product_id"]) == (0x0B05, 0x1ACE) for e in entries):
            return list(rog_omni(entries, tag))
        return preferred(logi(entries, tag))
    battery = None
    if kind:
        percent, source = published_level(info, entries)
        if percent is not None:
            battery = replace(result(kind, title, tag, percent), detail=source)
    if kind == MOUSE and len(jobs) == 1 and jobs[0][3] == "mchose_a7x":
        entry = jobs[0][0]
        # Include contention, both GETs and the wake-up retry in a single
        # budget. The parent worker has 5 s including interpreter startup.
        deadline = time.monotonic() + 3.85
        read_charge = READERS["mchose_a7x"]
        try:
            with a7x_session(tag), opened(entry) as h:
                if battery is None:
                    try:
                        level = read_charge(h, deadline=deadline)
                        battery = result(MOUSE, title, tag, level)
                    except IO_ERRORS:
                        battery = result(MOUSE, title, tag, None, "error")
                # Charge and profile are separate GETs. The receiver may
                # become responsive between them as the mouse wakes up.
                if entry.get("bus_type") == 1:
                    settings = a7x_settings(h, deadline=deadline)
                    battery = replace(battery, **settings)
                    # A valid profile after a missed charge is evidence of a
                    # responsive receiver. Retry only the missing charge.
                    if settings and battery.percent is None:
                        level = read_charge(h, deadline=deadline, after_profile=True)
                        if level is not None:
                            battery = replace(result(MOUSE, title, tag, level), **settings)
        except IO_ERRORS:
            if battery is None:
                battery = result(MOUSE, title, tag, None, "error")
        return [battery]
    if kind and any(j[3] == "razer" for j in jobs):
        for e, role_name, _, protocol, _ in jobs:
            if protocol != "razer" or role_name != kind:
                continue
            try:
                with opened(e) as h:
                    value = razer_reading(h, e["product_id"], kind, title, tag, battery)
                if value is not None:
                    return [value]
            except IO_ERRORS:
                continue
        return [battery or result(kind, title, tag, None, "unsupported")]
    if entries and entries[0]["vendor_id"] == 0x046D:
        observations = preferred(logi(entries, tag))
        if battery:
            matches = [o for o in observations if o.device == kind]
            if len(matches) == 1:
                battery = with_performance(battery, matches[0])
            return [battery]
        if observations:
            return observations
    if battery:
        return [battery]
    if not entries:
        return []
    if not jobs and kind and (connection in ("wired", "usb") or is_named_wireless(entries, title)):
        return [result(kind, title, tag, None, "unsupported")]
    return probe_profiles([job for job in jobs if job[3] != "razer"], tag)


def probe_profiles(jobs, tag):
    best = {}
    for entry, kind, name, protocol, args in jobs:
        if kind in best and best[kind].status == "ok":
            continue
        try:
            if protocol is None:
                answer = result(kind, name, tag, None, "unsupported")
            elif protocol == "atk":
                answer = replace(poll_mouse(entry), model=name, identity=tag)
            else:
                with opened(entry) as h:
                    level = READERS[protocol](h, *args)
                answer = result(kind, name, tag, level)
        except IO_ERRORS:
            answer = result(kind, name, tag, None, "error")
        if kind not in best or answer.status == "ok" or best[kind].status == "error":
            best[kind] = answer
    return list(best.values())


def group_key(e, index):
    path = e.get("path", b"")
    # Windows appends a KBD reference string to keyboard collections.
    # Keep them grouped with the rest of the same composite USB device.
    if path and path[-4:].upper() == b"\\KBD" and (is_a7x_ultra(e) or is_rs7_wired(e)):
        path = path[:-4]
    key = windows_devices.instance_key(path)
    if key in index:
        return index[key]
    # Fallback for devices whose PnP container is unavailable.
    parts = key.split(chr(92))
    if len(parts) >= 3:
        device = re.sub(r"&(MI_|COL)[0-9A-F]{2}", "", parts[1])
        return device + "#" + re.sub(r"&[0-9A-F]{4}$", "", parts[2])
    ident = e.get("serial_number") or ""
    return "{:04x}:{:04x}:{}:{}".format(e["vendor_id"], e["product_id"], e.get("bus_type"), ident)


def isolated_probe(job):
    try:
        return probe_physical(job)
    except IO_ERRORS:
        return []


def scan_devices(entries=None, inventory=None):
    """Resolve individual receivers before selecting one keyboard and one mouse."""
    if entries is None:
        import hid

        entries = hid.enumerate()
        if inventory is None:
            try:
                inventory = windows_devices.discover(entries)
            except IO_ERRORS:
                inventory = None
    index, info = inventory or ({}, {})
    groups = {}
    for entry in entries:
        key = group_key(entry, index)
        groups.setdefault(key, []).append(entry)
    for key, group in info.items():
        if group.get("levels") or (group.get("bluetooth") and group.get("connected")):
            groups.setdefault(key, [])
    jobs = [
        (key, sorted(rows, key=lambda e: e.get("path", b"")), info.get(key, {}))
        for key, rows in sorted(groups.items())
    ]
    with ThreadPoolExecutor(max_workers=6) as pool:
        values = preferred(v for group in pool.map(isolated_probe, jobs) for v in group)
    answers = {v.device: v for v in values}
    if KEY not in answers and any(is_rs7_wired(e) for e in entries):
        # A control interface can appear before the keyboard collection.
        # Ask for a follow-up without inventing a connected device.
        answers[KEY] = Observation(KEY, "absent", detail="rs7-partial")
    return [answers.get(k, Observation(k, "absent")) for k in (MOUSE, KEY)]
