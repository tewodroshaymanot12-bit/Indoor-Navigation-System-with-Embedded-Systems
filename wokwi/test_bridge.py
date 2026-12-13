"""Unit tests for wokwi/bridge.py (no serial port, network or Wokwi needed)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import bridge  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class ParseDistance(unittest.TestCase):
    def test_valid(self):
        for text, cm in [("30", 30), ("80\n", 80), (" 300 \r\n", 300), ("400", 400), ("1", 1)]:
            self.assertEqual(bridge.parse_distance(text), cm)

    def test_ignored(self):
        for text in ["", "ERR", "abc", "12 cm", "-5", "0", "401", "99999", "1.5",
                     "Indoor Nav ESP32", "\x00\x01", "٣٠"]:
            self.assertIsNone(bridge.parse_distance(text), text)


class ForwarderTests(unittest.TestCase):
    def setUp(self):
        self.sent, self.clock = [], Clock()
        self.fwd = bridge.Forwarder(self.sent.append, self.clock, heartbeat_s=2.0)

    def test_forwards_first_and_changed_values(self):
        self.assertTrue(self.fwd.handle("300"))
        self.assertTrue(self.fwd.handle("80"))
        self.assertEqual(self.sent, [300, 80])

    def test_err_and_noise_never_sent(self):
        for line in ["ERR", "boot: rst:0x1", "", "0", "9999"]:
            self.assertFalse(self.fwd.handle(line))
        self.assertEqual(self.sent, [])

    def test_unchanged_value_not_repeated_until_heartbeat(self):
        self.fwd.handle("120")
        self.clock.t += 1.0
        self.assertFalse(self.fwd.handle("120"))
        self.clock.t += 1.0          # 2.0 s since last send -> heartbeat due
        self.assertTrue(self.fwd.handle("120"))
        self.assertEqual(self.sent, [120, 120])

    def test_err_does_not_refresh_heartbeat(self):
        self.fwd.handle("120")
        self.clock.t += 5.0
        self.fwd.handle("ERR")
        self.assertEqual(self.sent, [120])   # nothing fake was sent for ERR

    def test_failed_send_is_not_success_and_is_retried(self):
        calls = []

        def flaky(cm):
            calls.append(cm)
            if len(calls) == 1:
                raise OSError("server down")

        fwd = bridge.Forwarder(flaky, self.clock)
        self.assertFalse(fwd.handle("50"))   # failure reported as not delivered
        self.assertTrue(fwd.handle("50"))    # same value is retried, not skipped
        self.assertEqual(calls, [50, 50])


if __name__ == "__main__":
    unittest.main()
