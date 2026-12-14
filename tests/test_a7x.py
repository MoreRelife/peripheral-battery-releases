"""A7X Ultra composite device simulation. No live HID access."""

import unittest
from contextlib import nullcontext
from dataclasses import replace
from unittest.mock import Mock, call, patch

from orbit.profiles import profiles
from orbit.protocols import a7x_settings, mchose_a7x
from orbit.providers import connection_type, scan_devices
from orbit.state import MAX_STALE_SECONDS, DeviceState, Observation


NAME = "MCHOSE A7X Ultra"
QUERY = b"\x12\xf9" + b"\xff" * 63
SHORT_GET = b"\x11\xf9" + b"\xff" * 19
CONFIG_GET = b"\x12\x98" + b"\xff" * 63
DESC = bytes.fromhex("85 11 75 08 95 14 b1 02 85 12 75 08 95 40 b1 02")


def entry(page=0xFF01, usage=1, iface=2, node="control", suffix=""):
    return dict(vendor_id=0x3837, product_id=0x1009, product_string=NAME, bus_type=1,
                interface_number=iface, usage_page=page, usage=usage,
                path=("\\\\?\\hid#a7x#" + node + "#{hid}" + suffix).encode())


def response(level, report=0x12):
    data = bytearray(65 if report == 0x12 else 21)
    data[0] = report
    data[1:6] = bytes.fromhex("f9 c8 c7 ee bf")
    data[11] = level ^ 255
    return bytes(data)


def config(link=0x22, count=4, x=1850, y=1850, slot=2, split=True):
    payload = bytearray(63)
    payload[1:4] = bytes([0x11, link, 2])  # cable and receiver settings deliberately differ
    payload[16] = count
    payload[50] = 128 if split else 0
    for i, value in enumerate((400, 800, 1850, 3200, 6400, 42000)):
        payload[4 + 2*i:6 + 2*i] = (x if i == slot else value).to_bytes(2, "little")
        payload[51 + 2*i:53 + 2*i] = (y if i == slot else value).to_bytes(2, "little")
    return b"\x12\x98" + bytes(b ^ 255 for b in payload)


class A7XTests(unittest.TestCase):
    def setUp(self):
        self.handle = Mock()
        self.handle.get_report_descriptor.return_value = DESC
        self.handle.send_feature_report.side_effect = len
        self.handle.get_feature_report.return_value = response(90)
        self.enterContext(patch("orbit.protocols.time.sleep"))

    def test_only_verified_vendor_interface(self):
        self.assertEqual(list(profiles(entry())), [("mouse", NAME, "mchose_a7x", ())])
        for change in (
            {"product_string": "MCHOSE Keyboard"}, {"vendor_id": 1}, {"product_id": 0x1008},
            {"usage_page": 0xFF0B, "usage": 0x104}, {"interface_number": 1},
            {"usage": 2}, {"bus_type": 2},
        ):
            with self.subTest(change=change):
                self.assertEqual(list(profiles(dict(entry(), **change))), [])

    def test_windows_shortcut_collection_does_not_become_a_keyboard(self):
        rows = [entry(), entry(1, 2, 0, "pointer"), entry(1, 6, 1, "keys", "\\KBD"),
                entry(0xFF0B, 0x104, 2, "other"), entry(12, 1, 1, "media")]
        index = {"HID\\A7X\\" + key: "unit" for key in ("CONTROL", "POINTER", "KEYS", "OTHER", "MEDIA")}
        info = {"unit": {"kinds": {"keyboard", "mouse"}}}
        self.handle.get_feature_report.side_effect = [response(90), config(), config()]
        with patch("orbit.providers.opened", side_effect=lambda e: nullcontext(self.handle)):
            mouse, keyboard = scan_devices(rows, (index, info))
        self.assertEqual((mouse.model, mouse.status, mouse.percent), (NAME, "ok", 90))
        self.assertEqual(mouse.connection, "receiver")
        state = DeviceState()
        state.accept(mouse)
        self.assertEqual(state.transport_tag, "2.4G")
        self.assertIn("2.4G 无线接收器", state.tooltip())
        self.assertNotIn("USB", state.tooltip())
        self.assertEqual(keyboard.status, "absent")
        self.assertEqual((mouse.dpi, mouse.dpi_y, mouse.polling_hz, mouse.polling_source),
                         (1850, 1850, 1000, "device"))
        self.assertEqual(self.handle.send_feature_report.call_args_list,
                         [call(QUERY), call(CONFIG_GET), call(CONFIG_GET)])
        self.assertEqual(self.handle.get_feature_report.call_args_list, [call(0x12, 65)] * 3)

    def test_receiver_requires_the_a7x_identity_and_respects_other_transports(self):
        pointer = entry(1, 2, 0, "pointer")
        self.assertEqual(connection_type([pointer], "mouse", None), "receiver")
        for other in (dict(pointer, product_id=0x4011), dict(pointer, product_id=0x100A),
                      dict(pointer, vendor_id=0x1111), dict(pointer, product_string="Other mouse")):
            self.assertEqual(connection_type([other], "mouse", None), "usb")
        self.assertEqual(connection_type([pointer], "mouse", ("mouse", NAME)), "wired")
        self.assertEqual(connection_type([dict(pointer, bus_type=2)], "mouse", None), "")

    def test_receiver_stays_wireless_during_sleep(self):
        self.handle.get_feature_report.return_value = QUERY
        with patch("orbit.providers.opened", return_value=nullcontext(self.handle)):
            mouse, _ = scan_devices([entry()])
        self.assertEqual((mouse.status, mouse.connection), ("timeout", "receiver"))
        state = DeviceState()
        state.accept(mouse)
        self.assertEqual(state.transport_tag, "2.4G")
        self.assertIn("2.4G 无线接收器", state.tooltip())

    def test_refresh_takes_current_receiver_slot_and_rate(self):
        for index, hz in enumerate((125, 500, 1000, 2000, 4000, 8000)):
            frame = config((index << 4) | index, count=6, slot=index, x=600+index*50, y=1200)
            self.handle.get_feature_report.return_value = frame
            self.assertEqual(a7x_settings(self.handle), dict(
                dpi=600+index*50, dpi_y=1200, polling_hz=hz, polling_source="device"))
        self.handle.get_feature_report.return_value = config(y=0, split=False)
        self.assertEqual(a7x_settings(self.handle)["dpi_y"], 1850)

    def test_profile_change_must_settle_and_echo_cannot_be_parsed(self):
        new = config(link=0x52, x=3200, y=3200)
        self.handle.get_feature_report.side_effect = [config(), new, new]
        self.assertEqual(a7x_settings(self.handle)["dpi"], 3200)
        self.handle.get_feature_report.side_effect = [config(), new, config(), new]
        self.assertEqual(a7x_settings(self.handle), {})
        self.handle.get_feature_report.side_effect = None
        for bad in (CONFIG_GET, response(56), config()[:-1], config(count=0), config(0x26),
                    config(0x63), config(x=0), config(x=42001), config(y=65535)):
            self.handle.get_feature_report.return_value = bad
            self.assertEqual(a7x_settings(self.handle), {})

    def test_noise_between_good_samples_is_not_a_profile_change(self):
        for interference in (response(90), CONFIG_GET, b"", OSError("busy")):
            self.handle.get_feature_report.side_effect = [config(), interference, config()]
            self.assertEqual(a7x_settings(self.handle)["dpi"], 1850)

    def test_two_invalid_reads_then_confirmed_new_profile(self):
        new = config(link=0x52, x=3200, y=3200)
        self.handle.get_feature_report.side_effect = [response(90), CONFIG_GET, new, new]
        settings = a7x_settings(self.handle)
        self.assertEqual((settings["dpi"], settings["polling_hz"]), (3200, 8000))
        self.assertEqual(self.handle.send_feature_report.call_count, 4)

    def test_retry_budget_and_no_unconfirmed_single_sample(self):
        with patch("orbit.protocols.time.monotonic", side_effect=[20, 20, 22.25]):
            self.handle.get_feature_report.return_value = config()
            self.assertEqual(a7x_settings(self.handle), {})
        self.handle.send_feature_report.assert_called_once_with(CONFIG_GET)

    def test_charge_timeout_or_error_does_not_skip_profile(self):
        for missed in ([QUERY, SHORT_GET], [OSError("busy"), OSError("busy")]):
            self.handle.get_feature_report.side_effect = [*missed, config(), config(), SHORT_GET, QUERY]
            with patch("orbit.providers.opened", return_value=nullcontext(self.handle)):
                mouse, _ = scan_devices([entry()])
            self.assertIn(mouse.status, ("timeout", "error"))
            self.assertIsNone(mouse.percent)
            self.assertEqual((mouse.dpi, mouse.polling_hz), (1850, 1000))

    def test_config_failure_keeps_the_charge(self):
        self.handle.get_feature_report.side_effect = [response(55)] + [OSError("device busy")] * 4
        with patch("orbit.providers.opened", return_value=nullcontext(self.handle)):
            mouse, _ = scan_devices([entry()])
        self.assertEqual((mouse.status, mouse.percent, mouse.dpi, mouse.polling_hz),
                         ("ok", 55, None, None))

    def test_no_query_for_missing_or_wrong_report_size(self):
        for desc in (b"", DESC[:-1], bytes.fromhex("85 11 75 08 95 40 b1 02"),
                     bytes.fromhex("85 12 75 08 95 3f b1 02")):
            self.handle.get_report_descriptor.return_value = desc
            self.assertIsNone(mchose_a7x(self.handle))
            self.assertEqual(a7x_settings(self.handle), {})
        self.handle.send_feature_report.assert_not_called()

    def test_echo_is_not_zero_and_only_one_early_retry_is_allowed(self):
        self.handle.get_feature_report.side_effect = [QUERY, response(0, 0x11), QUERY, SHORT_GET]
        self.assertEqual(mchose_a7x(self.handle), 0)
        self.assertIsNone(mchose_a7x(self.handle))
        self.assertEqual(self.handle.send_feature_report.call_args_list,
                         [call(QUERY), call(SHORT_GET)] * 2)

    def test_foreign_profile_truncation_and_busy_recover_on_short_get(self):
        for missed in (config(), b"", response(95)[:-1], response(101), OSError("read busy")):
            self.handle.get_feature_report.side_effect = [missed, response(88, 0x11)]
            self.assertEqual(mchose_a7x(self.handle), 88)
            self.handle.get_feature_report.assert_called_with(0x11, 21)

    def test_send_failure_also_retries(self):
        self.handle.send_feature_report.side_effect = [OSError("busy"), 21]
        self.handle.get_feature_report.return_value = response(100, 0x11)
        self.assertEqual(mchose_a7x(self.handle), 100)
        self.handle.get_feature_report.assert_called_once_with(0x11, 21)

    def test_no_short_feature_falls_back_to_verified_long_get(self):
        self.handle.get_report_descriptor.return_value = bytes.fromhex("85 12 75 08 95 40 b1 02")
        self.handle.get_feature_report.side_effect = [QUERY, response(86)]
        self.assertEqual(mchose_a7x(self.handle), 86)
        self.assertEqual(self.handle.send_feature_report.call_args_list, [call(QUERY)] * 2)

    def test_awake_profile_stops_on_first_successful_battery_reply(self):
        self.handle.get_feature_report.side_effect = [
            QUERY, SHORT_GET, config(), config(), response(87, 0x11)
        ]
        with patch("orbit.providers.opened", return_value=nullcontext(self.handle)):
            mouse, _ = scan_devices([entry()])
        self.assertEqual((mouse.status, mouse.percent, mouse.dpi, mouse.polling_hz),
                         ("ok", 87, 1850, 1000))
        self.assertEqual(self.handle.send_feature_report.call_args_list,
                         [call(QUERY), call(SHORT_GET), call(CONFIG_GET), call(CONFIG_GET), call(SHORT_GET)])

    def test_repeated_interference_recovers_on_last_long_read(self):
        self.handle.get_feature_report.side_effect = [
            config(), OSError("busy"), config(), config(), config(), response(89)
        ]
        with patch("orbit.providers.opened", return_value=nullcontext(self.handle)):
            mouse, _ = scan_devices([entry()])
        self.assertEqual((mouse.status, mouse.percent, mouse.dpi, mouse.polling_hz),
                         ("ok", 89, 1850, 1000))
        self.assertEqual(self.handle.send_feature_report.call_args_list, [
            call(QUERY), call(SHORT_GET), call(CONFIG_GET), call(CONFIG_GET), call(SHORT_GET), call(QUERY)
        ])

    def test_late_fallback_respects_remaining_budget(self):
        self.handle.get_feature_report.return_value = config()
        with patch("orbit.protocols.time.monotonic", side_effect=[9.5, 9.85]):
            self.assertIsNone(mchose_a7x(self.handle, deadline=10, after_profile=True))
        self.handle.send_feature_report.assert_called_once_with(SHORT_GET)

    def test_four_profile_reads_still_leave_time_for_last_charge(self):
        self.handle.get_feature_report.side_effect = [
            config(), config(), CONFIG_GET, config(), CONFIG_GET, config(), config(), response(90)
        ]
        now = 10.

        def elapsed(delay):
            nonlocal now
            now += delay + 0.020  # allow extra time for each transfer

        with patch("orbit.protocols.time.sleep", side_effect=elapsed), \
                patch("orbit.protocols.time.monotonic", side_effect=lambda: now), \
                patch("orbit.providers.opened", return_value=nullcontext(self.handle)):
            mouse, _ = scan_devices([entry()])
        self.assertEqual((mouse.status, mouse.percent, mouse.dpi), ("ok", 90, 1850))
        self.assertEqual(self.handle.send_feature_report.call_count, 8)
        self.assertLess(now - 10, 3.9)

    def test_charge_requires_the_paired_product_and_expected_report_id(self):
        other = bytearray(response(50))
        other[4:6] = b"\xff\xff"
        self.handle.get_feature_report.side_effect = [other, response(99)]
        self.assertIsNone(mchose_a7x(self.handle))

    def test_deadline_bounds_all_gets_including_after_profile(self):
        with patch("orbit.protocols.time.monotonic", return_value=9.8):
            self.assertIsNone(mchose_a7x(self.handle, deadline=10))
            self.assertIsNone(mchose_a7x(self.handle, deadline=10, after_profile=True))
            self.assertEqual(a7x_settings(self.handle, deadline=10), {})
        self.handle.send_feature_report.assert_not_called()

    def test_invalid_frames_and_short_write_do_not_produce_a_reading(self):
        packet = response(100)
        self.handle.get_feature_report.return_value = packet
        self.assertEqual(mchose_a7x(self.handle), 100)
        for bad in (packet[:-1], b"", packet + b"\0", response(101),
                    b"\x12\x06" + packet[2:], b"\x12\xf9\x00\x00" + packet[4:]):
            self.handle.get_feature_report.return_value = bad
            self.assertIsNone(mchose_a7x(self.handle))
        self.handle.send_feature_report.side_effect = None
        self.handle.send_feature_report.return_value = 0
        self.handle.get_feature_report.reset_mock()
        self.assertIsNone(mchose_a7x(self.handle))
        self.handle.get_feature_report.assert_not_called()


class A7XStateTests(unittest.TestCase):
    def setUp(self):
        self.state = DeviceState()
        self.complete = Observation("mouse", "ok", 90, "17:30:10", model=NAME,
                                    identity="r1", connection="receiver", dpi=1850,
                                    polling_hz=1000, polling_source="device")
        self.partial = replace(self.complete, percent=89, received_at="17:31:10",
                               dpi=None, polling_hz=None, polling_source="")

    def test_charge_only_does_not_discard_or_renew_profile(self):
        s = self.state
        with patch("orbit.state.time.monotonic") as clock:
            clock.return_value = 1
            s.accept(self.complete)
            clock.return_value = 61
            s.accept(self.partial)
            self.assertEqual(s.percent, 89)
            self.assertFalse(s.stale)
            self.assertTrue(s.cached_settings)
            self.assertEqual(s.performance, "1850 DPI  ·  回报率 1K")
            self.assertIn("上次参数", s.tooltip())
            self.assertIn("参数为上次读数", s.panel_status)
            clock.return_value = 1 + MAX_STALE_SECONDS
            s.accept(self.partial)
            self.assertEqual(s.percent, 89)
            self.assertFalse(s.cached_settings)
            self.assertEqual(s.performance, "")
            self.assertNotIn("1850", s.tooltip())

    def test_new_settings_even_if_charge_is_missing(self):
        s = self.state
        s.accept(self.complete)
        s.accept(replace(self.complete, status="timeout", percent=None, dpi=3200, polling_hz=4000))
        self.assertEqual(s.percent, 90)
        self.assertEqual(s.performance, "3200 DPI  ·  回报率 4K")
        self.assertIn("上次电量", s.panel_status)
        s.accept(self.partial)
        self.assertIn("上次参数  3200 DPI", s.tooltip())
        s.accept(self.complete)
        self.assertNotIn("上次", s.tooltip())
        self.assertIn("1850 DPI", s.performance)

    def test_settings_are_not_reused_across_device_transport_or_absence(self):
        for changed in (dict(identity="r2"), dict(connection="wired"),
                        dict(model="Other"), dict(status="absent", percent=None)):
            with self.subTest(changed=changed):
                self.state.accept(self.complete)
                self.state.accept(replace(self.partial, **changed))
                self.assertEqual(self.state.performance, "")
                self.state.accept(self.partial)
                self.assertEqual(self.state.performance, "")
