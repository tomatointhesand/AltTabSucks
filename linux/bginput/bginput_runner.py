"""
The run of one background input routine: which burst goes next, when, and when to hold off. Senders and the questions about the desktop
(does the window still exist, is it in front, has the user been idle) are passed in, so this is
tested without a desktop (tests/test_bginput_runner.py).

The app calls step() in a worker thread and waits the milliseconds it returns before calling it
again; None means the routine is over (see why).
"""

import random
import time

from bginput_logic import Plan, format_ms, pick, step_text


class NotNow(Exception):
    """A sender couldn't deliver right now (e.g. the window wouldn't come forward); retried."""


class Desktop:
    """What the runner asks about the desktop. The app's version asks KWin and the idle watch."""

    def target_exists(self) -> bool:
        return True

    def target_active(self) -> bool:
        return False

    def idle_ms(self) -> float:
        return float("inf")


class Runner:
    RETRY_MS = 1000
    IDLE_POLL_MS = 250
    # The longest a burst waits for you to pause before it goes anyway. Without a limit, steady
    # typing or scrolling (reading a page) held every burst off until the game timed out.
    MAX_IDLE_WAIT_MS = 60000

    def __init__(self, plan: Plan, sender, desktop: Desktop, mode="background", idle_ms=3000,
                 rnd=random.randint, clock=time.monotonic):
        self.plan, self.sender, self.desktop = plan, sender, desktop
        self.mode, self.idle_ms = mode, idle_ms
        self.rnd, self.clock = rnd, clock
        self.phase = "once" if plan.once else "repeat"
        self.idx = 0
        self.held = {}                 # lower name -> key, for keys down right now
        self.sent = 0
        self.last_line = ""
        self.last_sent_at = None       # clock() of the last burst, for the overlay's highlight
        self.status = "starting"
        self.next_at = clock()
        self.why = ""                  # why it ended: "done", "the window closed", ...
        self.waiting_since = None      # clock() when the due burst started waiting for you to pause
        self.interval_ms = 0           # the wait after the last burst: how far your own input pushes the next

    @property
    def finished(self) -> bool:
        return bool(self.why)

    def step(self):
        """Send the next burst if it's time and allowed. Returns ms until the next call, or None."""
        if self.why:
            return None
        if not self.desktop.target_exists():
            self.why = "the window closed"
            return None
        now = self.clock()
        if now < self.next_at:
            # Between bursts. Your own input in the window resets its idle timer just as a burst
            # does, so while you're active in it the next burst moves to a full interval after
            # your latest input (and coming out of it shows a fresh countdown).
            if self.mode == "switch" and self.desktop.target_active() and self.desktop.idle_ms() < self.idle_ms:
                self.next_at = max(self.next_at, now + self.interval_ms / 1000)
            self.status = ""
            return min(self.IDLE_POLL_MS, max(10, int((self.next_at - now) * 1000) + 1))
        if self.mode == "switch" and self.desktop.target_active():
            # In front, the window gets your own input (you're playing), so it can't go idle:
            # nothing is sent while you're active. Once you've paused for idle_ms, a countdown of
            # MAX_IDLE_WAIT_MS starts, which any input of yours resets; at zero the burst goes.
            # Measured from your last input, so after a long time away bursts keep their rhythm.
            idle = self.desktop.idle_ms()
            self.waiting_since = self.clock()  # elsewhere, the 60 s limit counts from leaving it
            if idle < self.idle_ms:
                self.status = "counts down once you pause"
                return self.IDLE_POLL_MS
            left = (self.idle_ms + self.MAX_IDLE_WAIT_MS - idle) / 1000
            if left > 0:
                self.status = f"idle: sends in {int(left + 0.999)} s"
                return self.IDLE_POLL_MS
        elif self.mode == "switch" and self.desktop.idle_ms() < self.idle_ms:
            now = self.clock()
            if self.waiting_since is None:
                self.waiting_since = now
            # Elsewhere the limit doesn't move, or steady input there would starve every burst.
            left = self.MAX_IDLE_WAIT_MS / 1000 - (now - self.waiting_since)
            if left > 0:
                self.status = (f"waiting for a {self.idle_ms // 1000} s pause from you "
                               f"(sends anyway in {int(left + 0.999)} s)")
                return self.IDLE_POLL_MS
            # Waited long enough: send now, whatever you're doing.
        bursts = self.plan.once if self.phase == "once" else self.plan.repeat
        burst = bursts[self.idx]
        try:
            texts = self._send(burst.actions)
        except NotNow as e:
            self.status = str(e)
            return self.RETRY_MS
        self.waiting_since = None
        if texts:
            self.sent += 1
            self.last_line = time.strftime("%H:%M:%S") + "  " + " · ".join(texts)
            self.last_sent_at = self.clock()
        self.idx += 1
        if self.idx >= len(bursts):
            if self.phase == "once" and self.plan.repeat:
                self.phase, self.idx = "repeat", 0
            elif self.phase == "repeat":
                self.idx = 0
            else:
                self.why = "done"
                return None
        wait = pick(burst.wait, self.rnd) if burst.wait else 10
        self.interval_ms = wait
        self.next_at = self.clock() + wait / 1000
        self.status = ""
        return wait

    def _send(self, actions):
        """The burst's steps with the values picked, given to the sender in one go (it runs the short
        waits itself, so a burst arrives as written). Returns the overlay texts."""
        resolved, texts = [], []
        for s in actions:
            if s.kind == "wait":
                resolved.append(("wait", pick(s.ms, self.rnd)))
            elif s.kind in ("down", "up"):
                resolved.append((s.kind, s.key))
                texts.append(step_text(s))
            elif s.kind == "move":
                dx, dy = pick(s.dx, self.rnd), pick(s.dy, self.rnd)
                resolved.append(("move", dx, dy))
                texts.append(step_text(s, dx, dy))
            elif s.kind == "click":
                resolved.append(("click", s.button))
                texts.append(step_text(s))
        self.sender.send(resolved)
        for r in resolved:
            if r[0] == "down":
                self.held[r[1].lower()] = r[1]
            elif r[0] == "up":
                self.held.pop(r[1].lower(), None)
        return texts

    def stop(self, why="stopped"):
        """Ends the routine, releasing any key it left down."""
        if not self.why:
            self.why = why
        if self.held:
            try:
                self.sender.send([("up", k) for k in self.held.values()])
            except Exception:  # the window may be gone; nothing left to release then
                pass
            self.held.clear()

    def status_line(self) -> str:
        if self.why:
            return self.why[:1].upper() + self.why[1:]
        status = self.status
        if not status:
            # Between bursts the runner sleeps, so this is worked out live: you may have gone into
            # the window (or come out) since the last burst. In it, the in-game rule applies when
            # the burst is due (step), and that's what shows.
            left = max(0.0, self.next_at - self.clock())
            if self.mode == "switch" and self.desktop.target_active():
                idle = self.desktop.idle_ms()
                if idle < self.idle_ms:
                    status = "counts down once you pause"
                else:
                    left = max(left, (self.idle_ms + self.MAX_IDLE_WAIT_MS - idle) / 1000)
                    status = f"idle: sends in {int(left + 0.999)} s"
            else:
                status = "next in " + format_ms(-(-left // 1) * 1000)
        n = self.sent
        return f"{status} · {n} burst{'' if n == 1 else 's'} sent · {'brief switch' if self.mode == 'switch' else 'background'}"
