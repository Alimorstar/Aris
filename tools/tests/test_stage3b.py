"""阶段 3b 自测：运行受理并发边界。"""

import os
import tempfile
import threading
import unittest
from unittest import mock

from aris2.config import Config
from aris2.core import runtime as runtime_module
from aris2.core.runtime import Runtime
from helpers import chain, node, task


class RunAdmissionRaceTest(unittest.TestCase):
    def test_invalid_start_releases_chain_reservation(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        env = mock.patch.dict(os.environ, {"ARIS_DATA_DIR": td.name})
        env.start()
        self.addCleanup(env.stop)
        rt = Runtime(Config.load())
        self.addCleanup(rt.stop)
        rt.save_chain(chain([task("t1", [node("n1")])], id="c1", name="A"))

        with self.assertRaises(runtime_module.CommandError) as caught:
            rt.start_run("c1", start_task="missing")
        self.assertEqual(caught.exception.code, "bad_start")
        self.assertNotIn("c1", rt._runs)

        accepted = rt.start_run("c1")
        thread = rt._runs["c1"].thread
        self.assertEqual(accepted["chain_id"], "c1")
        self.assertIsNotNone(thread)
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertNotIn("c1", rt._runs)

    def test_preflight_reservation_counts_toward_max_parallel(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        env = mock.patch.dict(os.environ, {"ARIS_DATA_DIR": td.name})
        env.start()
        self.addCleanup(env.stop)
        rt = Runtime(Config.load())
        self.addCleanup(rt.stop)
        rt.config.set("general.max_parallel", 1)
        for cid in ("c1", "c2"):
            rt.save_chain(chain([task("t1", [node("n1")])], id=cid, name=cid))

        checked = threading.Event()
        release = threading.Event()
        original_plan = runtime_module.plan_tasks
        errors = []

        def block_first_preflight(*args):
            checked.set()
            if not release.wait(5):
                raise AssertionError("test did not release first preflight")
            return original_plan(*args)

        def first_request():
            try:
                rt.start_run("c1")
            except Exception as exc:
                errors.append(exc)

        first = threading.Thread(target=first_request)
        try:
            with mock.patch.object(runtime_module, "plan_tasks", side_effect=block_first_preflight):
                first.start()
                self.assertTrue(checked.wait(2), "first preflight was not reached")
                with self.assertRaises(runtime_module.CommandError) as caught:
                    rt.start_run("c2")
                self.assertEqual(caught.exception.code, "too_many_running")
                self.assertNotIn("c2", rt._runs)
                release.set()
                first.join(3)
                self.assertFalse(first.is_alive(), "first request did not finish")
        finally:
            release.set()
            if first.is_alive():
                first.join(3)

        self.assertEqual(errors, [])
        self.assertIn("c1", rt._runs)
        handle = rt._runs["c1"]
        self.assertIsNotNone(handle.thread)
        handle.thread.join(3)
        self.assertFalse(handle.thread.is_alive())
        self.assertNotIn("c1", rt._runs)

    def test_thread_start_failure_releases_chain_reservation(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        env = mock.patch.dict(os.environ, {"ARIS_DATA_DIR": td.name})
        env.start()
        self.addCleanup(env.stop)
        rt = Runtime(Config.load())
        self.addCleanup(rt.stop)
        rt.save_chain(chain([task("t1", [node("n1")])], id="c1", name="A"))

        original_start = threading.Thread.start

        def fail_run_thread(thread):
            if thread.name == "aris-run":
                raise RuntimeError("thread start failed")
            return original_start(thread)

        with mock.patch.object(threading.Thread, "start", new=fail_run_thread):
            with self.assertRaisesRegex(RuntimeError, "thread start failed"):
                rt.start_run("c1")
        self.assertNotIn("c1", rt._runs)

        accepted = rt.start_run("c1")
        thread = rt._runs["c1"].thread
        self.assertEqual(accepted["chain_id"], "c1")
        self.assertIsNotNone(thread)
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertNotIn("c1", rt._runs)

    def test_concurrent_same_chain_starts_are_serialized(self):
        """A simultaneous request must not pass preflight before the first reserves."""
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        env = mock.patch.dict(os.environ, {"ARIS_DATA_DIR": td.name})
        env.start()
        self.addCleanup(env.stop)
        rt = Runtime(Config.load())
        self.addCleanup(rt.stop)
        rt.save_chain(chain([task("t1", [node("n1")])], id="c1", name="A"))

        checked = threading.Event()
        release = threading.Event()
        original_plan = runtime_module.plan_tasks
        accepted_threads = []
        errors = []

        def block_first_preflight(*args):
            checked.set()
            if not release.wait(5):
                raise AssertionError("test did not release first preflight")
            return original_plan(*args)

        original_start = threading.Thread.start

        def capture_run_start(thread):
            if thread.name == "aris-run":
                accepted_threads.append(thread)
                return None
            return original_start(thread)

        def request_run():
            try:
                rt.start_run("c1")
            except Exception as exc:
                errors.append(exc)

        first = threading.Thread(target=request_run)
        second = threading.Thread(target=request_run)
        try:
            with mock.patch.object(runtime_module, "plan_tasks", side_effect=block_first_preflight):
                with mock.patch.object(threading.Thread, "start", new=capture_run_start):
                    first.start()
                    self.assertTrue(checked.wait(2), "first preflight was not reached")
                    second.start()
                    second.join(1)
                    release.set()
                    first.join(2)
                    second.join(2)
                    self.assertFalse(first.is_alive(), "first request did not finish")
        finally:
            release.set()
            for thread in (first, second):
                if thread.is_alive():
                    thread.join(2)

        self.assertEqual(len(accepted_threads), 1)
        self.assertEqual(len(errors), 1)
        self.assertEqual(getattr(errors[0], "code", None), "already_running")


if __name__ == "__main__":
    unittest.main()
