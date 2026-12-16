"""A real private process under bounded grants, with no external service."""
from pathlib import Path
import os
from tempfile import TemporaryDirectory
import unittest

from controller import _stage, _RUNTIME
from ledger import digest
from offline_process import Channel, Meter
from test_agent_session import request


class ProcessTests(unittest.TestCase):
    def test_all_routes_communicate_and_reap(self):
        for route in ("runtime", "raw", "tools"):
            with self.subTest(route=route), TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                names = ["agent_worker.py", "agent_session.py", "agent_workbench.py",
                         "agent_double.py", "ledger.py"]
                if route != "raw":
                    names.extend(["synthetic_sky.py", "tool_registry.py"])
                if route == "runtime":
                    names.extend(_RUNTIME + ("sky_task.py",))
                _stage(root, {path: Path(__file__).parent.joinpath(path).read_bytes()
                              for path in names})
                trial = request(route, -4)
                meter = Meter(dict(tokens=64, cpu_seconds=30, wall_seconds=60, memory_bytes=2**30,
                                   data_bytes=2**20, gpu_seconds=0, cost=20))
                channel = Channel(root, trial, 0, meter)
                process = channel.process
                try:
                    n = 0
                    while "kind" in channel.intent:
                        channel.grant(digest(n))
                        n += 1
                    self.assertEqual(n, 16)
                    self.assertEqual(channel.intent["status"], "ok")
                    channel.close(complete=True)
                finally:
                    channel.close()
                self.assertGreater(meter.peak, 0)
                self.assertGreater(meter.completed, 0)
                self.assertEqual(process.returncode, 0)
                self.assertTrue(process.stdin.closed and process.stdout.closed)
                with self.assertRaises(ChildProcessError):
                    os.waitpid(process.pid, os.WNOHANG)
