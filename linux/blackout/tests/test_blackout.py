import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import blackout_logic as L  # noqa: E402


class ShouldDismissTestCase(unittest.TestCase):
    def test_grace_period(self):
        for kind in ("key", "button", "scroll"):
            self.assertFalse(L.should_dismiss(kind, 100.0, 100.0 + L.GRACE_SECONDS / 2), kind)
            self.assertTrue(L.should_dismiss(kind, 100.0, 100.0 + L.GRACE_SECONDS + 0.01), kind)

    def test_motion_needs_a_real_move(self):
        later = 100.0 + L.GRACE_SECONDS + 1
        self.assertFalse(L.should_dismiss("motion", 100.0, later, (500, 500), (510, 505)), "a nudge")
        self.assertTrue(L.should_dismiss("motion", 100.0, later, (500, 500), (500 + L.DISMISS_DISTANCE + 1, 500)))
        self.assertTrue(L.should_dismiss("motion", 100.0, later, (500, 500), (470, 470)), "diagonal, 42 px")
        self.assertFalse(L.should_dismiss("motion", 100.0, later, None, (900, 900)), "no starting point yet")
        self.assertFalse(L.should_dismiss("motion", 100.0, 100.1, (0, 0), (900, 900)), "in the grace period")

    def test_unknown_events(self):
        self.assertFalse(L.should_dismiss("focus", 100.0, 200.0))


class ChoicesTestCase(unittest.TestCase):
    def test_initial(self):
        self.assertEqual(L.initial_choices(["DP-5", "DP-4"], {}, {}), {"DP-5": "black", "DP-4": "black"}, "first time: all black")
        saved = {"DP-5": "black", "DP-4": "sleep", "HDMI-A-2": "on", "DP-9": "sleep"}
        self.assertEqual(L.initial_choices(["DP-5", "DP-4", "HDMI-A-2"], saved, {}),
                         {"DP-5": "black", "DP-4": "sleep", "HDMI-A-2": "on"}, "sticky, unplugged ones dropped")
        self.assertEqual(L.initial_choices(["DP-5", "DP-4"], {"DP-5": "sleep"}, {"DP-5": "Star Citizen"}),
                         {"DP-5": "black", "DP-4": "black"}, "a fullscreen game's monitor doesn't sleep")

    def test_keyboard(self):
        self.assertTrue(L.grabs_keyboard({"a": "black", "b": "sleep"}))
        self.assertFalse(L.grabs_keyboard({"a": "black", "b": "on"}), "you may be typing on b")
        self.assertFalse(L.grabs_keyboard({"a": "sleep"}), "nothing black to hold the keyboard")
        self.assertTrue(L.nothing_to_do({"a": "on", "b": "on"}))
        self.assertFalse(L.nothing_to_do({"a": "on", "b": "sleep"}))

    def test_config_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sub" / "blackout.json"
            self.assertEqual(L.load_choices(p), {}, "none yet")
            L.save_choices({"DP-5": "black", "DP-4": "sleep"}, p)
            self.assertEqual(L.load_choices(p), {"DP-5": "black", "DP-4": "sleep"})
            p.write_text('{"monitors": {"DP-5": "bogus", "DP-4": "on"}}')
            self.assertEqual(L.load_choices(p), {"DP-4": "on"}, "unknown choices dropped")
            p.write_text("not json")
            self.assertEqual(L.load_choices(p), {})

    def test_game_outputs(self):
        desktop = {"fullscreen": [{"output": "DP-5", "caption": "Star Citizen", "resourceClass": "starcitizen.exe"},
                                  {"output": "DP-5", "caption": "other"}, {"output": "", "caption": "x"}]}
        self.assertEqual(L.game_outputs(desktop), {"DP-5": "Star Citizen"})
        self.assertEqual(L.game_outputs(None), {})


if __name__ == "__main__":
    unittest.main()
