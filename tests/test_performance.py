"""Read-only transport fixtures and performance display checks."""

from unittest import TestCase
from unittest.mock import Mock, patch

from orbit import atk
from orbit.protocols import hidpp_settings
from orbit.providers import scan_devices, with_connection
from orbit.state import DeviceState, Observation


def report(request, payload):
    body = request[:5] + bytes([len(payload)]) + payload.ljust(10, b"\0")
    return body + bytes([(0x55 - sum(body)) % 256])


def pair(value):
    return bytes((value, (0x55 - value) % 256))


class MouseProfileTests(TestCase):
    def setUp(self):
        self.receiver = dict(
            vendor_id=0x373B, product_id=0x11D9, path=b"rx", bus_type=1,
            usage_page=0xFF02, usage=2, interface_number=1, product_string="8K dongle",
        )
        self.h = Mock()
        self.h.get_report_descriptor.return_value = bytes.fromhex("85 08 75 08 95 10 81 02 91 02")
        self.h.write.return_value = 17
        self.identity = report(atk.IDENTITY, bytes([1, 21, 63]))
        self.row = report(atk.SETTINGS, pair(1) + pair(4) + pair(2))
        self.stage = report(atk.STAGES[2], bytes.fromhex("bd bd 00 db"))

    def scan(self, *replies, wired=False):
        device = self.receiver
        if wired:
            device = dict(device, product_id=0x120A, product_string="ATK A9 Air")
        self.h.read.side_effect = [b"", report(atk.BATTERY, bytes((60, 1))), *replies]
        with (
            patch("hid.device", return_value=self.h),
            patch.object(atk, "send_atk_query", return_value=17) as send,
        ):
            mouse, _ = scan_devices([device])
        self.sent = [item.args[-1] for item in (self.h.write if wired else send).call_args_list]
        self.assertEqual(mouse.percent, 60)
        return mouse

    def test_receiver_reports_active_dpi_and_rate_instead_of_receiver_maximum(self):
        m = self.scan(self.identity, self.row, self.stage)
        self.assertEqual((m.dpi, m.dpi_y, m.polling_hz, m.polling_source), (1900, 1900, 1000, "device"))
        self.assertEqual(self.sent, [atk.BATTERY, atk.IDENTITY, atk.SETTINGS, atk.STAGES[2]])
        self.h.write.assert_not_called()
        self.assertIsNone(m.charging)

    def test_wired_distinct_axes_and_charging(self):
        row = report(atk.SETTINGS, pair(64) + pair(2) + pair(0))
        stage = report(atk.STAGES[0], bytes.fromhex("4f 9f 00 67"))
        m = self.scan(self.identity, row, stage, wired=True)
        self.assertEqual((m.dpi, m.dpi_y, m.polling_hz, m.charging), (800, 1600, 8000, True))
        self.assertEqual(self.sent[-1], atk.STAGES[0])

    def test_only_fixed_gets_are_permitted(self):
        self.assertEqual(len(atk.ALLOWED_GETS), 11)
        for request in atk.ALLOWED_GETS:
            self.assertIn(request[1], (4, 8, 16))
            self.assertEqual(sum(request) % 256, 0x55)
        for frame in (atk._get_frame(7), atk._get_frame(8, 96, 4)):
            with self.assertRaises(ValueError):
                atk.send_atk_query(b"unused", frame)

    def test_unknown_mouse_or_timeout_preserves_battery(self):
        for reply in (report(atk.IDENTITY, b"\x01\x03"), b"", OSError("sleep")):
            m = self.scan(reply)
            self.assertIsNone(m.dpi)
            self.assertIsNone(m.polling_hz)
            self.assertEqual(self.sent, [atk.BATTERY, atk.IDENTITY])

    def test_reject_echo_bad_checksum_wrong_stage_and_invalid_inner_record(self):
        for bad in (
            atk.STAGES[2], self.stage[:-1] + b"\0", report(atk.STAGES[1], self.stage[6:10]),
            report(atk.STAGES[2], bytes(4)), self.stage[:7],
        ):
            m = self.scan(self.identity, self.row, bad, b"")
            self.assertEqual((m.dpi, m.polling_hz), (None, 1000))

    def test_stage_out_of_bounds_or_unknown_rate(self):
        row = report(atk.SETTINGS, pair(3) + pair(4) + pair(4))
        m = self.scan(self.identity, row)
        self.assertEqual((m.dpi, m.polling_hz), (None, None))
        self.assertEqual(self.sent[-1], atk.SETTINGS)

    def test_settings_change_between_refreshes(self):
        for code, hz in ((8, 125), (4, 250), (2, 500), (1, 1000), (16, 2000), (32, 4000), (64, 8000)):
            row = report(atk.SETTINGS, pair(code) + pair(4) + pair(2))
            self.assertEqual(self.scan(self.identity, row, self.stage).polling_hz, hz)
        self.assertEqual(atk._axis_dpi(63, 4, "ultra"), 3200)
        self.assertEqual(atk._axis_dpi(0, 2, "ultra"), 10050)


class DisplayTests(TestCase):
    def test_nominal_rate_is_transport_and_model_specific(self):
        evo = Observation("keyboard", "unsupported", model="EVO80 BT2")
        state = DeviceState()
        for link, hz, label in (("bluetooth", 125, "125 Hz"), ("wired", 1000, "1K"),
                                ("receiver", 1000, "1K")):
            state.accept(with_connection(evo, link))
            self.assertEqual(state.current.polling_hz, hz)
            self.assertIn("标称回报率 " + label, state.tooltip())
            self.assertEqual(state.value, "—")
        self.assertIsNone(with_connection(evo, "usb").polling_hz)
        other = Observation("keyboard", "unsupported", model="URX Core75")
        self.assertIsNone(with_connection(other, "receiver").polling_hz)

    def test_cache_does_not_cross_connection_or_identity(self):
        state = DeviceState()
        state.accept(Observation("mouse", "ok", 61, "12:00:00", connection="receiver",
                                 dpi=1600, dpi_y=800, polling_hz=2000, polling_source="device"))
        state.accept(Observation("mouse", "timeout", connection="receiver"))
        self.assertIn("1600×800 DPI  ·  回报率 2K", state.tooltip())
        self.assertIn("上次读数", state.caption)
        state.accept(Observation("mouse", "timeout", connection="wired"))
        self.assertEqual(state.performance, "")

    def test_invalid_parameters_are_not_displayed(self):
        for fields in (dict(dpi=True), dict(dpi=-1), dict(dpi_y=400),
                       dict(polling_hz=2000), dict(polling_hz=0, polling_source="device")):
            with self.assertRaises(ValueError):
                Observation("mouse", "ok", 50, **fields)
        with self.assertRaises(ValueError):
            Observation("keyboard", "ok", 50, dpi=800)

    def test_hidpp_optional_features(self):
        ids = {0x8061: 3, 0x2202: 5}
        reply = {(3, 2): bytes([6]), (5, 5): bytes.fromhex("00 06 40 00 00 03 20 00 00")}
        fields = hidpp_settings("mouse", ids.get, lambda i, fn: reply[i, fn])
        self.assertEqual((fields["dpi"], fields["dpi_y"], fields["polling_hz"]), (1600, 800, 8000))
        self.assertEqual(hidpp_settings("keyboard", ids.get, lambda i, fn: b"\0")["polling_hz"], 125)
        self.assertEqual(hidpp_settings("keyboard", {0x8060: 2}.get, lambda i, fn: b"\x01")["polling_hz"], 1000)
        self.assertEqual(hidpp_settings("mouse", {}.get, None), {})
