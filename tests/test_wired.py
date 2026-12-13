"""Cable discovery, real-vs-unknown readings and transitions with a dongle present."""

import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from orbit.atk import atk_request
from orbit.profiles import profiles
from orbit.providers import preferred, scan_devices
from orbit.state import DeviceState, Observation


def usb(vid, pid, name, page=1, usage=2, iface=1):
    return {
        "vendor_id": vid,
        "product_id": pid,
        "interface_number": iface,
        "product_string": name,
        "usage_page": page,
        "usage": usage,
        "path": f"p{pid}-{page}-{usage}".encode(),
        "bus_type": 1,
    }


def cable_mouse():
    return usb(0x373B, 0x120A, "ATK A9 Air", 0xFF02, 2)


def packet(percent, flag):
    data = bytearray(17)
    data[:2] = b"\x08\x04"
    data[6:8] = bytes([percent, flag])
    data[-1] = (0x55 - sum(data)) & 255
    return bytes(data)


class WiredTests(unittest.TestCase):
    def setUp(self):
        self.handle = Mock()
        self.handle.get_report_descriptor.return_value = bytes.fromhex(
            "85 08 75 08 95 10 81 02 91 02"
        )
        self.handle.write.return_value = 17

    def test_atk_real_zero_and_charging_flag(self):
        with patch("hid.device", return_value=self.handle):
            for percent, flag, charging in [(0, 1, True), (84, 0, False), (100, 255, None)]:
                self.handle.read.side_effect = [b"", packet(percent, flag)]
                m, k = scan_devices([cable_mouse()])
                self.assertEqual(
                    (m.connection, m.percent, m.charging, k.status),
                    ("wired", percent, charging, "absent"),
                )
                self.handle.write.assert_called_with(atk_request())

    def test_atk_rejects_invalid_reply_and_echo(self):
        bad = bytearray(packet(88, 1))
        bad[-1] ^= 1
        self.handle.read.side_effect = [b"", bad, atk_request(), b"", packet(101, 1), b""]
        with patch("hid.device", return_value=self.handle):
            m, _ = scan_devices([cable_mouse()])
        self.assertEqual(
            (m.connection, m.status, m.percent, m.charging), ("wired", "timeout", None, None)
        )

    def test_no_atk_query_on_unmatched_interface_or_layout(self):
        mouse = cable_mouse()
        for wrong in [
            dict(mouse, interface_number=2),
            dict(mouse, usage=4),
            dict(mouse, bus_type=2),
            dict(mouse, product_string="Different model"),
            dict(mouse, product_string=""),
        ]:
            self.assertFalse(list(profiles(wrong)))
        self.handle.get_report_descriptor.return_value = b""
        with patch("hid.device", return_value=self.handle):
            m, _ = scan_devices([mouse])
            self.assertEqual(m.status, "unsupported")
            self.handle.write.assert_not_called()

    def test_keyboard_composite_and_receiver_coexist(self):
        receiver = usb(0x36B0, 0x3002, "EVO80 2.4G", 0xFF60, 0x61)
        wired = [usb(0x36B0, 0x300E, "EVO80", 1, u) for u in (2, 6)]
        self.handle.get_report_descriptor.return_value = b""
        with patch("orbit.providers.opened", return_value=nullcontext(self.handle)):
            for entries in (wired + [receiver], [receiver] + wired):
                m, k = scan_devices(entries)
                self.assertEqual(m.status, "absent")
                self.assertEqual(
                    (k.model, k.connection, k.status, k.percent),
                    ("EVO80", "wired", "unsupported", None),
                )
            _, k = scan_devices([receiver])
            self.assertEqual(k.connection, "receiver")
        self.handle.write.assert_not_called()
        self.handle.send_feature_report.assert_not_called()

    def test_known_wired_keyboard_accepts_standard_hid(self):
        self.handle.get_report_descriptor.return_value = bytes.fromhex(
            "05 06 85 01 09 20 15 00 25 64 75 08 95 01 b1 02"
        )
        self.handle.get_feature_report.return_value = bytes([1, 43])
        with patch("orbit.providers.opened", return_value=nullcontext(self.handle)):
            _, k = scan_devices([usb(0x36B0, 0x300E, "EVO80", usage=6)])
        self.assertEqual((k.connection, k.percent, k.charging), ("wired", 43, None))
        self.handle.write.assert_not_called()

    def test_windows_level_precedes_vendor_on_cable(self):
        e = cable_mouse()
        inventory = ({e["path"].decode().upper(): "a"}, {"a": {"levels": {0}}})
        with patch("hid.device") as device:
            m, _ = scan_devices([e], inventory)
            device.assert_not_called()
        self.assertEqual(
            (m.connection, m.percent, m.charging, m.detail), ("wired", 0, None, "Windows")
        )

    def test_usb_bus_alone_does_not_mean_charging_or_wired(self):
        self.handle.get_report_descriptor.return_value = b""
        with patch("orbit.providers.opened", return_value=nullcontext(self.handle)):
            for name, connection in [
                ("USB Optical Mouse", "usb"),
                ("Wired Mouse", "wired"),
                ("有线鼠标", "wired"),
            ]:
                m, _ = scan_devices([usb(1, 2, name)])
                self.assertEqual(
                    (m.connection, m.status, m.percent, m.charging),
                    (connection, "unsupported", None, None),
                )
            for name in ("USB Receiver", "Wireless Mouse", "2.4G Dongle"):
                m, _ = scan_devices([usb(1, 2, name)])
                self.assertEqual(m.status, "absent")
            m, _ = scan_devices([dict(usb(1, 2, "USB mouse"), bus_type=2)])
            self.assertEqual((m.connection, m.status), ("bluetooth", "unsupported"))
        self.handle.write.assert_not_called()

    def test_selection_with_unrelated_usb_mouse(self):
        other = Observation("mouse", "unsupported", model="USB Mouse", connection="usb")
        rx = Observation("mouse", "ok", 50, model="ATK A9 Air", connection="receiver")
        cable = Observation("mouse", "timeout", model="ATK A9 Air", connection="wired")
        self.assertEqual(preferred([other, rx]), [rx])
        self.assertEqual(preferred([rx, other, cable]), [cable])
        self.assertEqual(preferred([cable, other, rx]), [cable])

    def test_switch_resets_cached_percent_even_when_container_stays_the_same(self):
        state = DeviceState()
        state.accept(Observation("mouse", "ok", 52, connection="receiver"))
        state.accept(Observation("mouse", "unsupported", connection="wired"))
        self.assertEqual((state.value, state.caption), ("—", "有线连接 · 未上报电量"))
        state.accept(Observation("mouse", "ok", 0, connection="wired", charging=True))
        self.assertEqual((state.value, state.caption), ("0%", "有线连接 · 充电中"))
        state.accept(Observation("mouse", "timeout", connection="wired"))
        self.assertNotIn("充电中", state.tooltip())
        self.assertEqual(state.percent, 0)
        state.accept(Observation("mouse", "timeout", connection="receiver"))
        self.assertIsNone(state.percent)

    def test_invalid_charging_metadata_is_rejected(self):
        for values in (
            {"percent": 50, "charging": "yes"},
            {"charging": True},
            {"connection": "fake"},
        ):
            with self.assertRaises(ValueError):
                Observation("keyboard", "ok", **values)
