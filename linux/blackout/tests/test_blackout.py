import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import blackout  # noqa: E402


class FakeDpms:
    def __init__(self, outputs, unsupported=()):
        self.outputs = {c: object() for c in outputs}
        self.unsupported = set(unsupported)
        self.calls = []

    def set(self, connectors, on):
        self.calls.append((list(connectors), on))
        return {c: ("this monitor can't be put to sleep" if c in self.unsupported else True) for c in connectors}


class SleepAllTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.environ.get("XDG_STATE_HOME")
        os.environ["XDG_STATE_HOME"] = self.tmp.name

    def tearDown(self):
        if self.old is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = self.old
        self.tmp.cleanup()

    def log(self):
        p = Path(self.tmp.name) / "alttabsucks" / "blackout.log"
        return p.read_text() if p.exists() else ""

    def test_every_monitor_off(self):
        d = FakeDpms(["HDMI-A-1", "DP-2", "DP-1"])
        self.assertEqual(blackout.sleep_all(d), {"DP-1": True, "DP-2": True, "HDMI-A-1": True})
        self.assertEqual(d.calls, [(["DP-1", "DP-2", "HDMI-A-1"], False)], "one call, all of them, off")
        self.assertEqual(self.log(), "")

    def test_a_monitor_that_cant_sleep_is_logged(self):
        d = FakeDpms(["DP-1", "DP-2"], unsupported={"DP-2"})
        result = blackout.sleep_all(d)
        self.assertIs(result["DP-1"], True, "the others still go off")
        self.assertIn("DP-2: this monitor can't be put to sleep", self.log())


if __name__ == "__main__":
    unittest.main()
