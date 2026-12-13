"""Windows device container properties, queried only for Bluetooth peripherals.

Connection and category belong to the container, not necessarily to a PnP
node. Copy values while the DevGetObjects result is alive (devquery.h).
"""

import ctypes as C
from ctypes import wintypes as W
from uuid import UUID


class Property(C.Structure):
    _fields_ = [("fmtid", C.c_ubyte * 16), ("pid", W.DWORD)]

    def __init__(self, guid, pid):
        super().__init__((C.c_ubyte * 16).from_buffer_copy(UUID(guid).bytes_le), pid)


SHELL = "78c34fc8-104a-4aca-9ea4-524d52996e57"
CATEGORY = Property(SHELL, 90)
CONNECTED = Property(SHELL, 55)
NAME = Property("656a3bb3-ecc0-43fd-8477-4ae0404a96cd", 12288)
LEVEL = Property("104ea319-6ee2-4701-bd47-8ddbf425bbe5", 2)
DEVICE_CONTAINER = 2


class CompositeKey(C.Structure):
    _fields_ = [("key", Property), ("store", W.DWORD), ("locale", W.LPCWSTR)]


class DeviceProperty(C.Structure):
    _fields_ = [("key", CompositeKey), ("type", W.DWORD), ("size", W.DWORD), ("buffer", C.c_void_p)]


class DeviceObject(C.Structure):
    _fields_ = [
        ("type", W.DWORD),
        ("id", W.LPCWSTR),
        ("count", W.DWORD),
        ("properties", C.POINTER(DeviceProperty)),
    ]


def decode_property(kind, data):
    if kind in (0x12, 0x2012) and len(data) % 2 == 0:  # STRING or STRING_LIST
        return data.decode("utf-16-le", "replace").strip("\0")
    if kind == 0x0D and len(data) == 16:
        return UUID(bytes_le=data).hex
    if kind == 3 and len(data) == 1:  # BYTE
        return data[0]
    if kind == 17 and len(data) == 1:  # BOOLEAN
        return bool(data[0])


def read_containers(wanted):
    """Return connected state, categories and names only for requested IDs."""
    if not wanted:
        return {}
    cm = C.WinDLL("cfgmgr32")
    get = cm.DevGetObjects
    objects = C.POINTER(DeviceObject)()
    get.argtypes = [
        W.DWORD,
        W.DWORD,
        W.DWORD,
        C.POINTER(CompositeKey),
        W.DWORD,
        C.c_void_p,
        C.POINTER(W.DWORD),
        C.POINTER(C.POINTER(DeviceObject)),
    ]
    get.restype = C.c_long
    free = cm.DevFreeObjects
    free.argtypes = [W.DWORD, C.POINTER(DeviceObject)]
    free.restype = None
    fields = {"connected": CONNECTED, "category": CATEGORY, "name": NAME, "level": LEVEL}
    keys = (CompositeKey * len(fields))(*(CompositeKey(key, 0, None) for key in fields.values()))
    labels = {bytes(key): label for label, key in fields.items()}
    count = W.DWORD()
    if get(DEVICE_CONTAINER, 0, len(keys), keys, 0, None, C.byref(count), C.byref(objects)) < 0:
        return {}
    found = {}
    try:
        for i in range(count.value):
            obj = objects[i]
            try:
                cid = UUID(obj.id or "").hex
            except ValueError:
                continue
            if cid not in wanted:
                continue
            values = {}
            for j in range(obj.count):
                prop = obj.properties[j]
                label = labels.get(bytes(prop.key.key))
                if label and prop.buffer and 0 < prop.size <= 65536:
                    value = decode_property(prop.type, C.string_at(prop.buffer, prop.size))
                    if value is not None:
                        values[label] = value
            found[cid] = values
    finally:
        if objects:
            free(count, objects)
    return found
