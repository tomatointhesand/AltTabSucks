import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import wine_target as W  # noqa: E402


class WineTargetTestCase(unittest.TestCase):
    def test_is_wine_exe(self):
        self.assertTrue(W.is_wine_exe("/opt/runner/lib/wine/x86_64-unix/wine64-preloader"))
        self.assertTrue(W.is_wine_exe("/usr/bin/wine"))
        self.assertFalse(W.is_wine_exe("/usr/bin/konsole"))
        self.assertFalse(W.is_wine_exe("/usr/bin/winetricks"))

    def test_find_wine(self):
        with tempfile.TemporaryDirectory() as d:
            runner = Path(d) / "runners" / "lug-wine"
            (runner / "bin").mkdir(parents=True)
            (runner / "bin" / "wine").write_text("")
            exe = runner / "lib" / "wine" / "x86_64-unix" / "wine64-preloader"
            self.assertEqual(W.find_wine(str(exe), {}), str(runner / "bin" / "wine"))
            loader = Path(d) / "loader"
            loader.write_text("")
            self.assertEqual(W.find_wine(str(exe), {"WINELOADER": str(loader)}), str(loader), "WINELOADER wins")

    def test_wine_app_from_proc(self):
        with tempfile.TemporaryDirectory() as d:
            proc = Path(d)
            (proc / "42").mkdir()
            os.symlink("/opt/r/lib/wine/x86_64-unix/wine64-preloader", proc / "42" / "exe")
            (proc / "42" / "environ").write_bytes(b"HOME=/h\0WINEPREFIX=/games/sc\0")
            (proc / "42" / "cmdline").write_bytes(b"Z:\\games\\sc\\Bin64/StarCitizen.exe\0-envtag\0")
            app = W.wine_app(42, proc)
            self.assertEqual((app.prefix, app.exe_name), ("/games/sc", "StarCitizen.exe"))
            (proc / "7").mkdir()
            os.symlink("/usr/bin/konsole", proc / "7" / "exe")
            self.assertIsNone(W.wine_app(7, proc))

    def test_burst_line(self):
        self.assertEqual(W.burst_line([("down", "z"), ("wait", 50), ("move", 3, -4), ("up", "z")]),
                         "burst down z|wait 50|move 3 -4|up z")


if __name__ == "__main__":
    unittest.main()
