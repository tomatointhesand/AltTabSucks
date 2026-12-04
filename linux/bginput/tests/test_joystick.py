import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import joystick as J  # noqa: E402


class CountsAsInputTestCase(unittest.TestCase):
    def setUp(self):
        self.thresholds = {0: J.axis_threshold(0, 65535)}  # 655: 1 % of the range
        self.last = {0: 32768}

    def counts(self, ev_type, code, value):
        return J.counts_as_input(ev_type, code, value, self.last, self.thresholds)

    def test_buttons_always_count(self):
        self.assertTrue(self.counts(J.EV_KEY, 288, 1))
        self.assertTrue(self.counts(J.EV_KEY, 288, 0), "letting go is input too")

    def test_axis_jitter_doesnt_count(self):
        self.assertFalse(self.counts(J.EV_ABS, 0, 32768 + 300))
        self.assertFalse(self.counts(J.EV_ABS, 0, 32768 - 300))
        self.assertEqual(self.last[0], 32768, "jitter doesn't move the reference point")

    def test_axis_move_counts_and_moves_the_reference(self):
        self.assertTrue(self.counts(J.EV_ABS, 0, 32768 + 700))
        self.assertEqual(self.last[0], 32768 + 700)
        self.assertFalse(self.counts(J.EV_ABS, 0, 32768 + 1000), "300 more is still jitter from there")
        self.assertTrue(self.counts(J.EV_ABS, 0, 32768 + 1400), "a slow steady move keeps counting")

    def test_axis_not_known_on_opening(self):
        self.assertFalse(self.counts(J.EV_ABS, 5, 100), "first report: just where it rests")
        self.assertTrue(self.counts(J.EV_ABS, 5, 101), "no range known: any change counts")

    def test_hats(self):
        self.assertTrue(self.counts(J.EV_ABS, J.ABS_HAT0X, -1))
        self.assertFalse(self.counts(J.EV_ABS, J.ABS_HAT0X, 0), "the hat springing back")

    def test_other_events(self):
        self.assertFalse(self.counts(0x00, 0, 0), "SYN")
        self.assertFalse(self.counts(0x04, 4, 9), "MSC")

    def test_threshold(self):
        self.assertEqual(J.axis_threshold(0, 50), 1, "never 0")
        self.assertEqual(J.axis_threshold(-32768, 32767), 655)


if __name__ == "__main__":
    unittest.main()
