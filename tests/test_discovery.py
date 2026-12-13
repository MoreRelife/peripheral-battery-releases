import sys
import unittest
from contextlib import nullcontext
from functools import reduce
from operator import xor
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from orbit import protocols
from orbit import providers as pv
from orbit.hid_battery import fields, read_strength
from orbit.windows_devices import categories


def item(v=0x1700, p=1, page=1, usage=6, label="Wireless keyboard", path=b"sample"):
    return {
        "vendor_id": v,
        "product_id": p,
        "usage_page": page,
        "usage": usage,
        "interface_number": 1,
        "product_string": label,
        "path": path,
    }


class DiscoveryTests(unittest.TestCase):
    def test_windows_groups_composite_hids_and_keeps_zero(self):
        data = (
            [item(path=b"k"), item(usage=2, path=b"m")],
            (
                {"K": "physical", "M": "physical"},
                {"physical": {"levels": {0}, "categories": {"keyboard"}}},
            ),
        )
        with patch("orbit.providers.opened") as opened:
            mouse, key = pv.scan_devices(*data)
            self.assertEqual((mouse.status, key.percent, key.detail), ("absent", 0, "Windows"))
            opened.assert_not_called()
        self.assertEqual(categories("Input.Keyboard\0Input.Mouse"), {"mouse", "keyboard"})

    def test_ambiguous_devices_stay_hidden(self):
        self.assertIsNone(pv.role([item(label="Dongle"), item(usage=2, label="Dongle")], {}, set()))
        with patch("orbit.providers.opened") as h:
            readings = pv.scan_devices([item(label="Dongle"), item(usage=2, label="Dongle")])
            self.assertEqual([x.status for x in readings], ["absent", "absent"])
            h.assert_not_called()

    def test_standard_feature_report_without_vendor_match(self):
        h = Mock()
        h.get_report_descriptor.return_value = bytes.fromhex(
            "05 06 85 09 09 20 15 00 25 64 75 08 95 01 b1 02"
        )
        h.get_feature_report.return_value = bytes([9, 49])
        with patch("orbit.providers.opened", return_value=nullcontext(h)):
            mouse, key = pv.scan_devices([item()])
        self.assertEqual((mouse.status, key.percent), ("absent", 49))
        h.write.assert_not_called()
        h.send_feature_report.assert_not_called()
        h.read.assert_not_called()
        h.get_feature_report.return_value = bytes([9, 255])
        self.assertIsNone(read_strength(h))

    def test_standard_strength_explicit_input_and_bad_descriptor(self):
        h = Mock()
        h.get_report_descriptor.return_value = bytes.fromhex(
            "05 06 09 20 15 00 26 ff 00 75 08 95 01 81 02"
        )
        h.get_input_report.return_value = b"\x80"
        self.assertEqual(read_strength(h), 50)
        h.get_report_descriptor.return_value += bytes.fromhex("09 01 81 02")
        self.assertIsNone(read_strength(h))
        self.assertEqual(h.get_input_report.call_count, 1)
        for raw in (b"", b"\xfe", b"\xfe\xff", b"\xb4", b"\x27", b"\x05\x06\x09\x20"):
            self.assertEqual(fields(raw), [])

    def test_unrecognized_brand_never_gets_vendor_frames(self):
        h = Mock()
        h.get_report_descriptor.return_value = b""
        with patch("orbit.providers.opened", return_value=nullcontext(h)):
            m, k = pv.scan_devices([item(label="ATK Z100 Wireless Keyboard")])
        self.assertEqual((m.status, k.status), ("absent", "unsupported"))
        h.write.assert_not_called()
        h.send_feature_report.assert_not_called()

    def test_one_bad_node_does_not_break_another_device(self):
        props = {"B": {"levels": {75}, "kinds": {"keyboard"}, "names": ["My Keys"]}}
        m, k = pv.scan_devices([item(0x373B, 0x11D9, 0xFF02, 2, path=b"X")], ({}, props))
        self.assertEqual(k.percent, 75)
        self.assertIn(m.status, ("error", "timeout"))

    def test_mchose_keyboard_and_mouse(self):
        h = Mock()
        h.get_report_descriptor.return_value = bytes.fromhex("85 4d 75 08 95 3f 91 02")
        h.write.return_value = 64
        reply = bytearray(64)
        reply[:12] = bytes.fromhex("4d 01 01 14 00 09 00 00 37 38 23 20")
        reply[18] = 2
        reply[20] = 39
        reply[28] = reduce(xor, reply[2:28])
        h.read.return_value = reply
        self.assertEqual(protocols.modern(h, True), 39)
        self.assertEqual(protocols.modern(h, False), 39)
        reply[28] ^= 1
        self.assertIsNone(protocols.modern(h, True))
        h.get_report_descriptor.return_value = bytes.fromhex("85 13 75 08 95 13 91 02")
        h.write.return_value = 20
        reply = bytearray.fromhex("13 4a 01 00 02 2f 01") + bytearray(13)
        reply[19] = sum(reply[:-1]) & 255
        h.read.return_value = reply
        self.assertEqual(protocols.mckey(h), 47)

    def test_rog_omni_only_paired_channels(self):
        es = [item(0xB05, 0x1ACE, 0xFF00, i, path=f"&col0{i}#id".encode()) for i in range(1, 4)]
        for e in es:
            e["interface_number"] = 2
        h = Mock()
        h.get_report_descriptor.return_value = bytes.fromhex("85 01 75 08 95 3f 91 02")
        h.write.return_value = 64
        h.read.return_value = bytes.fromhex("01 a0 00 00 00 85 1a 00 00 94 1a 00 00 00 00")
        with (
            patch("orbit.protocols.opened", return_value=nullcontext(h)),
            patch("orbit.protocols.rog", side_effect=[54, 70]),
        ):
            m, k = pv.scan_devices(es)
            self.assertEqual((m.percent, k.percent), (70, 54))
            h.read.return_value = bytes.fromhex("01 a0 00 00 00 00 00")
            self.assertEqual([v.status for v in pv.scan_devices(es)], ["absent", "absent"])

    def test_new_brands_profiles(self):
        for e, protocol in (
            (item(0x373B, 0x101A, 0xFF02, 2), "atk"),
            (item(0x373B, 0x1178, 0xFF10, 1), "nano"),
            (item(0x373B, 0x1012, 0xFF1C, 0x92, "ATK Z87 Dongle"), "evision"),
            (item(0x3837, 0x1015, 0xFF80, 1), "modern"),
            (item(0x3837, 0x4245, 0xFF01, 16), "g3"),
            (item(0x1532, 0x00E6, 0xFF01, 1), "razer"),
            (item(0x0B05, 0x1C25, 0xFF01, 1), "rog"),
        ):
            self.assertEqual(next(pv.profiles(e))[2], protocol)
            e["usage_page"] = 1
            e["usage"] = 6
            self.assertEqual(list(pv.profiles(e)), [])

    def test_atk_nano_and_g3_sanity(self):
        h = Mock()
        h.get_report_descriptor.return_value = bytes.fromhex("75 08 95 08 b1 02")
        r = bytearray(12)
        r[0] = 0x82
        r[8] = 0x80 + 69
        r[9] = 1
        h.read.return_value = r
        self.assertEqual(protocols.nano(h), 69)
        r[9] = 0
        self.assertIsNone(protocols.nano(h))
        h.get_report_descriptor.return_value = bytes.fromhex("75 08 95 40 91 02")
        h.write.return_value = 65
        r[:2] = b"\xaa\x30"
        r[8] = 21
        self.assertEqual(protocols.g3(h), 21)

    def test_truncated_vendor_descriptor_never_selects_a_report(self):
        from orbit.hid_battery import report_lengths

        raw = bytes.fromhex("85 08 75 08 95 10 91 02")
        self.assertEqual(report_lengths(raw, 0x90), {8: 17})
        for tail in (b"\xfe", b"\x27", b"\xb4", b"\xa4", b"\xfe\x10\x00"):
            self.assertEqual(report_lengths(raw + tail, 0x90), {})

    def test_windows_zero_takes_precedence_even_for_evo80(self):
        entry = item(0x36B0, 0x3002, 0xFF60, 0x61, "EVO80 2.4G", b"key")
        with patch("orbit.providers.opened") as opened:
            _, key = pv.scan_devices([entry], ({"KEY": "unit"}, {"unit": {"levels": {0}}}))
            self.assertEqual((key.status, key.percent, key.detail), ("ok", 0, "Windows"))
            opened.assert_not_called()

    def test_hidpp_respects_shared_deadline(self):
        h = Mock()
        self.assertEqual(list(protocols.hidpp(h, range(1, 7), "demo", deadline=0)), [])
        h.write.assert_not_called()
