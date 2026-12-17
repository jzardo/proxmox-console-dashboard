"""Exercise login-hint configuration through the real dashboard footer."""
import importlib.machinery
import importlib.util
import sys
import tempfile
import unittest
import fcntl
import os
import pty
import select
import signal
import struct
import termios
import time
from pathlib import Path
from contextlib import ExitStack
from unittest.mock import Mock, patch

loader = importlib.machinery.SourceFileLoader("dashboard_login_test", str(Path(__file__).resolve().parents[1] / "proxmox-console-dashboard"))
spec = importlib.util.spec_from_loader(loader.name, loader)
dashboard = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = dashboard
loader.exec_module(dashboard)


class Renderer:
    def __init__(self):
        self.text = []
    def fill(self, *args):
        pass
    def put(self, y, x, text, attr, width):
        self.text.append(text[:width])


class LoginHintTests(unittest.TestCase):
    def footer(self, config):
        renderer = Renderer()
        screen = Mock()
        screen.getmaxyx.return_value = (25, 80)
        state = dashboard.DashboardState("test", "", "", "", 1000)
        with ExitStack() as stack:
            stack.enter_context(patch.object(dashboard, "Renderer", return_value=renderer))
            for name in ("draw_header", "draw_connectivity", "draw_hardware_row", "draw_compact_resources", "draw_vms"):
                stack.enter_context(patch.object(dashboard, name))
            dashboard.draw_dashboard(screen, state, config, 1)
        return " ".join(renderer.text)

    def test_default_preserves_existing_f2_hint(self):
        self.assertIn("ALT+F2  LOCAL LOGIN", self.footer(dashboard.DEFAULTS))

    def test_configured_vt1_hint_is_rendered(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dashboard.conf"
            path.write_text('LOGIN_VT="1"\n', encoding="utf-8")
            text = self.footer(dashboard.load_config(str(path)))
        self.assertIn("ALT+F1  LOCAL LOGIN", text)
        self.assertNotIn("ALT+F2  LOCAL LOGIN", text)

    def test_configured_f12_hint_is_rendered(self):
        self.assertIn("ALT+F12  LOCAL LOGIN", self.footer(dict(dashboard.DEFAULTS, LOGIN_VT="12")))

    def test_invalid_value_falls_back_without_terminal_controls(self):
        for value in ("0", "13", "-1", "1\x1b[2J", "", "wat"):
            with self.subTest(value=value):
                text = self.footer(dict(dashboard.DEFAULTS, LOGIN_VT=value))
                self.assertIn("ALT+F2  LOCAL LOGIN", text)
                self.assertNotIn("\x1b", text)

    def test_configured_hint_on_real_pty(self):
        pid, terminal = pty.fork()
        if pid == 0:
            try:
                os.environ["TERM"] = "linux"
                fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 25, 80, 0, 0))
                dashboard.initialise_state = lambda config: dashboard.DashboardState("test", "", "", "", 1000)
                dashboard.fetch_vms = lambda: ([], "")
                dashboard.fetch_hardware = lambda: dashboard.HardwareSnapshot()
                dashboard.run_all_probes = lambda config: None
                class Sampler:
                    def __init__(self, *args): pass
                    def sample(self): return dashboard.Metrics()
                dashboard.FastSampler = Sampler
                signal.signal(signal.SIGTERM, dashboard.request_shutdown)
                try:
                    dashboard.curses.wrapper(dashboard.curses_main, dict(dashboard.DEFAULTS, LOGIN_VT="1", SCREENSAVER_TIMEOUT="0"))
                except KeyboardInterrupt:
                    pass
                os._exit(0)
            except BaseException:
                os._exit(1)
        reaped = False
        try:
            data = b""
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and b"ALT+F1  LOCAL LOGIN" not in data:
                if select.select([terminal], [], [], 0.1)[0]:
                    data += os.read(terminal, 65536)
            self.assertIn(b"ALT+F1  LOCAL LOGIN", data)
            self.assertNotIn(b"ALT+F2  LOCAL LOGIN", data)
            os.kill(pid, signal.SIGTERM)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                done, status = os.waitpid(pid, os.WNOHANG)
                if done:
                    reaped = True
                    self.assertEqual(os.waitstatus_to_exitcode(status), 0)
                    break
                time.sleep(0.05)
            self.assertTrue(reaped, "dashboard did not exit")
        finally:
            if not reaped:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
            os.close(terminal)


if __name__ == "__main__":
    unittest.main()
