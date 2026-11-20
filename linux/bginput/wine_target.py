"""
Background delivery for Wine/Proton apps: finds the app's prefix and wine from its process, and
runs wine-helper.ahk there (on the app's own wineserver) through a portable AutoHotkey, which sends
each burst with Wine's SendInput. See wine-helper.ahk for why that reaches the app while you're in
another window, and the protocol.

The portable AutoHotkey is downloaded once, on first use, into ~/.local/share/alttabsucks/ahk
(the same zip dev-scripts/run-ahk-tests.sh uses).
"""

import io
import os
import subprocess
import threading
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from bginput_runner import NotNow

HERE = Path(__file__).resolve().parent
HELPER = HERE / "wine-helper.ahk"
AHK_ZIP_URL = "https://www.autohotkey.com/download/ahk-v2.zip"


def data_dir() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "alttabsucks"


@dataclass
class WineApp:
    prefix: str
    wine: str        # the wine launcher of the build the app runs on (it talks to the same wineserver)
    exe_name: str    # the Windows process name, e.g. StarCitizen.exe


def _environ(pid: int, proc: Path) -> dict:
    try:
        raw = (proc / str(pid) / "environ").read_bytes()
    except OSError:
        return {}
    env = {}
    for item in raw.split(b"\0"):
        k, _, v = item.partition(b"=")
        if k:
            env[k.decode(errors="replace")] = v.decode(errors="replace")
    return env


def find_wine(exe_path: str, env: dict) -> str:
    """The wine launcher for a process whose /proc exe is exe_path (wine64-preloader and the like,
    somewhere under the build's directory): its WINELOADER if set, else the nearest bin/wine above
    it, else wine on PATH."""
    loader = env.get("WINELOADER", "")
    if loader and os.path.isfile(loader):
        return loader
    for parent in Path(exe_path).parents:
        for name in ("wine", "wine64"):
            cand = parent / "bin" / name
            if cand.is_file():
                return str(cand)
    return "wine"


def is_wine_exe(exe_path: str) -> bool:
    name = os.path.basename(exe_path)
    return name.startswith("wine") and ("preloader" in name or name in ("wine", "wine64"))


def wine_app(pid: int, proc: Path = Path("/proc")):
    """A WineApp for a Wine/Proton process, or None if pid isn't one."""
    try:
        exe = os.readlink(proc / str(pid) / "exe")
    except OSError:
        return None
    if not is_wine_exe(exe):
        return None
    env = _environ(pid, proc)
    try:
        cmd = (proc / str(pid) / "cmdline").read_bytes().split(b"\0")[0].decode(errors="replace")
    except OSError:
        cmd = ""
    exe_name = cmd.replace("/", "\\").rsplit("\\", 1)[-1]
    prefix = env.get("WINEPREFIX") or str(Path.home() / ".wine")
    return WineApp(prefix, find_wine(exe, env), exe_name)


def to_windows_path(p: Path) -> str:
    return "Z:" + str(p).replace("/", "\\")


def ensure_ahk(log=print) -> Path:
    """The portable AutoHotkey64.exe, downloading it the first time."""
    dest = data_dir() / "ahk" / "AutoHotkey64.exe"
    if dest.is_file():
        return dest
    log("downloading a portable AutoHotkey for Wine apps (once)")
    with urllib.request.urlopen(AHK_ZIP_URL, timeout=60) as r:
        data = r.read()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        member = next(n for n in z.namelist() if n.endswith("AutoHotkey64.exe"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".part")
        tmp.write_bytes(z.read(member))
        tmp.replace(dest)
    return dest


def burst_line(resolved) -> str:
    """Runner steps -> the helper's burst command."""
    parts = []
    for r in resolved:
        parts.append(" ".join(str(x) for x in r))
    return "burst " + "|".join(parts)


class WineSender:
    """A sender (see bginput_runner) that runs bursts through wine-helper.ahk in the app's prefix."""

    TIMEOUT = 10

    def __init__(self, app: WineApp, log=print):
        self.app, self.log = app, log
        self.proc = None
        self.lock = threading.Lock()

    def start(self):
        ahk = ensure_ahk(self.log)
        env = dict(os.environ, WINEPREFIX=self.app.prefix, WINEDEBUG="-all")
        self.proc = subprocess.Popen(
            [self.app.wine, str(ahk), to_windows_path(HELPER)], env=env, cwd=str(HELPER.parent),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        if self._read() != "ready":
            raise RuntimeError("the Wine helper didn't start")
        self._call(f"target {self.app.exe_name}")

    def _read(self):
        result = []
        t = threading.Thread(target=lambda: result.append(self.proc.stdout.readline()), daemon=True)
        t.start()
        t.join(self.TIMEOUT)
        if not result:
            raise NotNow("the Wine helper isn't answering")
        return result[0].strip()

    def _call(self, line):
        with self.lock:
            if not self.proc or self.proc.poll() is not None:
                raise NotNow("the Wine helper stopped")
            self.proc.stdin.write(line + "\n")
            self.proc.stdin.flush()
            return self._read()

    def send(self, resolved):
        reply = self._call(burst_line(resolved))
        if reply.startswith("notfg"):
            other = reply[6:] or "nothing"
            raise NotNow(f"Wine's active window is {other}, not {self.app.exe_name}: click into it once")
        if reply != "ok":
            raise NotNow(reply)

    def close(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.close()
                self.proc.wait(3)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.kill()
