"""
End-to-end tests for wine-guard.ahk, run for real: Wine, the portable AutoHotkey, and a stand-in
game, on an Xvfb display of their own and the AutoHotkey test prefix's own wineserver, so nothing
here can reach the desktop or a game you're running.

The stand-in game is a copy of AutoHotkey64.exe named FakeSC.exe running fake-game.ahk: a window
that logs the keys it's sent and whether it was asked to close, which is how Alt+F4 ends a game
under Wine (Wine's DefWindowProc turns a WM_SYSKEYDOWN F4 into SC_CLOSE, as Windows does).

"Stuck" Alt is reproduced the way it happens: Wine sees Alt go down while the game has focus and
never sees it come up (you let go of it in another window). The driver presses it with SendInput,
which feeds Wine's key state the same way the keyboard does.

Skipped when wine, Xvfb or the portable AutoHotkey (~/.local/share/alttabsucks/ahk, downloaded by
background input on first use) are missing. Run:
    python3 -m unittest discover -s linux/wineguard/tests
"""

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
GUARD = HERE.parent / "wine-guard.ahk"
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "alttabsucks"
AHK = DATA / "ahk" / "AutoHotkey64.exe"
PREFIX = Path(os.environ.get("ALTTABSUCKS_AHK_WINEPREFIX") or DATA / "ahk-wine")

FAKE_GAME = r"""
#Requires AutoHotkey v2.0
#NoTrayIcon
logFile := A_Args[1]
g := Gui("+Resize", "FakeSC")
g.OnEvent("Close", (*) => (FileAppend("close`n", logFile), ExitApp(0)))
OnMessage(0x100, (w, *) => FileAppend("keydown " Format("{:#x}", w) "`n", logFile))   ; WM_KEYDOWN
OnMessage(0x104, (w, *) => FileAppend("syskeydown " Format("{:#x}", w) "`n", logFile)) ; WM_SYSKEYDOWN
OnMessage(0x112, (w, *) => FileAppend("syscommand " Format("{:#x}", w & 0xFFF0) "`n", logFile)) ; WM_SYSCOMMAND
g.Show("w300 h200")
FileAppend("ready`n", logFile)
"""

OTHER_WINDOW = r"""
#Requires AutoHotkey v2.0
#NoTrayIcon
Gui(, "Other").Show("w200 h100")
"""

# One action per run: activate TITLE | send KEYS | state (prints which modifiers Wine holds down).
# Tests send with {Blind}, as a keyboard would: a plain Send releases a held Alt first. SendLevel 1:
# AutoHotkey tags what it sends, and other scripts' hotkeys (the guard's) skip tagged keys unless
# they were sent at a higher level - a real keyboard's keys carry no tag.
DRIVER = r"""
#Requires AutoHotkey v2.0
#NoTrayIcon
SendMode("Input")
SendLevel(1)
Down(vk) => (DllCall("GetAsyncKeyState", "int", vk, "short") & 0x8000) ? 1 : 0
out := A_Args[1]
switch A_Args[2] {
    case "activate":
        try WinActivate(A_Args[3])  ; throws while the window isn't there yet
        ok := WinWaitActive(A_Args[3], , 3)
        FileAppend(ok ? "active" : "notactive", out)
    case "send":
        Send(A_Args[3])
    case "exists":  ; from Wine's process list: ProcessExist doesn't find processes under Wine
        n := 0
        for p in ComObjGet("winmgmts:").ExecQuery("Select Name from Win32_Process")
            n += p.Name = A_Args[3]
        FileAppend(n ? "yes" : "no", out)
    case "state":
        FileAppend("LAlt=" Down(0xA4) " RAlt=" Down(0xA5) " LCtrl=" Down(0xA2) " LShift=" Down(0xA0), out)
}
"""

F4 = "0x73"
KEYMENU = "syscommand 0xf100"   # Alt released on its own: the window's menu mode, which eats keys


def _missing():
    for tool in ("wine", "wineserver", "Xvfb"):
        if not shutil.which(tool):
            return f"{tool} not installed"
    if not AHK.is_file():
        return f"no portable AutoHotkey at {AHK}"
    if not (PREFIX / "system.reg").is_file():
        return f"no AutoHotkey test prefix at {PREFIX} (bash dev-scripts/run-ahk-tests.sh makes it)"
    return None


@unittest.skipIf(_missing(), _missing() or "")
class WineGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="wine-guard-test-"))
        r, w = os.pipe()
        cls.xvfb = subprocess.Popen(["Xvfb", "-displayfd", str(w), "-screen", "0", "1280x800x24", "-nolisten", "tcp"],
                                    pass_fds=(w,), stderr=subprocess.DEVNULL)
        os.close(w)
        with os.fdopen(r) as f:
            display = f.readline().strip()
        cls.env = {k: v for k, v in os.environ.items() if k not in ("WAYLAND_DISPLAY", "WINELOADER", "WINESERVER")}
        cls.env.update(DISPLAY=":" + display, WINEPREFIX=str(PREFIX), WINEDEBUG="-all")
        cls.fake_exe = cls.tmp / "FakeSC.exe"
        shutil.copy(AHK, cls.fake_exe)
        for name, text in (("fake-game.ahk", FAKE_GAME), ("other.ahk", OTHER_WINDOW), ("driver.ahk", DRIVER)):
            (cls.tmp / name).write_text(text)
        subprocess.run(["wineserver", "-k"], env=cls.env, stderr=subprocess.DEVNULL)

    @classmethod
    def tearDownClass(cls):
        subprocess.run(["wineserver", "-k"], env=cls.env, stderr=subprocess.DEVNULL)
        cls.xvfb.terminate()
        cls.xvfb.wait(timeout=10)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.procs = []
        subprocess.run(["wineserver", "-p"], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.log = self.tmp / f"{self._testMethodName}.log"
        self.log.write_text("")
        self.game = self.start(self.fake_exe, "fake-game.ahk", self.winpath(self.log))
        self.wait_for(lambda: "ready" in self.log.read_text(), "the fake game to start")
        self.start(AHK, "other.ahk")
        self.wait_for(lambda: self.driver("activate", "Other") == "active", "the other window")

    def tearDown(self):
        for _, p, _ in self.procs:
            if p.poll() is None:
                p.kill()
        subprocess.run(["wineserver", "-k"], env=self.env, stderr=subprocess.DEVNULL)
        failed = any(err for _, err in (self._outcome.result.failures + self._outcome.result.errors)
                     if _.id() == self.id()) if hasattr(self._outcome, "result") else False
        for name, _, out in self.procs:
            out.close()
            text = "\n".join(l for l in Path(out.name).read_text().splitlines()
                             if not any(n in l for n in ("MESA", "pci id", "dri2")))
            if failed and text.strip():
                print(f"\n--- {name} output ---\n{text}")

    # --- helpers ---
    def winpath(self, p):
        return "Z:" + str(p).replace("/", "\\")

    def spawn(self, name, cmd):
        """Starts a Wine program; its output goes to <tmp>/<test>.<name>.out, shown when a test fails."""
        out = open(self.tmp / f"{self._testMethodName}.{name}.out", "w")
        p = subprocess.Popen(cmd, env=self.env, stdout=out, stderr=subprocess.STDOUT)
        self.procs.append((name, p, out))
        return p

    def start(self, exe, script, *args):
        return self.spawn(script, ["wine", str(exe), "/ErrorStdOut", self.winpath(self.tmp / script), *args])

    def start_guard(self, *args):
        p = self.spawn("guard", ["wine", str(AHK), "/ErrorStdOut", self.winpath(GUARD), *(args or ("FakeSC.exe",))])
        time.sleep(2)  # its hook in place
        return p

    def driver(self, *args):
        """Runs one driver action. Its answer comes back through a file, not a pipe: a Wine program
        that starts Wine's background processes passes its pipes on to them, and reading to the
        end of one would then wait for those to exit."""
        out = self.tmp / "driver.out"
        out.unlink(missing_ok=True)
        subprocess.run(["wine", str(AHK), "/ErrorStdOut", self.winpath(self.tmp / "driver.ahk"),
                        self.winpath(out), *args],
                       env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        return out.read_text().strip() if out.exists() else ""

    def wait_for(self, cond, what, timeout=30):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return
            time.sleep(0.3)
        self.fail(f"timed out waiting for {what}")

    def game_log(self):
        time.sleep(1)
        return self.log.read_text().split("\n")

    def stick_alt_in_game(self):
        self.assertEqual(self.driver("activate", "FakeSC"), "active")
        self.driver("send", "{LAlt down}")
        self.assertIn("LAlt=1", self.driver("state"))

    # --- the problem, reproduced without the guard ---
    def test_without_guard_stuck_alt_turns_f4_into_close(self):
        self.stick_alt_in_game()
        self.driver("send", "{Blind}{F4}")
        self.assertIn("close", self.game_log())

    # --- the guard ---
    def test_stuck_alt_f4_reaches_the_game_as_plain_f4(self):
        self.start_guard()
        self.stick_alt_in_game()
        self.driver("send", "{Blind}{F4}")
        log = self.game_log()
        self.assertNotIn("close", log)
        self.assertIn(f"keydown {F4}", log)
        self.assertNotIn(KEYMENU, log)
        self.assertIn("LAlt=0", self.driver("state"))

    def test_modifiers_released_when_the_game_is_active_again(self):
        self.start_guard()
        self.stick_alt_in_game()
        self.driver("send", "{Blind}{LCtrl down}{LShift down}")
        self.assertEqual(self.driver("activate", "Other"), "active")
        self.assertEqual(self.driver("activate", "FakeSC"), "active")
        time.sleep(1)
        self.assertEqual(self.driver("state"), "LAlt=0 RAlt=0 LCtrl=0 LShift=0")
        self.assertNotIn(KEYMENU, self.game_log())

    def test_run_wine_guard_sh_starts_it_in_the_background(self):
        env = dict(self.env, XDG_STATE_HOME=str(self.tmp / "state"))
        r = subprocess.run([str(GUARD.parent / "run-wine-guard.sh"), "wine", "FakeSC.exe"], env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        self.assertEqual(r.returncode, 0)
        time.sleep(3)
        self.stick_alt_in_game()
        self.driver("send", "{Blind}{F4}")
        self.assertNotIn("close", self.game_log())
        self.assertIn("starting for FakeSC.exe", (self.tmp / "state/alttabsucks/wine-guard.log").read_text())

    def test_other_windows_are_left_alone(self):
        self.start_guard()
        self.assertEqual(self.driver("activate", "Other"), "active")
        self.driver("send", "{LAlt down}")
        time.sleep(1)
        self.assertIn("LAlt=1", self.driver("state"))

    def test_exits_once_the_watched_programs_are_gone(self):
        guard = self.start_guard("FakeSC.exe", "FakeSC.exe")
        self.assertEqual(self.driver("exists", "FakeSC.exe"), "yes")
        time.sleep(3)
        self.assertIsNone(guard.poll(), "the guard should keep running while the game does")
        self.game.kill()
        self.wait_for(lambda: self.driver("exists", "FakeSC.exe") == "no", "the fake game to be gone")
        self.wait_for(lambda: guard.poll() is not None, "the guard to exit", timeout=40)


if __name__ == "__main__":
    unittest.main()
