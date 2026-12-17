"""Exercise the real script entrypoint in private PTYs with synthetic collectors."""
import fcntl
import os
from pathlib import Path
import pty
import runpy
import select
import signal
import struct
import sys
import tempfile
import termios
import time
import traceback
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "proxmox-console-dashboard"


def install_fixture(g, fault):
    """Replace only collectors and fault boundaries after script imports, before main."""
    def marker(name):
        os.write(2, (name + "\n").encode())

    def stall(name):
        marker("FAULT_" + name.upper())
        time.sleep(10)

    def state(_config):
        if fault == "startup":
            stall("startup")
        return g["DashboardState"]("fixture", "", "", "", 1000)

    g["initialise_state"] = state
    g["fetch_vms"] = lambda: ([], "")
    g["fetch_hardware"] = lambda: g["HardwareSnapshot"]()
    g["run_all_probes"] = lambda config: g["ProbeBundle"]({}, g["NetworkDiscovery"]("", "", "", 1000))

    class Sampler:
        def __init__(self, *args):
            pass
        def sample(self):
            return g["Metrics"]()

    g["FastSampler"] = Sampler
    original_draw = g["draw_dashboard"]
    original_saver = g["MatrixScreensaver"].draw
    counts = {"draw": 0, "saver": 0, "refresh": 0}

    def draw(*args):
        counts["draw"] += 1
        if fault == "draw" and counts["draw"] == 2:
            stall("draw")
        original_draw(*args)
        marker("DONE_DRAW")

    def saver(*args):
        counts["saver"] += 1
        if fault == "saver" and counts["saver"] == 2:
            stall("saver")
        original_saver(*args)
        marker("DONE_SAVER")

    class ScreenProxy:
        def __init__(self, screen):
            self.screen = screen
        def __getattr__(self, name):
            return getattr(self.screen, name)
        def refresh(self):
            counts["refresh"] += 1
            if fault == "startup_refresh" and counts["refresh"] == 1:
                stall("startup_refresh")
            # Startup blank is first; stall after a completed dashboard frame.
            if fault == "refresh" and counts["refresh"] == 3:
                stall("refresh")
            return self.screen.refresh()

    original_curses_main = g["curses_main"]
    g["curses_main"] = lambda screen, config: original_curses_main(ScreenProxy(screen), config)
    g["draw_dashboard"] = draw
    g["MatrixScreensaver"].draw = saver
    g["run_check"] = lambda config: (marker("CHECK_CALLED") or 0)
    if fault == "ignored":
        signal.signal(signal.SIGALRM, signal.SIG_IGN)
    elif fault == "handler":
        signal.signal(signal.SIGALRM, lambda *_: None)
    elif fault == "blocked":
        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})
    elif fault == "timer":
        signal.setitimer(signal.ITIMER_REAL, 20)


class WatchdogPTYTests(unittest.TestCase):
    def start(self, config, fault="", check=False):
        temp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "config"
        path.write_text(config)
        pid, fd = pty.fork()
        if pid == 0:
            try:
                os.environ["TERM"] = "linux"
                fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 25, 80, 0, 0))
                sys.argv = [str(SCRIPT), "--config", str(path)] + (["--check"] if check else [])
                def trace(frame, event, arg):
                    if event == "call" and frame.f_code.co_name == "main" and frame.f_code.co_filename == str(SCRIPT):
                        install_fixture(frame.f_globals, fault)
                        def on_main(frame, event, arg):
                            if event == "return":
                                timer = signal.getitimer(signal.ITIMER_REAL)
                                os.write(2, f"MAIN_RETURN timer={timer[0]:.1f},{timer[1]:.1f}\n".encode())
                            return on_main
                        return on_main
                    return None
                sys.settrace(trace)
                try:
                    runpy.run_path(str(SCRIPT), run_name="__main__")
                except SystemExit as exit_error:
                    os._exit(exit_error.code if isinstance(exit_error.code, int) else 99)
                os._exit(99)
            except BaseException:
                traceback.print_exc()
                os._exit(98)
        self.addCleanup(os.close, fd)
        self.live = getattr(self, "live", set())
        self.live.add(pid)
        self.addCleanup(self.kill_child, pid)
        return pid, fd

    def kill_child(self, pid):
        if pid in self.live:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            os.waitpid(pid, 0)
            self.live.remove(pid)

    def wait_marker(self, fd, marker, timeout=5):
        data = b""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if select.select([fd], [], [], 0.1)[0]:
                try:
                    data += os.read(fd, 65536)
                except OSError:
                    break
                if marker in data:
                    return data
        self.fail(f"missing {marker!r}; output={data[-1500:]!r}")

    def observe(self, fd, seconds):
        data = b""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if select.select([fd], [], [], min(0.1, max(0, deadline - time.monotonic())))[0]:
                try:
                    data += os.read(fd, 65536)
                except OSError:
                    break
        return data

    def wait_exit(self, pid, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:
                self.live.remove(pid)
                return os.waitstatus_to_exitcode(status)
            time.sleep(0.02)
        self.fail("child did not exit")

    def test_startup_stall_terminates_by_sigalrm(self):
        pid, fd = self.start("RENDER_WATCHDOG_TIMEOUT=1\n", "startup")
        self.wait_marker(fd, b"FAULT_STARTUP")
        self.assertEqual(self.wait_exit(pid, 3), -signal.SIGALRM)

    def test_initial_blank_refresh_stall_terminates_by_sigalrm(self):
        pid, fd = self.start("RENDER_WATCHDOG_TIMEOUT=1\n", "startup_refresh")
        self.wait_marker(fd, b"FAULT_STARTUP_REFRESH")
        self.assertEqual(self.wait_exit(pid, 3), -signal.SIGALRM)

    def test_default_off_does_not_interrupt_startup(self):
        pid, fd = self.start("", "startup")
        self.wait_marker(fd, b"FAULT_STARTUP")
        time.sleep(1.5)
        self.assertEqual(os.waitpid(pid, os.WNOHANG)[0], 0)
        os.kill(pid, signal.SIGTERM)
        self.wait_marker(fd, b"MAIN_RETURN timer=0.0,0.0")
        self.assertEqual(self.wait_exit(pid), 0)

    def test_draw_and_refresh_stalls_terminate_by_sigalrm(self):
        for fault in ("draw", "refresh"):
            with self.subTest(fault=fault):
                pid, fd = self.start("RENDER_WATCHDOG_TIMEOUT=1\nSCREENSAVER_TIMEOUT=0\n", fault)
                output = self.wait_marker(fd, ("FAULT_" + fault.upper()).encode())
                self.assertIn(b"DONE_DRAW", output)
                self.assertEqual(self.wait_exit(pid, 3), -signal.SIGALRM)

    def test_saver_stall_terminates_by_sigalrm(self):
        pid, fd = self.start("RENDER_WATCHDOG_TIMEOUT=1\nSCREENSAVER_TIMEOUT=0.3\n", "saver")
        output = self.wait_marker(fd, b"FAULT_SAVER")
        self.assertIn(b"DONE_SAVER", output)
        self.assertEqual(self.wait_exit(pid, 3), -signal.SIGALRM)

    def test_healthy_dashboard_rearms_and_sigterm_disarms(self):
        pid, fd = self.start("RENDER_WATCHDOG_TIMEOUT=1\nSCREENSAVER_TIMEOUT=0\n")
        self.wait_marker(fd, b"DONE_DRAW")
        output = self.observe(fd, 2.4)
        self.assertGreaterEqual(output.count(b"DONE_DRAW"), 3)
        self.assertEqual(os.waitpid(pid, os.WNOHANG)[0], 0)
        os.kill(pid, signal.SIGTERM)
        self.wait_marker(fd, b"MAIN_RETURN timer=0.0,0.0")
        self.assertEqual(self.wait_exit(pid), 0)

    def test_healthy_saver_rearms_and_sigterm_disarms(self):
        pid, fd = self.start("RENDER_WATCHDOG_TIMEOUT=1\nSCREENSAVER_TIMEOUT=0.3\n")
        self.wait_marker(fd, b"DONE_SAVER")
        output = self.observe(fd, 2.4)
        self.assertGreaterEqual(output.count(b"DONE_SAVER"), 5)
        self.assertEqual(os.waitpid(pid, os.WNOHANG)[0], 0)
        os.kill(pid, signal.SIGTERM)
        self.wait_marker(fd, b"MAIN_RETURN timer=0.0,0.0")
        self.assertEqual(self.wait_exit(pid), 0)

    def test_enabled_refuses_alarm_conflicts(self):
        for fault, reason in (("ignored", b"disposition"), ("handler", b"disposition"),
                              ("blocked", b"blocked"), ("timer", b"already in use")):
            with self.subTest(fault=fault):
                pid, fd = self.start("RENDER_WATCHDOG_TIMEOUT=1\n", fault)
                self.wait_marker(fd, reason)
                self.assertEqual(self.wait_exit(pid), 1)

    def test_invalid_watchdog_assignment_syntax_refuses(self):
        for value in ('RENDER_WATCHDOG_TIMEOUT="30\n',
                      'RENDER_WATCHDOG_TIMEOUT=\n',
                      'RENDER_WATCHDOG_TIMEOUT=30 extra\n',
                      'RENDER_WATCHDOG_TIMEOUT=30\nRENDER_WATCHDOG_TIMEOUT=0\n'):
            with self.subTest(value=value):
                pid, fd = self.start(value, "startup")
                self.wait_marker(fd, b"Unable to start render watchdog", timeout=2)
                self.assertEqual(self.wait_exit(pid), 1)

    def test_invalid_timeout_refuses(self):
        for value in ("nan", "inf", "-1", "0.5", "junk"):
            with self.subTest(value=value):
                pid, fd = self.start(f"RENDER_WATCHDOG_TIMEOUT={value}\n")
                self.wait_marker(fd, b"Unable to start render watchdog")
                self.assertEqual(self.wait_exit(pid), 1)

    def test_disabled_does_not_touch_existing_alarm(self):
        pid, fd = self.start("RENDER_WATCHDOG_TIMEOUT=0.0\nSCREENSAVER_TIMEOUT=0\n", "timer")
        self.wait_marker(fd, b"DONE_DRAW")
        os.kill(pid, signal.SIGTERM)
        output = self.wait_marker(fd, b"MAIN_RETURN timer=")
        self.assertNotIn(b"MAIN_RETURN timer=0.0,0.0", output)
        self.assertEqual(self.wait_exit(pid), 0)

    def test_check_mode_does_not_use_watchdog(self):
        pid, fd = self.start("RENDER_WATCHDOG_TIMEOUT=1\n", "ignored", check=True)
        self.wait_marker(fd, b"CHECK_CALLED")
        self.assertEqual(self.wait_exit(pid), 0)


if __name__ == "__main__":
    unittest.main()
