"""Synthetic HID reports only. No physical devices required."""

from functools import reduce
from operator import xor
from unittest import TestCase
from unittest.mock import Mock, patch

from orbit import atk
from orbit.hid_battery import read_battery
from orbit.providers import preferred, probe_physical, standard_level
from orbit.state import Observation


def device(name, usage=2, vendor=0xABCD, product=1, page=1):
    return dict(path=b"fixture", product_string=name, bus_type=1, usage=usage,
                vendor_id=vendor, product_id=product, usage_page=page)


class StandardBatteryTests(TestCase):
    def test_sizes_scaling_and_usage(self):
        for descriptor, reply, expected in (
            ("05 06 85 01 09 20 15 00 25 64 75 07 95 01 b1 02", "01 3d", 61),
            ("05 06 09 20 15 00 26 e8 03 75 10 95 01 b1 02", "00 ee 02", 75),
            ("05 85 09 64 15 00 25 64 75 08 95 01 b1 02", "32", 50),
            ("05 85 09 66 15 00 25 64 75 08 95 01 b1 02", "32", None),
            ("05 85 09 64 15 00 25 64 75 08 95 01 b1 02", "ff", None),
        ):
            with self.subTest(descriptor=descriptor):
                h = Mock()
                h.get_report_descriptor.return_value = bytes.fromhex(descriptor)
                h.get_feature_report.return_value = bytes.fromhex(reply)
                self.assertEqual(read_battery(h)[0], expected)
                h.read.assert_not_called()
                h.send_feature_report.assert_not_called()

    def test_constant_padding_allowed_but_mixed_input_skipped(self):
        for flag, expected in (("03", 63), ("02", None)):
            h = Mock()
            h.get_report_descriptor.return_value = bytes.fromhex(
                "05 06 15 00 25 64 75 01 95 01 81 " + flag + " 09 20 75 07 81 02"
            )
            h.get_input_report.return_value = b"\0\x7e"
            self.assertEqual(read_battery(h)[0], expected)
            if expected is None:
                h.get_input_report.assert_not_called()
            h.read.assert_not_called()

    def test_conflicting_interfaces(self):
        item = device("Keyboard", 6, page=0x85)
        with patch("hid.device") as create:
            h = create.return_value
            h.get_report_descriptor.return_value = bytes.fromhex("05 85 09 64 25 64 75 08 95 01 b1 02")
            h.get_feature_report.side_effect = [b"\0\x2a", b"\0\x30", b"\0\x30", b"\0\x30"]
            entries = [item, dict(item, path=b"second")]
            self.assertEqual(standard_level(entries), (None, ""))
            self.assertEqual(standard_level(entries), (48, "HID Relative State of Charge"))

    def test_identifiable_wireless_devices_without_vendor_protocols(self):
        with patch("hid.device") as create:
            h = create.return_value
            h.get_report_descriptor.return_value = b""
            for name, usage in (("Dell Wireless Keyboard", 6), ("HyperX Wireless Mouse", 2),
                                ("Corsair K70 Wireless", 6), ("SteelSeries Aerox 3 Wireless Mouse", 2)):
                info = {"levels": [True, 101], "names": ["USB Receiver"]}
                reading, = probe_physical(("test", [device(name, usage)], info))
                self.assertEqual((reading.model, reading.percent), (name, None))
            for name in ("2.4G Dongle", "Wireless Receiver", "Wireless Mouse", "Wireless Headset"):
                self.assertEqual(probe_physical(("test", [device(name)], {})), [])
            h.send_feature_report.assert_not_called()
            h.write.assert_not_called()

    def test_model_and_transport_matching(self):
        rx = Observation("mouse", "ok", 61, model="G502 LIGHTSPEED", connection="receiver")
        for model, expected in (("G502 Wired Mouse", "wired"), ("G503 Wired Mouse", "receiver")):
            cable = Observation("mouse", "unsupported", model=model, connection="wired")
            self.assertEqual(preferred([rx, cable])[0].connection, expected)


class PerformanceTests(TestCase):
    def test_matching_product_and_sensor_required(self):
        for vid, pid, identity, dpi in (
            (0x3554, 0xF58A, (2, 7), 1600), (0x3554, 0xF58C, (2, 28), 1600),
            (0x373B, 0x101A, (2, 38), 1600), (0x373B, 0x1273, (2, 126), 320),
            (0x3554, 0xF58C, (2, 7), None), (0x373B, 0xF58C, (2, 28), None),
        ):
            e = device("Mouse", 2, vid, pid, 0xFF02)
            with patch.object(atk, "_read_setting") as query:
                query.side_effect = [bytes(identity), bytes.fromhex("01 54 04 51 02 53"),
                                     bytes.fromhex("1f 1f 00 17")]
                result = atk.read_performance(Mock(), e, False)
                self.assertEqual(result.get("dpi"), dpi)
                if dpi is None:
                    self.assertLessEqual(query.call_count, 1)

    def simulate_razer(self, pid, levels=(), corrupt=False):
        h = Mock()
        h.get_report_descriptor.return_value = bytes.fromhex("75 08 95 5a b1 02")
        self.requests = []

        def reply(report, length):
            q = bytearray(h.send_feature_report.call_args.args[0][1:])
            self.assertEqual((report, length, len(q)), (0, 91, 90))
            self.assertEqual(reduce(xor, q[2:89]), 0)
            command = tuple(q[6:8])
            self.requests.append(command)
            q[0] = 2
            payload = {(0, 0xC0): "00 02", (0, 0x85): "01", (4, 0x85): "00 06 40 03 20",
                       (7, 0x80): "00 99"}[command]
            data = bytes.fromhex(payload)
            q[8:8 + len(data)] = data
            q[88] = reduce(xor, q[2:88]) ^ int(corrupt)
            return b"\0" + q

        h.get_feature_report.side_effect = reply
        entry = device("Razer", 1, 0x1532, pid, 0xFF00)
        with patch("hid.device", return_value=h), patch("orbit.protocols.time.sleep"):
            return probe_physical(("test", [entry], {"levels": levels}))

    def test_razer_mouse_rate_modes(self):
        for pid, transport, hz in ((0x00C1, "receiver", 4000), (0x00C0, "wired", 1000)):
            m, = self.simulate_razer(pid)
            self.assertEqual((m.percent, m.dpi, m.dpi_y, m.polling_hz, m.connection),
                             (60, 1600, 800, hz, transport))

    def test_razer_keyboard_has_no_mouse_queries(self):
        k, = self.simulate_razer(0x026B)
        self.assertEqual((k.connection, k.percent, k.polling_hz), ("wired", None, 4000))
        self.assertEqual(self.requests, [(0, 0xC0)])

    def test_razer_supplements_windows_without_overwriting_zero(self):
        for corrupt in (True, False):
            m, = self.simulate_razer(0x00C1, [0], corrupt)
            self.assertEqual((m.percent, m.detail, m.polling_hz), (0, "Windows", None if corrupt else 4000))
            self.assertNotIn((7, 0x80), self.requests)

    def test_unknown_pid_no_vendor_requests(self):
        self.assertEqual(self.simulate_razer(0xFFFF), [])
        self.assertFalse(self.requests)
