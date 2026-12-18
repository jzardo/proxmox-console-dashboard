"""Offline regression tests for independently scheduled hardware collectors."""
import concurrent.futures
import importlib.machinery
import importlib.util
from contextlib import ExitStack
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

loader = importlib.machinery.SourceFileLoader("hardware_dashboard", str(Path(__file__).resolve().parents[1] / "proxmox-console-dashboard"))
spec = importlib.util.spec_from_loader(loader.name, loader)
dashboard = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = dashboard
loader.exec_module(dashboard)


class ImmediateExecutor:
    def __init__(self, **kwargs):
        self.pending = []

    def submit(self, fn, *args):
        future = concurrent.futures.Future()
        try:
            future.set_result(fn(*args))
        except Exception as exc:
            future.set_exception(exc)
        return future

    def shutdown(self, **kwargs):
        pass


class HardwareIntervalsTests(unittest.TestCase):
    def test_config_inheritance_and_invalid_values(self):
        for value in ("", "0", "-1", "nan", "inf", "-inf", "nonsense", None):
            self.assertEqual(dashboard.hardware_interval(value, 23.0), 23.0)
        self.assertEqual(dashboard.hardware_interval("2.5", 23), 2.5)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "dashboard.conf"
            path.write_text('HARDWARE_INTERVAL=23\nSMART_INTERVAL=3\n')
            config = dashboard.load_config(str(path))
        self.assertEqual(config["SMART_INTERVAL"], "3")
        for key in ("STORAGE_INTERVAL", "ZFS_INTERVAL", "CPU_TEMP_INTERVAL"):
            self.assertEqual(dashboard.hardware_interval(config[key], float(config["HARDWARE_INTERVAL"])), 23)

    def test_distinct_intervals_run_underlying_collectors(self):
        clock = [0]
        screen = Mock()
        screen.getmaxyx.return_value = (25, 80)
        def getch():
            clock[0] += 1
            if clock[0] > 9:
                raise KeyboardInterrupt
            return -1
        screen.getch.side_effect = getch
        state = dashboard.DashboardState("test", "", "", "", 1000)
        config = dict(dashboard.DEFAULTS, HARDWARE_INTERVAL="10", STORAGE_INTERVAL="2", SMART_INTERVAL="3", ZFS_INTERVAL="4", CPU_TEMP_INTERVAL="5")
        with ExitStack() as stack:
            for name in ("curs_set", "set_escdelay"):
                stack.enter_context(patch.object(dashboard.curses, name))
            stack.enter_context(patch.object(dashboard.Theme, "initialise"))
            stack.enter_context(patch.object(dashboard.time, "monotonic", side_effect=lambda: clock[0]))
            stack.enter_context(patch.object(dashboard, "initialise_state", return_value=state))
            stack.enter_context(patch.object(dashboard, "FastSampler", return_value=Mock(sample=Mock(return_value=dashboard.Metrics()))))
            errors = []
            stack.enter_context(patch.object(dashboard, "draw_dashboard", side_effect=lambda screen, state, *args: errors.append(state.hardware.error)))
            stack.enter_context(patch.object(dashboard, "run_all_probes", return_value=None))
            stack.enter_context(patch.object(dashboard, "fetch_vms", return_value=([], "")))
            stack.enter_context(patch.object(dashboard.shutil, "which", return_value="/test/zpool"))
            stack.enter_context(patch.object(dashboard.concurrent.futures, "ThreadPoolExecutor", ImmediateExecutor))
            storage = stack.enter_context(patch.object(dashboard, "_storage_entries", return_value=[]))
            smart = stack.enter_context(patch.object(dashboard, "_local_disks", side_effect=[RuntimeError("sensor failed"), [], []]))
            zfs = stack.enter_context(patch.object(dashboard, "_zfs_pools", return_value=[]))
            cpu = stack.enter_context(patch.object(dashboard, "_cpu_temperature", return_value=42.0))
            with self.assertRaises(KeyboardInterrupt):
                dashboard.curses_main(screen, config)
        self.assertEqual([storage.call_count, smart.call_count, zfs.call_count, cpu.call_count], [5, 3, 3, 2])
        self.assertIn("internal failure while reading storage", errors)
        self.assertEqual(state.hardware.error, "storage data unavailable")
        self.assertEqual(state.hardware.cpu_temperature, 42.0)

    def test_slow_smart_does_not_overlap_or_block_other_jobs(self):
        clock = [0]
        screen = Mock()
        screen.getmaxyx.return_value = (25, 80)
        def getch():
            clock[0] += 1
            if clock[0] > 6:
                raise KeyboardInterrupt
            return -1
        screen.getch.side_effect = getch
        state = dashboard.DashboardState("test", "", "", "", 1000)
        state.hardware.disks = ["previous"]
        pending = concurrent.futures.Future()
        class SlowExecutor(ImmediateExecutor):
            def submit(self, fn, *args):
                if fn is smart:
                    smart()
                    return pending
                return super().submit(fn, *args)
        config = dict(dashboard.DEFAULTS, HARDWARE_INTERVAL="2")
        with ExitStack() as stack:
            for name in ("curs_set", "set_escdelay"):
                stack.enter_context(patch.object(dashboard.curses, name))
            stack.enter_context(patch.object(dashboard.Theme, "initialise"))
            stack.enter_context(patch.object(dashboard.time, "monotonic", side_effect=lambda: clock[0]))
            stack.enter_context(patch.object(dashboard, "initialise_state", return_value=state))
            stack.enter_context(patch.object(dashboard, "FastSampler", return_value=Mock(sample=Mock(return_value=dashboard.Metrics()))))
            stack.enter_context(patch.object(dashboard, "draw_dashboard"))
            stack.enter_context(patch.object(dashboard, "run_all_probes", return_value=None))
            stack.enter_context(patch.object(dashboard, "fetch_vms", return_value=([], "")))
            stack.enter_context(patch.object(dashboard.shutil, "which", return_value="/test/zpool"))
            stack.enter_context(patch.object(dashboard.concurrent.futures, "ThreadPoolExecutor", SlowExecutor))
            storage = stack.enter_context(patch.object(dashboard, "_storage_entries", return_value=[]))
            smart = stack.enter_context(patch.object(dashboard, "_local_disks", return_value=[]))
            zfs = stack.enter_context(patch.object(dashboard, "_zfs_pools", return_value=[]))
            cpu = stack.enter_context(patch.object(dashboard, "_cpu_temperature", return_value=42.0))
            with self.assertRaises(KeyboardInterrupt):
                dashboard.curses_main(screen, config)
        self.assertEqual(smart.call_count, 1)
        self.assertEqual([storage.call_count, zfs.call_count, cpu.call_count], [3, 3, 3])
        self.assertEqual(state.hardware.disks, ["previous"])
        self.assertEqual(state.hardware.cpu_temperature, 42.0)

    def test_check_still_collects_all_hardware_once(self):
        with ExitStack() as stack:
            storage = stack.enter_context(patch.object(dashboard, "_storage_entries", return_value=[]))
            smart = stack.enter_context(patch.object(dashboard, "_local_disks", return_value=[]))
            zfs = stack.enter_context(patch.object(dashboard, "_zfs_pools", return_value=[]))
            cpu = stack.enter_context(patch.object(dashboard, "_cpu_temperature", return_value=42.0))
            stack.enter_context(patch.object(dashboard.shutil, "which", return_value="/test/zpool"))
            stack.enter_context(patch.object(dashboard, "initialise_state", return_value=dashboard.DashboardState("test", "", "", "", 1000)))
            stack.enter_context(patch.object(dashboard, "FastSampler", return_value=Mock(sample=Mock(return_value=dashboard.Metrics()))))
            stack.enter_context(patch.object(dashboard.time, "sleep"))
            bundle = Mock(probes={}, network=Mock(gateway="", uplink_interface="", link_mbps=1000))
            stack.enter_context(patch.object(dashboard, "run_all_probes", return_value=bundle))
            stack.enter_context(patch.object(dashboard, "fetch_vms", return_value=([], "")))
            stack.enter_context(patch("builtins.print"))
            self.assertEqual(dashboard.run_check(dashboard.DEFAULTS), 0)
        for collector in (storage, smart, zfs, cpu):
            collector.assert_called_once_with()

    def test_real_executor_retires_workers_before_patches_unwind(self):
        # Hold a real ZFS worker inside the dynamically resolved lambda until
        # the fixture drains it. Exercise both the normal and failure paths.
        real_executor = concurrent.futures.ThreadPoolExecutor
        for fail in (False, True):
            with self.subTest(injected_failure=fail):
                entered, release, finished = threading.Event(), threading.Event(), threading.Event()
                executors, observed = [], []

                class DelayedExecutor:
                    def __init__(self, **kwargs):
                        self.executor = real_executor(**kwargs)
                        executors.append(self.executor)

                    def submit(self, fn, *args):
                        if getattr(fn, "__name__", "") == "<lambda>":
                            def delayed():
                                entered.set()
                                try:
                                    if not release.wait(5):
                                        raise RuntimeError("fixture did not release ZFS worker")
                                    observed.append((isinstance(dashboard._zfs_pools, Mock),
                                                     dashboard.shutil.which("zpool")))
                                    return fn(*args)
                                finally:
                                    finished.set()
                            future = self.executor.submit(delayed)
                            if not entered.wait(2):
                                raise RuntimeError("ZFS worker did not start")
                            return future
                        return self.executor.submit(fn, *args)

                    def shutdown(self, **kwargs):
                        if kwargs.get("wait"):
                            release.set()
                        self.executor.shutdown(**kwargs)

                case = HardwareIntervalsTests("test_real_executor_runs_other_sensors_during_slow_smart")
                result = unittest.TestResult()
                try:
                    with ExitStack() as stack:
                        stack.enter_context(patch.object(dashboard.concurrent.futures, "ThreadPoolExecutor", DelayedExecutor))
                        if fail:
                            stack.enter_context(patch.object(case, "assertTrue", side_effect=AssertionError("injected failure")))
                        case.run(result)
                    self.assertTrue(entered.is_set())
                    self.assertTrue(finished.is_set(), "worker survived test fixture teardown")
                    self.assertEqual(observed, [(True, "/test/zpool")])
                    self.assertTrue(all(not thread.is_alive() for executor in executors for thread in executor._threads))
                    if fail:
                        self.assertEqual(len(result.failures), 1)
                        self.assertIn("injected failure", result.failures[0][1])
                        self.assertFalse(result.errors)
                    else:
                        self.assertTrue(result.wasSuccessful(), (result.errors, result.failures))
                finally:
                    # Also keep the RED/control cleanup safe if the fixture is broken.
                    with patch.object(dashboard.shutil, "which", return_value="/test/zpool"), \
                         patch.object(dashboard, "_zfs_pools", return_value=[]):
                        release.set()
                        for executor in executors:
                            executor.shutdown(wait=True, cancel_futures=True)

    def test_real_executor_runs_other_sensors_during_slow_smart(self):
        started, release, cpu_ran = threading.Event(), threading.Event(), threading.Event()
        clock = [0]
        calls = []
        def slow_smart():
            calls.append("smart")
            started.set()
            release.wait(5)
            return []
        def cpu_sensor():
            cpu_ran.set()
            return 48.0
        screen = Mock()
        screen.getmaxyx.return_value = (25, 80)
        def getch():
            clock[0] += 1
            if clock[0] == 2:
                self.assertTrue(started.wait(2), "SMART did not start")
                self.assertTrue(cpu_ran.wait(2), "CPU sensor was blocked by SMART")
            if clock[0] > 4:
                raise KeyboardInterrupt
            return -1
        screen.getch.side_effect = getch
        state = dashboard.DashboardState("test", "", "", "", 1000)
        with ExitStack() as stack:
            for name in ("curs_set", "set_escdelay"):
                stack.enter_context(patch.object(dashboard.curses, name))
            stack.enter_context(patch.object(dashboard.Theme, "initialise"))
            stack.enter_context(patch.object(dashboard.time, "monotonic", side_effect=lambda: clock[0]))
            stack.enter_context(patch.object(dashboard, "initialise_state", return_value=state))
            stack.enter_context(patch.object(dashboard, "FastSampler", return_value=Mock(sample=Mock(return_value=dashboard.Metrics()))))
            stack.enter_context(patch.object(dashboard, "draw_dashboard"))
            stack.enter_context(patch.object(dashboard, "run_all_probes", return_value=None))
            stack.enter_context(patch.object(dashboard, "fetch_vms", return_value=([], "")))
            stack.enter_context(patch.object(dashboard, "_storage_entries", return_value=[]))
            stack.enter_context(patch.object(dashboard, "_local_disks", side_effect=slow_smart))
            stack.enter_context(patch.object(dashboard, "_zfs_pools", return_value=[]))
            stack.enter_context(patch.object(dashboard, "_cpu_temperature", side_effect=cpu_sensor))
            stack.enter_context(patch.object(dashboard.shutil, "which", return_value="/test/zpool"))
            executor = dashboard.concurrent.futures.ThreadPoolExecutor(max_workers=6)
            stack.enter_context(patch.object(dashboard.concurrent.futures, "ThreadPoolExecutor", return_value=executor))
            def retire_workers():
                release.set()
                executor.shutdown(wait=True, cancel_futures=True)
            # Run before any mocks unwind, even if curses_main or an assertion fails.
            stack.callback(retire_workers)
            with self.assertRaises(KeyboardInterrupt):
                dashboard.curses_main(screen, dict(dashboard.DEFAULTS, HARDWARE_INTERVAL="1"))
        self.assertEqual(calls, ["smart"])
        self.assertEqual(state.hardware.cpu_temperature, 48.0)


if __name__ == "__main__":
    unittest.main()
