"""Classic Bluetooth and BLE fixtures. No pairing or physical device access."""

from contextlib import nullcontext
from unittest import TestCase
from unittest.mock import Mock, patch

from orbit import windows_devices as wd
from orbit.containers import decode_property
from orbit.providers import preferred, scan_devices
from orbit.state import DeviceState, Observation


def hid_entry(usage=2, name="Bluetooth Mouse", path=b"mouse", **extra):
    return {
        "vendor_id": 0xFFF0,
        "product_id": 0x0001,
        "usage_page": 1,
        "usage": usage,
        "bus_type": 2,
        "path": path,
        "product_string": name,
        **extra,
    }


def inventory(connected=True, **extra):
    return (
        {"MOUSE": "dev"},
        {
            "dev": {
                "bluetooth": True,
                "connected": connected,
                "levels": {64},
                "kinds": {"mouse"},
                **extra,
            }
        },
    )


class BluetoothTests(TestCase):
    def test_ble_container_joins_battery_name_and_hid_collections(self):
        db = Mock(disconnected=set())
        db.nodes.return_value = [
            ("BTHLE\\DEV_TEST", "cid", 1),
            ("BTHLEDEVICE\\SVC", "cid", 2),
            ("HID\\MOUSE", "cid", 3),
            ("HID\\KEYS", "cid", 4),
        ]
        data = {
            (1, bytes(wd.FRIENDLY)): "My Mouse",
            (2, bytes(wd.LEVEL)): 0,
            (3, bytes(wd.CLASS)): "Mouse",
            (4, bytes(wd.CLASS)): "Keyboard",
        }
        db.get.side_effect = lambda node, key: data.get((node, bytes(key)))
        snapshot = {"cid": {"connected": True, "category": "Input.Mouse\0Input.Pointer"}}
        entries = [hid_entry(path=b"HID#MOUSE"), hid_entry(6, path=b"HID#KEYS")]
        with (
            patch.object(wd, "WindowsDevices", return_value=db),
            patch.object(wd, "read_containers", return_value=snapshot),
            patch("orbit.providers.opened") as opened,
        ):
            info = wd.discover(entries)
            m, k = scan_devices(entries, info)
            opened.assert_not_called()
        self.assertEqual(
            (m.connection, m.model, m.percent, m.detail), ("bluetooth", "My Mouse", 0, "Windows")
        )
        self.assertEqual(k.status, "absent")

    def test_classic_container_only_needs_connected_state(self):
        db = Mock(disconnected=set())
        db.nodes.return_value = [("BTHENUM\\DEV_EXAMPLE", "a", 1)]
        db.get.return_value = None
        snapshot = {
            "a": {
                "connected": True,
                "category": "Input.Keyboard",
                "name": "Office Keys",
                "level": 100,
            }
        }
        with (
            patch.object(wd, "WindowsDevices", return_value=db),
            patch.object(wd, "read_containers", return_value=snapshot),
        ):
            m, k = scan_devices([], wd.discover())
        self.assertEqual(
            (m.status, k.model, k.percent, k.connection),
            ("absent", "Office Keys", 100, "bluetooth"),
        )

    def test_disconnected_overrides_live_hid_and_cached_level(self):
        with patch("orbit.providers.opened") as opened:
            for entries in ([], [hid_entry()]):
                self.assertEqual(
                    [r.status for r in scan_devices(entries, inventory(False))],
                    ["absent", "absent"],
                )
            opened.assert_not_called()
        self.assertEqual(scan_devices([], inventory(None))[0].status, "absent")

    def test_classic_and_le_service_paths_without_bus_metadata(self):
        for prefix in ("00001812", "00001124"):
            path = ("\\\\?\\HID#{" + prefix + "-0000-1000-8000-00805F9B34FB}#ABC#{guid}").encode()
            entry = hid_entry(path=path)
            entry.pop("bus_type")
            self.assertTrue(wd.bluetooth_hid(entry))
            self.assertIn(prefix, wd.instance_key(path))
            with patch("orbit.providers.opened", side_effect=OSError):
                m, _ = scan_devices([entry])
            self.assertEqual((m.connection, m.status), ("bluetooth", "unsupported"))

    def test_no_usb_vendor_queries_on_bluetooth_even_with_same_id(self):
        for vid, pid in [(0x373B, 0x11D9), (0x046D, 0xC52B), (0x0B05, 0x1ACE), (0x36B0, 0x300E)]:
            entries = [
                hid_entry(vendor_id=vid, product_id=pid),
                hid_entry(vendor_id=vid, product_id=pid, usage_page=0xFF02),
            ]
            h = Mock()
            h.get_report_descriptor.return_value = b""
            with (
                patch("orbit.providers.opened", return_value=nullcontext(h)),
                patch("orbit.providers.profiles") as profiles,
                patch("orbit.providers.logi") as logi,
                patch("orbit.providers.rog_omni") as rog,
            ):
                m, k = scan_devices(entries)
                for fn in (profiles, logi, rog, h.write, h.send_feature_report, h.read):
                    fn.assert_not_called()
                self.assertEqual((m.connection, k.status, m.percent), ("bluetooth", "absent", None))

    def test_conflicting_levels_only_use_declared_hid_battery(self):
        h = Mock()
        h.get_report_descriptor.return_value = bytes.fromhex(
            "05 06 85 01 09 20 15 00 25 64 75 08 95 01 b1 02"
        )
        h.get_feature_report.return_value = bytes([1, 38])
        with patch("orbit.providers.opened", return_value=nullcontext(h)):
            info = inventory(levels={40, 68})
            mouse, _ = scan_devices([hid_entry()], info)
            self.assertEqual((mouse.percent, mouse.detail), (38, "HID Battery Strength"))
            h.get_feature_report.return_value = bytes([1, 255])
            mouse, _ = scan_devices([hid_entry()], info)
            self.assertIsNone(mouse.percent)
            self.assertIsNone(mouse.charging)
            h.read.assert_not_called()

    def test_invalid_levels_do_not_turn_into_zero_or_100(self):
        for bad in (-1, False, 101, 255, "95"):
            m, _ = scan_devices([], inventory(levels={bad}))
            self.assertEqual((m.status, m.percent), ("unsupported", None))

    def test_non_input_and_ambiguous_devices_stay_hidden(self):
        for inv in (
            inventory(non_input=True),
            inventory(kinds={"mouse", "keyboard"}),
            inventory(kinds=set(), names=["Audio headset"]),
        ):
            self.assertTrue(all(r.status == "absent" for r in scan_devices([], inv)))

    def test_bt_slots_override_evo80_receiver_and_do_not_inherit_value(self):
        receiver = Observation("keyboard", "ok", 76, model="EVO80", connection="receiver")
        state = DeviceState()
        state.accept(receiver)
        for slot in range(1, 4):
            name = f"EVO80 BT{slot}"
            _, k = scan_devices(
                [], inventory(kinds={"mouse", "keyboard"}, levels=set(), names=[name])
            )
            self.assertEqual(preferred([receiver, k]), [k])
            state.accept(k)
            self.assertEqual(state.caption, "蓝牙连接 · 未上报电量")
            self.assertIn("Fn + D", state.tooltip())
            self.assertIsNone(state.percent)
            self.assertIsNone(state.current.charging)

    def test_stale_and_reconnect_transitions(self):
        state = DeviceState()
        for connection in ["wired", "bluetooth", "receiver", "bluetooth"]:
            state.accept(Observation("mouse", "timeout", connection=connection))
            self.assertIsNone(state.percent)
            state.accept(Observation("mouse", "ok", 43, "10:00:31", connection=connection))
            if connection == "bluetooth":
                self.assertIn("蓝牙连接", state.tooltip())
                self.assertIn("10:00:31", state.caption)
        state.accept(Observation("mouse", "absent"))
        self.assertIsNone(state.percent)
        state.accept(Observation("mouse", "ok", 0, connection="bluetooth"))
        self.assertEqual(state.caption, "蓝牙连接 · 电量低")

    def test_bluetooth_fallback_with_unavailable_container_api(self):
        db = Mock(disconnected=set())
        db.nodes.return_value = [("MOUSE", "cid", 7)]
        db.get.side_effect = lambda _, key: 56 if key is wd.LEVEL else None
        with (
            patch.object(wd, "WindowsDevices", return_value=db),
            patch.object(wd, "read_containers", side_effect=OSError),
        ):
            entry = hid_entry()
            m, _ = scan_devices([entry], wd.discover([entry]))
            self.assertEqual((m.connection, m.percent), ("bluetooth", 56))

    def test_container_property_types_are_distinct(self):
        self.assertIs(decode_property(17, b"\xff"), True)
        self.assertIs(decode_property(17, b"\x00"), False)
        self.assertIs(type(decode_property(3, b"\x00")), int)
        self.assertIsNone(decode_property(3, b"\xff\xff"))
        self.assertEqual(
            decode_property(0x2012, "Input.Mouse\0Other\0\0".encode("utf-16le")),
            "Input.Mouse\0Other",
        )

    def test_offline_parent_suppresses_cached_hid_when_container_query_unavailable(self):
        db = Mock(disconnected={"BTHLE\\DEV_OTHER"})
        db.nodes.return_value = [("BTHLE\\DEV_OTHER", "other", 1), ("MOUSE", "other", 2)]
        db.get.side_effect = lambda node, key: 80 if key is wd.LEVEL else None
        with (
            patch.object(wd, "WindowsDevices", return_value=db),
            patch.object(wd, "read_containers", return_value={}),
        ):
            entry = hid_entry()
            m, _ = scan_devices([entry], wd.discover([entry]))
            self.assertEqual(m.status, "absent")

    def test_service_uuid_remains_in_unadorned_instance_path(self):
        key = b"HID#{00001812-0000-1000-8000-00805f9b34fb}#1234"
        self.assertTrue(wd.bluetooth_key(wd.instance_key(key)))
