import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bginput_logic as L  # noqa: E402
from bginput_runner import Desktop, NotNow, Runner  # noqa: E402

RANDOM_LOOKING = "press F4; loop; down z; wait 50; move 1..100 1..100; wait 50; up z; wait 10s"


def kinds(steps):
    return ",".join(s.kind for s in steps)


class ParseTestCase(unittest.TestCase):
    def test_random_looking(self):
        p = L.parse(RANDOM_LOOKING)
        self.assertEqual(p.errors, [])
        self.assertEqual(kinds(p.steps), "down,wait,up,down,wait,move,wait,up,wait")
        self.assertEqual(p.loop_at, 3)
        self.assertEqual(p.steps[0].key, "F4")
        self.assertEqual(p.steps[1].ms, (50, 50))
        self.assertEqual(p.steps[5].dx, (1, 100))
        self.assertEqual(p.steps[8].ms, (10000, 10000))

    def test_lines_comments_ranges(self):
        p = L.parse("move -50..50 -50..50\n# a comment\n\nwait 8s..12s")
        self.assertEqual(p.errors, [])
        self.assertEqual(p.loop_at, 0)
        self.assertEqual(p.steps[0].dx, (-50, 50))
        self.assertEqual(p.steps[1].ms, (8000, 12000))
        p = L.parse("press space 200..400; click right; LOOP; wait 1.5s")
        self.assertEqual(p.errors, [])
        self.assertEqual(p.steps[1].ms, (200, 400))
        self.assertEqual(p.steps[3].button, "right")
        self.assertEqual(p.steps[4].ms, (1500, 1500))

    def test_ranges(self):
        self.assertEqual(L.parse_range("12..3", True), (3, 12))
        self.assertIsNone(L.parse_range("abc", True))
        self.assertIsNone(L.parse_range("5s", False))
        self.assertIsNone(L.parse_range("1..2..3", False))

    def test_errors(self):
        p = L.parse("press notakey; jump; move 5; wait; click side; loop; loop")
        self.assertEqual(len(p.errors), 6)
        self.assertTrue(p.errors[0].startswith("line 1: unknown key notakey"))
        self.assertIn("only one loop", p.errors[5])
        self.assertEqual(L.parse("").errors, ["no steps"])
        self.assertEqual(L.parse("# only a comment").errors, ["no steps"])

    def test_keys(self):
        for k in ["z", "F4", "Space", "LShift", "Enter", "Up", "Numpad5", "F13", "0", "9"]:
            self.assertTrue(L.key_ok(k), k)
        self.assertEqual(L.KEY_CODES["z"], 44)   # KEY_Z
        self.assertEqual(L.KEY_CODES["f4"], 62)  # KEY_F4
        self.assertEqual(L.KEY_CODES["0"], 11)   # KEY_0
        self.assertEqual(L.KEY_CODES["1"], 2)    # KEY_1
        self.assertEqual(L.KEY_CODES["f13"], 183)
        self.assertEqual(L.KEY_CODES["f24"], 194)


class PlanTestCase(unittest.TestCase):
    def test_bursts(self):
        p = L.plan(L.parse(RANDOM_LOOKING))
        self.assertEqual(p.errors, [])
        self.assertEqual(len(p.once), 1)
        self.assertEqual(kinds(p.once[0].actions), "down,wait,up")
        self.assertEqual(p.once[0].wait, ())
        self.assertEqual(len(p.repeat), 1)
        self.assertEqual(kinds(p.repeat[0].actions), "down,wait,move,wait,up")
        self.assertEqual(p.repeat[0].wait, (10000, 10000))
        p = L.plan(L.parse("press a; wait 2s; press b; wait 500; press c; wait 3s"))
        self.assertEqual(len(p.repeat), 2)
        self.assertEqual(kinds(p.repeat[1].actions), "down,wait,up,wait,down,wait,up")
        self.assertEqual(len(L.plan(L.parse("wait 500..1500; press a")).repeat), 2)

    def test_needs_a_wait(self):
        self.assertIn("needs a wait", L.plan(L.parse("press a")).errors[0])
        self.assertEqual(L.plan(L.parse("press a; loop")).errors, [])
        self.assertEqual(L.plan(L.parse("press a 100")).errors, [])

    def test_switch_mode_releases(self):
        self.assertEqual(L.plan(L.parse("down w; wait 30s; up w"), "background").errors, [])
        errors = L.plan(L.parse("down w; wait 30s; up w"), "switch").errors
        self.assertEqual(len(errors), 1)
        self.assertIn("release w", errors[0])
        self.assertEqual(L.plan(L.parse("down z; wait 50; up z; wait 10s"), "switch").errors, [])

    def test_text(self):
        self.assertEqual(L.pick((7, 7), lambda lo, hi: 999), 7)
        self.assertEqual(L.pick((1, 100), lambda lo, hi: lo + hi), 101)
        self.assertEqual(L.step_text(L.Step("down", key="z")), "z↓")
        self.assertEqual(L.step_text(L.Step("up", key="F4")), "F4↑")
        self.assertEqual(L.step_text(L.Step("move"), 34, -7), "mouse +34,-7")
        self.assertEqual(L.step_text(L.Step("move"), 0, 5), "mouse 0,+5")
        self.assertEqual(L.step_text(L.Step("click", button="left")), "left click")
        self.assertEqual(L.format_ms(850), "850 ms")
        self.assertEqual(L.format_ms(1500), "1.5 s")
        self.assertEqual(L.format_ms(2000), "2 s")
        self.assertEqual(L.format_ms(10400), "10 s")


class OverlayPlacementTestCase(unittest.TestCase):
    def test_clamp_margins(self):
        # The saved position that hid the overlay: 2350 px up on a 1440 px tall monitor.
        self.assertEqual(L.clamp_margins(1163, 2350, 3440, 1440, 400, 90), (1163, 1350))
        self.assertEqual(L.clamp_margins(16, 16, 1920, 1080, 400, 90), (16, 16), "in range: unchanged")
        self.assertEqual(L.clamp_margins(-50, 5000, 1920, 1080, 400, 90), (0, 990))
        self.assertEqual(L.clamp_margins(9000, 0, 1920, 1080, 400, 90), (1520, 0))


class FakeSender:
    def __init__(self, fail=0):
        self.sent, self.fail = [], fail

    def send(self, resolved):
        if self.fail:
            self.fail -= 1
            raise NotNow("couldn't bring the window forward")
        self.sent.append(resolved)


class FakeDesktop(Desktop):
    def __init__(self):
        self.exists, self.active, self.idle = True, False, 99999

    def target_exists(self):
        return self.exists

    def target_active(self):
        return self.active

    def idle_ms(self):
        return self.idle


def runner(text, mode="background", sender=None, desktop=None, **kw):
    clock = [100.0]
    r = Runner(L.plan(L.parse(text), mode), sender or FakeSender(), desktop or FakeDesktop(), mode=mode,
               rnd=lambda lo, hi: lo, clock=lambda: clock[0], **kw)
    r.clock_now = clock  # tests move time on with advance(r, ms)
    return r


def advance(r, ms):
    r.clock_now[0] += ms / 1000


class RunnerTestCase(unittest.TestCase):
    def test_once_then_repeat(self):
        r = runner(RANDOM_LOOKING)
        self.assertEqual(r.step(), 10)  # the F4 press, nothing to wait for after it
        self.assertEqual(r.sender.sent[0], [("down", "F4"), ("wait", 50), ("up", "F4")])
        advance(r, 10)
        self.assertEqual(r.step(), 10000)
        self.assertEqual(r.sender.sent[1], [("down", "z"), ("wait", 50), ("move", 1, 1), ("wait", 50), ("up", "z")])
        self.assertIn("z↓ · mouse +1,+1 · z↑", r.last_line)
        self.assertEqual(r.step(), Runner.IDLE_POLL_MS, "not due yet")
        advance(r, 10000)
        self.assertEqual(r.step(), 10000)  # repeats
        self.assertEqual(r.sent, 3)
        self.assertEqual(r.held, {})
        self.assertIn("next in 10 s · 3 bursts sent · background", r.status_line())

    def test_run_once_ends(self):
        r = runner("press h; press i; loop")
        self.assertIsNone(r.step())
        self.assertEqual(r.why, "done")
        self.assertEqual([a[0] for a in r.sender.sent[0]], ["down", "wait", "up", "down", "wait", "up"])

    def test_in_front_it_counts_down_once_you_pause(self):
        # The window in front: nothing while you're active; after a 3 s pause a 60 s countdown,
        # reset by any input; at zero the burst goes.
        d = FakeDesktop()
        d.active, d.idle = True, 1000
        r = runner("press p; wait 10s", mode="switch", desktop=d, idle_ms=3000)
        self.assertEqual(r.step(), Runner.IDLE_POLL_MS)
        self.assertEqual(r.status, "counts down once you pause")
        d.idle = 3000
        self.assertEqual(r.step(), Runner.IDLE_POLL_MS)
        self.assertEqual(r.status, "idle: sends in 60 s")
        d.idle = 40000
        r.step()
        self.assertEqual(r.status, "idle: sends in 23 s")
        d.idle = 500  # you touched something: back to waiting for a pause
        r.step()
        self.assertEqual(r.status, "counts down once you pause")
        self.assertEqual(r.sent, 0)
        d.idle = 63000
        self.assertEqual(r.step(), 10000, "sent")
        self.assertEqual(r.sent, 1)
        d.idle = 73000  # still away 10 s later: the next one goes on its normal rhythm
        advance(r, 10000)
        self.assertEqual(r.step(), 10000)
        self.assertEqual(r.sent, 2)

    def test_status_between_bursts_follows_you_into_the_window(self):
        # A burst went while you were elsewhere and idle; then you came back into the window and
        # typed. The wait before the next burst mustn't keep showing "next in N s".
        clock = [100.0]
        d = FakeDesktop()
        d.idle = 5000
        r = Runner(L.plan(L.parse("press x; wait 10s"), "switch"), FakeSender(), d, mode="switch",
                   idle_ms=3000, rnd=lambda lo, hi: lo, clock=lambda: clock[0])
        self.assertEqual(r.step(), 10000)
        self.assertTrue(r.status_line().startswith("next in 10 s"))
        d.active, d.idle = True, 200
        clock[0] += 2
        self.assertTrue(r.status_line().startswith("counts down once you pause"), r.status_line())
        d.idle = 4000  # paused in the game: the 60 s countdown, measured from your last input
        self.assertTrue(r.status_line().startswith("idle: sends in 59 s"), r.status_line())  # 3 + 60 - 4
        d.active = False
        self.assertTrue(r.status_line().startswith("next in 8 s"), r.status_line())

    def test_typing_in_the_window_restarts_the_limit_for_when_you_leave(self):
        # Busy elsewhere for 30 s, then typing in the window, then back out still busy: the 60 s
        # "sends anyway" count starts over from leaving the window, not from where it was.
        clock = [100.0]
        d = FakeDesktop()
        d.idle = 0
        r = Runner(L.plan(L.parse("press x; wait 10s"), "switch"), FakeSender(), d, mode="switch",
                   idle_ms=3000, rnd=lambda lo, hi: lo, clock=lambda: clock[0])

        def run(seconds):
            for _ in range(int(seconds * 4)):
                r.step()
                clock[0] += 0.25

        run(30)
        self.assertIn("sends anyway in 31 s", r.status_line())
        d.active = True
        run(5)
        self.assertTrue(r.status_line().startswith("counts down once you pause"))
        d.active = False
        run(1)
        self.assertIn("sends anyway in 59 s", r.status_line())
        self.assertEqual(r.sent, 0)

    def test_your_input_in_the_window_moves_the_next_burst_back(self):
        # The trace that showed it: a burst at 12:31:49, then you played in the game. Real input
        # there resets its idle timer, so the next burst moves to a full interval after it.
        d = FakeDesktop()
        d.idle = 5000
        r = runner("press x; wait 60s", mode="switch", desktop=d, idle_ms=3000)
        self.assertEqual(r.step(), 60000)
        advance(r, 30000)
        d.active, d.idle = True, 0  # into the game, playing
        self.assertEqual(r.step(), Runner.IDLE_POLL_MS)
        advance(r, 20000)
        r.step()  # still playing, 50 s after the burst
        d.active = False  # out again, busy
        self.assertTrue(r.status_line().startswith("next in 60 s"), r.status_line())
        advance(r, 59000)
        self.assertEqual(r.step(), Runner.IDLE_POLL_MS)
        self.assertEqual(r.sent, 1, "not due until 60 s after your last input in the game")
        d.idle = 4000
        advance(r, 1000)
        self.assertEqual(r.step(), 60000)
        self.assertEqual(r.sent, 2)

    def test_switch_waits_for_idle(self):
        d = FakeDesktop()
        d.idle = 500
        r = runner("press x; wait 2s", mode="switch", desktop=d, idle_ms=3000)
        self.assertEqual(r.step(), Runner.IDLE_POLL_MS)
        self.assertIn("waiting for a 3 s pause", r.status)
        d.idle = 3500
        self.assertEqual(r.step(), 2000)
        r = runner("press x; wait 2s", mode="background", desktop=d)
        d.idle = 0
        self.assertEqual(r.step(), 2000)  # background mode doesn't care

    def test_switch_sends_anyway_after_the_longest_wait(self):
        # Steady typing or scrolling never gives a pause: the burst goes once the limit is up.
        clock = [100.0]
        d = FakeDesktop()
        d.idle = 0
        r = Runner(L.plan(L.parse("press x; wait 2s"), "switch"), FakeSender(), d, mode="switch",
                   idle_ms=3000, rnd=lambda lo, hi: lo, clock=lambda: clock[0])
        self.assertEqual(r.step(), Runner.IDLE_POLL_MS)
        self.assertIn("sends anyway in 60 s", r.status)
        clock[0] += 59
        self.assertEqual(r.step(), Runner.IDLE_POLL_MS)
        self.assertEqual(r.sent, 0)
        clock[0] += 1.5
        self.assertEqual(r.step(), 2000, "sent")
        self.assertEqual(r.sent, 1)
        clock[0] += 2  # the burst's wait 2s: now the next one is due
        self.assertEqual(r.step(), Runner.IDLE_POLL_MS, "the next burst waits afresh")
        self.assertIn("sends anyway in 60 s", r.status)

    def test_never_forced_while_you_play_in_it(self):
        # In the game and active: a burst never goes by force (you're playing).
        clock = [100.0]
        d = FakeDesktop()
        d.idle, d.active = 0, True
        r = Runner(L.plan(L.parse("press x; wait 2s"), "switch"), FakeSender(), d, mode="switch",
                   idle_ms=3000, rnd=lambda lo, hi: lo, clock=lambda: clock[0])
        for _ in range(5):
            clock[0] += 30
            self.assertEqual(r.step(), Runner.IDLE_POLL_MS)
        self.assertIn("counts down once you pause", r.status)
        self.assertEqual(r.sent, 0, "150 s of play, nothing forced")
        d.active = False  # you switch away, still busy elsewhere: the 60 s count starts now
        clock[0] += 59
        self.assertEqual(r.step(), Runner.IDLE_POLL_MS)
        clock[0] += 2
        self.assertEqual(r.step(), 2000)
        self.assertEqual(r.sent, 1)

    def test_time_in_the_game_resets_the_wait(self):
        clock = [100.0]
        d = FakeDesktop()
        d.idle = 0
        r = Runner(L.plan(L.parse("press x; wait 2s"), "switch"), FakeSender(), d, mode="switch",
                   idle_ms=3000, rnd=lambda lo, hi: lo, clock=lambda: clock[0])
        r.step()
        clock[0] += 50
        d.active = True
        r.step()  # you're in the game, busy
        d.active = False
        clock[0] += 20
        self.assertEqual(r.step(), Runner.IDLE_POLL_MS, "the 60 s count starts over from leaving the game")
        self.assertEqual(r.sent, 0)

    def test_retry_when_sender_cannot(self):
        r = runner("press x; wait 2s", sender=FakeSender(fail=1))
        self.assertEqual(r.step(), Runner.RETRY_MS)
        self.assertIn("couldn't", r.status)
        self.assertEqual(r.sent, 0)
        self.assertEqual(r.step(), 2000)
        self.assertEqual(r.sent, 1)

    def test_window_closed(self):
        d = FakeDesktop()
        r = runner("press x; wait 2s", desktop=d)
        d.exists = False
        self.assertIsNone(r.step())
        self.assertEqual(r.status_line(), "The window closed")

    def test_stop_releases_held_keys(self):
        r = runner("down w; wait 30s; up w; wait 1s")
        r.step()
        self.assertEqual(r.held, {"w": "w"})
        r.stop()
        self.assertEqual(r.sender.sent[-1], [("up", "w")])
        self.assertEqual(r.why, "stopped")
        self.assertIsNone(r.step())


if __name__ == "__main__":
    unittest.main()
