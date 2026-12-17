"""Run on Linux: python3 -m unittest discover -s tests -v."""
import importlib.machinery
import importlib.util
from contextlib import ExitStack
from pathlib import Path
import sys
import os
import pty
import select
import signal
import time
import fcntl
import struct
import termios
import unittest
from unittest.mock import Mock, patch

loader = importlib.machinery.SourceFileLoader("dashboard", str(Path(__file__).resolve().parents[1] / "proxmox-console-dashboard"))
spec = importlib.util.spec_from_loader(loader.name, loader)
dashboard = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = dashboard
loader.exec_module(dashboard)


class Screen:
    size = (25, 80)

    def getmaxyx(self):
        return self.size

    def erase(self):
        pass

    def refresh(self):
        pass

    def addnstr(self, y, x, text, count, attr):
        assert 0 <= y < self.size[0]
        assert 0 <= x < self.size[1]
        assert x + len(text[:count]) <= self.size[1]


class ScreensaverTests(unittest.TestCase):
    def test_config(self):
        for value in ("-1", "nan", "inf", "oops", ""):
            self.assertEqual(dashboard.screensaver_timeout(value), 300)
        self.assertEqual(dashboard.screensaver_timeout("0"), 0)
        self.assertEqual(dashboard.screensaver_timeout("12.5"), 12.5)
        self.assertEqual(dashboard.DEFAULTS["SCREENSAVER_TIMEOUT"], "300")

    def test_idle_wake_and_reenter(self):
        for key in (ord("a"), 3, 26, 27, 10, 32, dashboard.curses.KEY_UP):
            timer = dashboard.IdleTimer(5, 100)
            self.assertFalse(timer.update(104.9))
            self.assertTrue(timer.update(105))
            self.assertFalse(timer.update(106, key))
            self.assertFalse(timer.update(110.9))
            self.assertTrue(timer.update(111))

    def test_resize_does_not_wake_or_reset(self):
        timer = dashboard.IdleTimer(5, 100)
        self.assertFalse(timer.update(104, dashboard.curses.KEY_RESIZE))
        self.assertTrue(timer.update(105, dashboard.curses.KEY_RESIZE))
        self.assertTrue(timer.update(106, dashboard.curses.KEY_RESIZE))
        self.assertEqual(timer.last_activity, 100)

    def test_disabled(self):
        self.assertFalse(dashboard.IdleTimer(0, 0).update(100000))

    def test_animation_bounds_and_stable_trails(self):
        screen = Screen()
        saver = dashboard.MatrixScreensaver()
        saver.rng.seed(1)
        for size in ((1, 1), (2, 3), (25, 80), (67, 240), (20, 58)):
            screen.size = size
            saver.draw(screen, 0)
            lengths = [len(drop.glyphs) for drop in saver.drops]
            for frame in range(1, 150):
                saver.draw(screen, frame / 10)
            self.assertEqual(lengths, [len(drop.glyphs) for drop in saver.drops])

    def test_loop_collects_while_asleep_and_restores_input(self):
        clock = [0.0]
        state = dashboard.DashboardState("test", "", "", "", 1000)
        screen = Mock()
        screen.getmaxyx.return_value = (25, 80)

        def getch():
            clock[0] += 0.25
            if clock[0] >= 4:
                raise KeyboardInterrupt
            return 3 if clock[0] == 3 else -1

        screen.getch.side_effect = getch
        config = dict(dashboard.DEFAULTS, SCREENSAVER_TIMEOUT="1", UPDATE_INTERVAL="0.25")
        future = Mock()
        future.done.return_value = False
        executor = Mock()
        executor.submit.return_value = future
        samples = []
        sampler = Mock()

        def sample():
            samples.append(clock[0])
            return dashboard.Metrics(cpu_percent=clock[0])

        sampler.sample.side_effect = sample
        with ExitStack() as stack:
            for name in ("curs_set", "set_escdelay", "raw", "noraw", "cbreak", "flushinp"):
                stack.enter_context(patch.object(dashboard.curses, name))
            stack.enter_context(patch.object(dashboard.Theme, "initialise"))
            stack.enter_context(patch.object(dashboard.time, "monotonic", side_effect=lambda: clock[0]))
            stack.enter_context(patch.object(dashboard, "initialise_state", return_value=state))
            stack.enter_context(patch.object(dashboard, "FastSampler", return_value=sampler))
            stack.enter_context(patch.object(dashboard.concurrent.futures, "ThreadPoolExecutor", return_value=executor))
            draw = stack.enter_context(patch.object(dashboard, "draw_dashboard"))
            rain = stack.enter_context(patch.object(dashboard.MatrixScreensaver, "draw"))
            with self.assertRaises(KeyboardInterrupt):
                dashboard.curses_main(screen, config)
            dashboard.curses.raw.assert_called_once()
            dashboard.curses.noraw.assert_called_once()
            dashboard.curses.flushinp.assert_called_once()
            self.assertGreater(rain.call_count, 0)
            self.assertGreater(draw.call_count, 1)
        self.assertTrue(any(1 <= moment < 3 for moment in samples))
        self.assertEqual(list(state.cpu_history), samples)
        self.assertEqual(len(state.ram_history), len(samples))
        executor.shutdown.assert_called_once_with(wait=False, cancel_futures=True)

    def test_real_terminal_wake_resize_and_shutdown(self):
        pid, terminal = pty.fork()
        if pid == 0:
            try:
                os.environ["TERM"] = "linux"
                fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 25, 80, 0, 0))
                dashboard.initialise_state = lambda config: dashboard.DashboardState("test", "", "", "", 1000)
                dashboard.fetch_vms = lambda: ([], "")
                dashboard.fetch_hardware = lambda: dashboard.HardwareSnapshot()
                dashboard.run_all_probes = lambda config: None
                # Keep this PTY test focused on wake/resize/shutdown: a fixed
                # rain column outside the centered prompt makes its byte marker
                # deterministic even when rain is drawn over the prompt.
                class PtyScreensaver(dashboard.MatrixScreensaver):
                    def draw(self, screen, now):
                        if self.size != screen.getmaxyx():
                            self.size = screen.getmaxyx()
                            self.drops = [dashboard.MatrixDrop(1, 0, 1, dashboard.deque("Z"))]
                            self.last_frame = None
                        super().draw(screen, now)

                dashboard.MatrixScreensaver = PtyScreensaver
                dashboard.FastSampler = lambda *args: Mock(sample=Mock(return_value=dashboard.Metrics()))
                signal.signal(signal.SIGTERM, dashboard.request_shutdown)
                try:
                    dashboard.curses.wrapper(dashboard.curses_main, dict(dashboard.DEFAULTS, SCREENSAVER_TIMEOUT="0.8"))
                except KeyboardInterrupt:
                    pass
                os._exit(0)
            except BaseException:
                os._exit(1)

        def wait_for(marker, timeout=5):
            data = b""
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if select.select([terminal], [], [], 0.1)[0]:
                    data += os.read(terminal, 65536)
                    if marker in data:
                        return
            self.fail(f"Terminal did not display {marker!r}")

        reaped = False
        try:
            wait_for(b"CONSOLE DASHBOARD")
            wait_for(b"PRESS ANY KEY TO RETURN")
            os.write(terminal, b"\x03")
            wait_for(b"CONSOLE DASHBOARD")
            wait_for(b"PRESS ANY KEY TO RETURN")
            fcntl.ioctl(terminal, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
            os.kill(pid, signal.SIGWINCH)
            wait_for(b"PRESS ANY KEY TO RETURN")
            os.write(terminal, b"x")
            wait_for(b"CONSOLE DASHBOARD")
            wait_for(b"PRESS ANY KEY TO RETURN")
            os.kill(pid, signal.SIGTERM)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                done, status = os.waitpid(pid, os.WNOHANG)
                if done:
                    reaped = True
                    self.assertEqual(os.waitstatus_to_exitcode(status), 0)
                    break
                time.sleep(0.05)
            self.assertTrue(reaped, "Dashboard did not stop cleanly while asleep")
        finally:
            if not reaped:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
            os.close(terminal)


if __name__ == "__main__":
    unittest.main()
