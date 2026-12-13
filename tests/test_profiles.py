import os
import sys
import tempfile
import unittest
from functools import reduce
from operator import xor
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from orbit.profiles import profiles
from orbit.protocols import evision, glw, hidpp, mchose, razer, rog, via
from orbit.providers import scan_devices
from orbit.settings import TRAY_FONTS, Preferences
from orbit.state import DeviceState, Observation


class ProfileTests(unittest.TestCase):
    def test_filter_extra_inputs(self):
        for v, p in [(0x373B, 0x11D9), (0x36B0, 0x3002), (0x3837, 0x3033), (0, 0)]:
            for u in (2, 6):
                self.assertFalse(
                    list(profiles({"vendor_id": v, "product_id": p, "usage_page": 1, "usage": u}))
                )
        self.assertEqual([r.status for r in scan_devices([])], ["absent", "absent"])

    def test_evo80_does_not_claim_shared_receivers(self):
        e = {
            "vendor_id": 0x36B0,
            "product_id": 0x3002,
            "usage_page": 0xFF60,
            "usage": 0x61,
            "interface_number": 1,
        }
        self.assertFalse(list(profiles(e)))
        e["product_string"] = "EVO80 2.4G"
        self.assertEqual(next(iter(profiles(e)))[:2], ("keyboard", "EVO80"))
        e["path"] = b"receiver"
        with patch("orbit.providers.opened") as opened:
            mouse, keyboard = scan_devices([e])
            opened.assert_not_called()
            self.assertEqual(
                (mouse.status, keyboard.status, keyboard.percent), ("absent", "unsupported", None)
            )
        e["product_string"] = "URX CORE75"
        self.assertEqual(next(profiles(e))[2], "via")
        h = Mock()
        h.write.return_value = 33
        h.read.return_value = b"\x08\0\x07" + bytes(29)
        self.assertIsNone(via(h))
        h.read.return_value = b"\x08\0\x07\x44" + bytes(28)
        self.assertEqual(via(h), 68)

    def test_atk_keyboard(self):
        h = Mock()
        h.write.return_value = 32
        r = bytearray.fromhex("04 01 00 1a 00 00 00 00 45 00")
        h.read.return_value = r
        self.assertEqual(evision(h), 69)
        r[9] = 7
        self.assertIsNone(evision(h))

    def test_mchose_keyboard_checksum(self):
        h = Mock()
        h.write.return_value = 65
        r = bytearray(64)
        r[:2] = b"\xaa\x05"
        r[4] = 56
        r[40] = 128 + 71
        r[3] = sum(r[4:]) % 256
        h.read.return_value = r
        self.assertEqual(glw(h), 71)
        r[3] ^= 1
        self.assertIsNone(glw(h))

    def test_mchose_mouse(self):
        h = Mock()
        h.get_report_descriptor.return_value = bytes.fromhex("85 12 75 08 95 40 b1 02")
        r = bytearray([255] * 65)
        r[:4] = bytes.fromhex("12 f9 ac ad")
        r[11] = 255 ^ 37
        h.get_feature_report.return_value = r
        self.assertEqual(mchose(h, 0x5253), 37)

    def test_rog_both_channels(self):
        h = Mock()
        h.write.return_value = 65
        h.get_report_descriptor.return_value = bytes.fromhex("75 08 95 40 91 02")
        h.read.return_value = bytes.fromhex("12 07 00 00 03 00 00 00 00 00 00")
        self.assertEqual(rog(h, 0, 7, 5, 25), 75)
        h.read.return_value = bytes.fromhex("12 01 00 00 00 32 00 00 00 00 00")
        self.assertEqual(rog(h, 0, 1, 6, 1), 50)

    def test_razer_crc(self):
        h = Mock()
        h.get_report_descriptor.return_value = bytes.fromhex("75 08 95 5a b1 02")
        for kind, tid in (("mouse", 31), ("keyboard", 159)):
            r = bytearray(90)
            r[0] = 2
            r[1] = tid
            r[5:8] = b"\x02\x07\x80"
            r[9] = 204
            r[88] = reduce(xor, r[2:88])
            h.get_feature_report.return_value = bytes([0]) + r
            self.assertEqual(razer(h, kind), 80)
        r[88] ^= 1
        h.get_feature_report.return_value = r
        self.assertIsNone(razer(h, "keyboard"))

    def test_logitech_dual_receiver(self):
        def fake(q):
            data = {
                (0, 0, 5): 3,
                (0, 0, 0x1004): 7,
                (3, 32, 0): 0 if q[1] == 1 else 3,
                (7, 16, 0): 66,
            }
            return (
                q[:4]
                + bytes([data.get((q[2], q[3] & 240, int.from_bytes(q[4:6], "big")), 0)])
                + bytes(15)
            )

        for short in (False, True):
            h = Mock()
            h.write.side_effect = lambda q: len(q)
            h.read.side_effect = lambda *_, h=h: fake(h.write.call_args.args[0])
            devices = list(hidpp(h, [1, 2], "test", short))
            self.assertEqual(len(h.write.call_args.args[0]), 7 if short else 20)
            self.assertEqual([d.percent for d in devices], [66, 66])
        self.assertEqual(
            [(d.device, d.percent) for d in devices], [("keyboard", 66), ("mouse", 66)]
        )

    def test_swap_never_inherits_charge(self):
        s = DeviceState()
        s.accept(Observation("keyboard", "ok", 42, identity="one"))
        s.accept(Observation("keyboard", "timeout", identity="two"))
        self.assertIsNone(s.percent)

    def test_font_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / "settings.json"
            for face in TRAY_FONTS:
                Preferences(file).set("tray_font", face)
                self.assertEqual(Preferences(file).data["tray_font"], face)
            with self.assertRaises(ValueError):
                Preferences(file).set("tray_font", "unknown")
