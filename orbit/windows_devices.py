"""Read Windows device properties, grouping composite HID nodes by ContainerId."""

import ctypes as C
import os
from collections import defaultdict
from ctypes import wintypes as W

from .containers import (
    CATEGORY,
    CONNECTED,
    LEVEL,
    Property,
    decode_property,
    read_containers,
)

STANDARD = "a45c254e-df1c-4efd-8020-67d146a850e0"
CONTAINER = Property("8c7ed206-3f8a-4827-b3ab-ae9e1faefc6c", 2)
FRIENDLY = Property(STANDARD, 14)
CLASS = Property(STANDARD, 9)


class WindowsDevices:
    def __init__(self):
        self.disconnected = set()
        cm = C.WinDLL("cfgmgr32")
        ref = C.POINTER(W.DWORD)
        self.size = cm.CM_Get_Device_ID_List_SizeW
        self.size.argtypes = [ref, W.LPCWSTR, W.DWORD]
        self.ids = cm.CM_Get_Device_ID_ListW
        self.ids.argtypes = [W.LPCWSTR, W.LPWSTR, W.DWORD, W.DWORD]
        self.locate = cm.CM_Locate_DevNodeW
        self.locate.argtypes = [ref, W.LPCWSTR, W.DWORD]
        self.prop = cm.CM_Get_DevNode_PropertyW
        self.prop.argtypes = [W.DWORD, C.POINTER(Property), ref, C.c_void_p, ref, W.DWORD]
        self.status = cm.CM_Get_DevNode_Status
        self.status.argtypes = [ref, ref, W.DWORD, W.DWORD]

    def get(self, node, key):
        buf = C.create_string_buffer(2048)
        n, typ = W.DWORD(len(buf)), W.DWORD()
        if self.prop(node, C.byref(key), C.byref(typ), buf, C.byref(n), 0):
            return None
        return decode_property(typ.value, buf.raw[: n.value])

    def nodes(self):
        present = 0x100
        count = W.DWORD()
        if self.size(C.byref(count), None, present) or not 0 < count.value < 4000000:
            return
        buf = C.create_unicode_buffer(count.value)
        if self.ids(None, buf, count, present):
            return
        for key in buf[:].upper().split("\0"):
            if not key.startswith(("BTH", "HID\\", "USB\\", "SWD\\DEVQUERY")):
                continue
            node = W.DWORD()
            if self.locate(C.byref(node), key, 0):
                continue
            group = self.get(node, CONTAINER)
            if not group or group in ("0" * 32, "0000000000000000ffffffffffffffff"):
                continue
            state, problem = W.DWORD(), W.DWORD()
            if self.status(C.byref(state), C.byref(problem), node, 0):
                continue
            if state.value & 0x02000000:  # DN_DEVICE_DISCONNECTED
                # Retain the group mapping so a lingering HID interface
                # cannot reappear as an independent, connected peripheral.
                self.disconnected.add(key)
            yield key, group, node


def instance_key(path):
    path = path.decode("utf-8", "ignore").upper().removeprefix("\\\\?\\")
    # A Bluetooth path can contain both a service and an interface UUID.
    base, sep, suffix = path.rpartition("#{")
    if sep and suffix.endswith("}") and "#" not in suffix:
        path = base
    return path.replace("#", "\\")


def categories(text):
    return {k for k in ("mouse", "keyboard") if "input." + k in (text or "").lower().split("\0")}


def add_categories(info, text):
    if not isinstance(text, str):
        return
    info["categories"].update(categories(text))
    if any(
        x.startswith(("audio.", "input.gaming.", "phone.", "computer.", "multimedia."))
        for x in text.lower().split("\0")
    ):
        info["non_input"] = True


def bluetooth_key(key):
    # Classic, LE and the corresponding HID service UUIDs.
    return key.upper().startswith(
        ("BTHENUM\\", "BTHLE\\", "BTHLEDEVICE\\", "HID\\{00001812-", "HID\\{00001124-")
    )


def bluetooth_hid(entry):
    return entry.get("bus_type") == 2 or bluetooth_key(instance_key(entry.get("path", b"")))


def add_level(info, value):
    if type(value) is int and 0 <= value <= 100:
        info["levels"].add(value)


def discover(entries=()):
    """Index only present device nodes. No device writes, drivers or pairing."""
    index = {}
    groups = defaultdict(
        lambda: {"names": [], "levels": set(), "kinds": set(), "categories": set()}
    )
    if os.name != "nt":
        return index, groups
    bt_keys = {instance_key(e["path"]) for e in entries if e.get("path") and bluetooth_hid(e)}
    db = WindowsDevices()
    for key, group, node in db.nodes():
        index[key] = group
        info = groups[group]
        if bluetooth_key(key) or key in bt_keys:
            info["bluetooth"] = True
        if key in db.disconnected:
            if key.startswith(("BTHLE\\DEV_", "BTHENUM\\DEV_")) or key in bt_keys:
                info["connected"] = False
            continue
        connected = db.get(node, CONNECTED)
        if connected is False:
            info["connected"] = False
            continue
        if connected is True:
            info.setdefault("connected", True)
        kind = (db.get(node, CLASS) or "").lower()
        if kind in ("keyboard", "mouse"):
            info["kinds"].add(kind)
        add_categories(info, db.get(node, CATEGORY))
        add_level(info, db.get(node, LEVEL))
        name = db.get(node, FRIENDLY)
        if name and name not in info["names"]:
            if key.startswith(("BTHLE\\DEV_", "BTHENUM\\DEV_")):
                info["names"].insert(0, name)
            else:
                info["names"].append(name)

    bluetooth = {key for key, group in groups.items() if group.get("bluetooth")}
    try:
        containers = read_containers(bluetooth)
    except (OSError, AttributeError):
        containers = {}
    for cid, values in containers.items():
        info = groups[cid]
        if type(values.get("connected")) is bool:
            info["connected"] = values["connected"]
        add_categories(info, values.get("category"))
        if isinstance(values.get("name"), str) and values["name"]:
            info["names"].insert(0, values["name"])
        add_level(info, values.get("level"))
    return index, groups
