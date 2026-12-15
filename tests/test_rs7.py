"""Synthetic RS7 collections. Only a simulated vendor GET can read settings."""

import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from orbit.profiles import RS7_PIKACHU, is_rs7_wired
from orbit.protocols import rs7_polling_hz
from orbit.providers import scan_devices
from orbit.state import DeviceState, Observation


def keyboard_entry(page=1, usage=6, name="KEYS"):
    suffix = "\\KBD" if (page, usage) == (1, 6) else ""
    return dict(
        vendor_id=0x373B, product_id=0x1318, product_string="RS7 Air PIKACHU Edition",
        usage_page=page, usage=usage, bus_type=1, interface_number=int(page == 0xFF60),
        path=("\\\\?\\hid#rs7#" + name + "#{hid}" + suffix).encode(),
    )


REPORTS = bytes.fromhex("75 08 96 80 01 81 02 91 02")
RATE_GET = bytes.fromhex("00 02 96 46").ljust(385, b"\0")


def reply(index):
    return bytes([2, 0x96, 0x46, index, 16]).ljust(384, b"\0")


class RS7Tests(unittest.TestCase):
    def setUp(self):
        self.h = Mock()
        self.h.get_report_descriptor.return_value = REPORTS
        self.h.write.return_value = 385
        self.h.read.return_value = reply(2)

    def test_composite_keyboard_needs_no_battery_or_input_access(self):
        rows = [keyboard_entry(), keyboard_entry(1, 6, "EXTRA"), keyboard_entry(1, 2, "POINTER"),
                keyboard_entry(1, 128, "SYSTEM"), keyboard_entry(12, 1, "MEDIA"),
                keyboard_entry(0xFF60, 0x61, "VENDOR")]
        index = {"HID\\RS7\\" + k: "rs7" for k in
                 ("KEYS", "EXTRA", "POINTER", "SYSTEM", "MEDIA", "VENDOR")}
        inventory = {"rs7": {"kinds": {"keyboard", "mouse"}}}
        with (
            patch("orbit.providers.opened", return_value=nullcontext(self.h)) as opened,
            patch("orbit.providers.probe_sources") as probes,
        ):
            mouse, key = scan_devices(rows, (index, inventory))
            self.assertEqual(mouse.status, "absent")
            self.assertEqual((key.model, key.status, key.connection), (RS7_PIKACHU, "ok", "wired"))
            self.assertTrue(key.usb_powered)
            self.assertIsNone(key.percent)
            self.assertIsNone(key.charging)
            partial = scan_devices(rows[2:])
            self.assertEqual([r.status for r in partial], ["absent", "absent"])
            self.assertEqual(partial[1].detail, "rs7-partial")
            self.assertEqual((key.polling_hz, key.polling_source), (2000, "device"))
            opened.assert_called_once_with(rows[-1])
            self.h.write.assert_called_once_with(RATE_GET)
            self.h.read.assert_called_once_with(385, 400)
            probes.assert_not_called()

    def test_vendor_rate_table_and_invalid_responses(self):
        for code, hz in enumerate((8000, 4000, 2000, 1000)):
            self.h.read.return_value = reply(code)
            self.assertEqual(rs7_polling_hz(self.h), hz)
        for frame in (b"", reply(1)[:-1], RATE_GET[1:], reply(4), b"\x03" + reply(2)[1:],
                      b"\x02\x96\x45" + reply(2)[3:]):
            self.h.read.return_value = frame
            self.assertIsNone(rs7_polling_hz(self.h))
        self.h.write.reset_mock()
        self.h.get_report_descriptor.return_value = bytes.fromhex("75 08 95 20 81 02 91 02")
        self.assertIsNone(rs7_polling_hz(self.h))
        self.h.write.assert_not_called()

    def test_busy_or_missing_settings_collection_does_not_hide_keyboard(self):
        vendor = keyboard_entry(0xFF60, 0x61, "VENDOR")
        with patch("orbit.providers.opened", side_effect=OSError("busy")) as opened:
            for controls in ([], [dict(vendor, interface_number=0)], [vendor, vendor], [vendor]):
                _, key = scan_devices([keyboard_entry(), *controls],
                                      ({"HID\\RS7\\KEYS": "rs7", "HID\\RS7\\VENDOR": "rs7"}, {}))
                self.assertEqual((key.status, key.usb_powered, key.polling_hz), ("ok", True, None))
            opened.assert_called_once_with(vendor)

    def test_exact_usb_identity_only(self):
        for difference in ({"bus_type": 2}, {"product_string": "RS7 Air"},
                           {"vendor_id": 0x3837}, {"product_id": 0x1319}):
            self.assertFalse(is_rs7_wired(dict(keyboard_entry(), **difference)))
        e = keyboard_entry()
        _, key = scan_devices([e], ({"HID\\RS7\\KEYS": "bt"}, {
            "bt": {"connected": True, "bluetooth": True, "levels": {43}, "kinds": {"keyboard"}}
        }))
        self.assertEqual((key.connection, key.percent, key.usb_powered), ("bluetooth", 43, False))

    def test_no_false_charge_or_missing_percentage(self):
        state = DeviceState()
        state.accept(scan_devices([keyboard_entry()])[1])
        self.assertEqual(state.panel_status, "已连接  ·  USB 供电")
        self.assertEqual(state.value, "已连接")
        self.assertEqual(state.transport_tag, "有线")
        for word in ("—", "%", "电量", "充电"):
            self.assertNotIn(word, state.tooltip() + state.caption + state.panel_status)
        state.accept(Observation("keyboard", "unsupported", connection="wired", model="Other"))
        self.assertFalse(state.usb_powered)
        self.assertEqual(state.panel_status, "未上报电量")
        for fields in (dict(percent=0), dict(charging=True), dict(connection="bluetooth")):
            with self.assertRaises(ValueError):
                Observation("keyboard", "ok", **dict(dict(usb_powered=True, connection="wired"), **fields))
