import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from orbit.atk import InvalidReply, atk_decode, atk_request
from orbit.settings import Preferences
from orbit.state import DeviceState, Observation


class CoreTests(unittest.TestCase):
    def test_atk_command(self):
        self.assertEqual(sum(atk_request()) & 255, 0x55)
        reply = bytearray(17)
        reply[:2] = b"\x08\x04"
        reply[6] = 55
        self.assertEqual(atk_decode(bytes(reply)), 55)
        reply[1] = 7
        with self.assertRaises(InvalidReply):
            atk_decode(bytes(reply))
        with self.assertRaises(InvalidReply):
            atk_decode(atk_request())

    def test_mouse_is_only_receiver_queried(self):
        from unittest.mock import patch

        from orbit.atk import poll_mouse

        with patch("hid.enumerate", return_value=[]) as enumerate_devices:
            self.assertEqual(poll_mouse().status, "absent")
            enumerate_devices.assert_called_once_with(0x373B, 0x11D9)

    def test_sleep_retains_disconnect_clears(self):
        state = DeviceState()
        state.accept(Observation("mouse", "ok", percent=0))
        state.accept(Observation("mouse", "timeout"))
        self.assertEqual(state.data.percent, 0)
        self.assertTrue(state.stale)
        state.accept(Observation("mouse", "absent"))
        self.assertIsNone(state.data)

    def test_device_kinds(self):
        self.assertEqual(Observation("keyboard", "ok", 50).percent, 50)
        with self.assertRaises(ValueError):
            Observation("speaker", "ok", 50)

    def test_preferences(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            prefs = Preferences(path)
            prefs.set("theme", "dark")
            self.assertEqual(Preferences(path).data["theme"], "dark")
            with self.assertRaises(ValueError):
                prefs.set("interval", True)
            path.write_text("null")
            self.assertEqual(Preferences(path).data["theme"], "system")
            self.assertEqual(Preferences(path).data["interval"], 60)
            self.assertFalse(Preferences(path).data["startup"])
            self.assertEqual(len(list(Path(directory).glob("*.tmp"))), 0)


if __name__ == "__main__":
    unittest.main()
