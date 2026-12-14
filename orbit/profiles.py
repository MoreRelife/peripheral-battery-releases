"""Match individual vendor collections. A receiver may emulate both input classes."""

MOUSE, KEY = "mouse", "keyboard"
COMPX = {
    (0x373B, 0x120A): "ATK A9 Air",
    (0x373B, 0x11D9): "ATK A9 Air",
    (0x373B, 0x11B6): "ATK A9 Ultimate",
    (0x373B, 0x10C9): "ATK A9 SE",
    (0x373B, 0x1085): "VXE R1 SE+",
    (0x373B, 0x101A): "ATK X1 Pro",
    (0x373B, 0x101B): "ATK Fire X 8K",
    (0x373B, 0x1273): "VXE R1 Pro Max",
    (0x373B, 0x1278): "ATK 8K",
    (0x373B, 0x12A7): "ATK F1 V3 Ultimate+",
    (0x3554, 0xF58A): "VXE R1 Pro",
    (0x3554, 0xF58C): "VXE R1 Pro Max",
    (0x3554, 0xF58F): "VXE R1 SE+",
}
# Cable and receiver often expose identical HID usage pages. Use PID pairs
# for known models and never infer a cable just from a USB parent node.
WIRED_COMPX = {
    (0x373B, 0x120A),
    (0x373B, 0x11B6),
    (0x373B, 0x1273),
    (0x373B, 0x12A7),
    (0x3554, 0xF58C),
    (0x3554, 0xF58F),
}
WIRED_KEYBOARDS = {
    (0x36B0, 0x300E): "EVO80",
    (0x36B0, 0x3075): "Rainy75 V2",
}

ROG = {
    (KEY, "Azoth X", 6, 1): (0x1C25, 0x1C24),
    (KEY, "Azoth Extreme SE", 6, 1): (0x1CF1, 0x1CEF),
    (KEY, "Strix Scope II 96 RX", 6, 1): (0x1B7A, 0x1B78),
    (KEY, "Falchion RX", 11, 1): (0x1B06,),
    (MOUSE, "Harpe Ace Extreme", 5, 1): (0x1B68, 0x1B69, 0x1B67),
    (MOUSE, "Harpe II Ace", 5, 1): (0x1AD0, 0x1C69),
    (MOUSE, "Chakram X", 5, 1): (0x1A1A, 0x1A18),
    (MOUSE, "Gladius III Wireless", 5, 1): (0x197F, 0x197D),
    (MOUSE, "Keris Wireless Aimpoint", 5, 1): (0x1A68, 0x1A6A, 0x1A66),
    (MOUSE, "Keris II Origin", 5, 1): (0x1C0E, 0x1C0C),
    (MOUSE, "Spatha X", 5, 1): (0x1979, 0x1977),
    (MOUSE, "Strix Impact III", 5, 1): (0x1AD7,),
    # kind, name, battery offset, level multiplier, allowed USB product IDs
    (KEY, "Azoth", 6, 1): (0x1A85, 0x1A83),
    (KEY, "Azoth Extreme", 6, 1): (0x1B42, 0x1B3F),
    (KEY, "Falchion", 11, 1): (0x193E, 0x193C),
    (KEY, "Strix Scope II 96", 6, 1): (0x1AB0, 0x1AAE),
    (MOUSE, "Harpe Ace", 5, 1): (0x1A94, 0x1A92),
    (MOUSE, "Harpe Ace Mini", 5, 1): (0x1B65, 0x1B63),
    (MOUSE, "Keris II Ace", 5, 1): (0x1B1A, 0x1B18, 0x1B16),
    (MOUSE, "Keris Wireless", 5, 25): (0x1960, 0x195E),
    (MOUSE, "Gladius III Aimpoint", 5, 1): (0x1A72, 0x1A70),
}
RAZER_KEY = {0x025C, 0x0271, 0x0290, 0x0296, 0x02BA, 0x02C9, 0x02D2, 0x02D5}
RAZER_MOUSE = {
    0x007A,
    0x0088,
    0x0090,
    0x0098,
    0x009A,
    0x009E,
    0x00A6,
    0x00A8,
    0x00B7,
    0x00C1,
    0x00C5,
    0x00DF,
    0x007B,
    0x007D,
    0x0083,
    0x009C,
    0x009F,
    0x00A5,
    0x00AA,
    0x00AB,
    0x00B0,
    0x00B4,
    0x00B6,
    0x00B8,
    0x00B9,
    0x00BF,
    0x00C0,
    0x00C2,
    0x00C3,
    0x00C4,
    0x00C8,
    0x00CC,
    0x00CD,
    0x00D1,
    0x00D7,
    0x00DB,
    0x00DE,
    0x00E6,
    0x0084, 0x008A, 0x0091, 0x0094, 0x0099, 0x00A3, 0x00B2, 0x00BE, 0x00E5,
}
RAZER_WIRED_KEYS = {0x026B, 0x026C, 0x0287, 0x028D, 0x02A5, 0x02D4, 0x02D7}
RAZER_KEY.update(RAZER_WIRED_KEYS)
RAZER_DIRECT = RAZER_WIRED_KEYS | {
    0x007A, 0x0084, 0x008A, 0x0091, 0x0098, 0x0099, 0x009E, 0x00A3,
    0x00A5, 0x00AA, 0x00B2, 0x00B6, 0x00BE, 0x00C0, 0x00C2, 0x00C4,
    0x00CC, 0x00DE, 0x00E5,
}
RAZER_NO_BATTERY = RAZER_WIRED_KEYS | {0x0084, 0x008A, 0x0091, 0x0098, 0x0099, 0x00A3, 0x00B2}
RAZER_FAST_POLL = RAZER_WIRED_KEYS | {
    0x02D2, 0x02D5, 0x0091, 0x009E, 0x009F, 0x00B2, 0x00BE, 0x00BF,
    0x00C1, 0x00C3, 0x00E5, 0x00E6,
}


A7X_ULTRA = "MCHOSE A7X Ultra"
RS7_PIKACHU = "RS7 Air PIKACHU Edition"


def is_rs7_wired(e):
    # This exact USB variant presents keyboard, mouse and vendor collections.
    return (
        (e["vendor_id"], e["product_id"]) == (0x373B, 0x1318)
        and e.get("bus_type") == 1
        and (e.get("product_string") or "").strip().casefold() == RS7_PIKACHU.casefold()
    )


def is_a7x_ultra(e):
    return (
        (e["vendor_id"], e["product_id"]) == (0x3837, 0x1009)
        and e.get("bus_type") in (None, 0, 1)
        and (e.get("product_string") or "").strip().upper() == A7X_ULTRA.upper()
    )


def profiles(e):
    v, p = e["vendor_id"], e["product_id"]
    page, usage = e.get("usage_page", 0), e.get("usage", 0)
    iface = e.get("interface_number")
    name = (e.get("product_string") or "").strip()
    if (v, p) == (0x373B, 0x120A) and (
        e.get("bus_type") not in (None, 0, 1) or iface != 1 or name.upper() != "ATK A9 AIR"
    ):
        return
    if (v, p) in COMPX and (page, usage) == (0xFF02, 2):
        yield MOUSE, COMPX[v, p], "atk", ()
    elif (v, p, page, usage) == (0x373B, 0x1178, 0xFF10, 1):
        yield MOUSE, "ATK 8K Nano", "nano", ()
    elif (v, p, page, usage) == (0x373B, 0x1012, 0xFF1C, 0x92) and "Z87" in name.upper():
        yield KEY, "ATK Z87", "evision", (True,)
    elif (v, p) in ((0x41E4, 0x2001), (0x41E4, 0x2004)) and (page, usage, iface) == (0xFF02, 2, 1):
        yield KEY, "MCHOSE K87" if p == 0x2001 else "MCHOSE G98 Pro", "mckey", ()
    elif (page, usage, iface) == (0xFF01, 1, 2) and is_a7x_ultra(e):
        # A7X has a second vendor collection (FF0B:0104) on this interface.
        yield MOUSE, A7X_ULTRA, "mchose_a7x", ()
    elif v == 0x3837 and p in (0x4245, 0x418C) and (page, usage) == (0xFF01, 0x10):
        yield MOUSE, "MCHOSE G3 V2", "g3", ()
    elif (
        v == 0x3837
        and p in (0x1014, 0x1016, 0x1018, 0x102C, 0x102D, 0x4028)
        and page in (0xFF01, 0xFF0B)
        and usage == 1
    ):
        yield MOUSE, name if "MCHOSE" in name.upper() else "MCHOSE 鼠标", "modern", (False,)
    elif (v, p, page, usage) == (0x3837, 0x1015, 0xFF80, 1):
        yield KEY, "MCHOSE K87 V3", "modern", (True,)
    elif (v, p, page, usage, iface) == (0x36B0, 0x3002, 0xFF60, 0x61, 1):
        # This receiver ID is shared with a VIA-capable keyboard.
        if name.upper().startswith("EVO80"):
            yield KEY, name.removesuffix(" 2.4G"), None, ()
        elif name.upper().startswith("URX CORE75"):
            yield KEY, name.removesuffix(" 2.4G"), "via", ()
    elif v == 0x320F and p in (0x5088, 0x5055) and (page, usage) == (0xFF1C, 0x92):
        if "ATK V75X" in name.upper():
            yield KEY, "ATK V75X", "evision", ()
    elif v == 0x3837 and p in (0x3033, 0x300D) and (page, usage) in ((1, 0), (0xFF31, 0x74)):
        if "K87S" not in name.upper():
            yield KEY, name.removesuffix(" 2.4G") or "MCHOSE 键盘", "glw", ()
    elif (page, usage) == (0xFF01, 1) and (
        (v, p) == (0x5253, 0x1020)
        or (v == 0x3837 and p in (0x100A, 0x100B, 0x100C, 0x1001, 0x1012))
    ):
        yield MOUSE, name if "MCHOSE" in name.upper() else "MCHOSE 鼠标", "mchose", (v,)
    elif v == 0x0B05 and page >= 0xFF00:
        for (kind, model, offset, factor), ids in ROG.items():
            if p not in ids:
                continue
            rid = 2 if kind == KEY else 3
            if iface == (1 if kind == KEY else 0):
                rid = 0
            elif iface != 2 or f"col0{rid}".encode() not in e["path"].lower():
                continue
            yield kind, "ROG " + model, "rog", (rid, 1 if kind == KEY else 7, offset, factor)
    elif (
        v == 0x1532
        and p in RAZER_KEY | RAZER_MOUSE
        and (page >= 0xFF00 or (page, usage) in ((1, 0), (12, 1)))
    ):
        kind = KEY if p in RAZER_KEY else MOUSE
        yield kind, name or ("Razer 键盘" if kind == KEY else "Razer 鼠标"), "razer", (kind,)


LOGI_MULTI = (0xC52B, 0xC532, 0xC534, 0xC548, 0xC547, 0xC52F)
