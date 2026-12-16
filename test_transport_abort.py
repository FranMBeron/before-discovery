"""Offline cancellation and receipt tests at the fake CLI process boundary."""
import os
from pathlib import Path
import subprocess
from threading import Event
from time import monotonic
import unittest
from unittest.mock import patch

from codex_transport import CodexError
import test_codex_transport as fixture
from test_transport_receipts import KNOWN, UNKNOWN


class AbortTests(unittest.TestCase):
    def setUp(self):
        self.cli = fixture.TransportTests()
        self.addCleanup(self.cli.doCleanups)
        self.cli.setUp()

    def test_abort_during_schema_write_prevents_process_creation(self):
        self.cli.fake()
        write = Path.write_text
        for reason in ("cancelled", "timeout"):
            cancelled = Event()
            offset = 0

            def interrupt(path, *args, **kwargs):
                nonlocal offset
                size = write(path, *args, **kwargs)
                if path.name == "schema.json":
                    if reason == "cancelled":
                        cancelled.set()
                    else:
                        offset = 20
                return size

            with self.subTest(reason=reason), patch.object(Path, "write_text", interrupt), \
                    patch("planner_transport.time.monotonic", side_effect=lambda: monotonic() + offset), \
                    patch("planner_transport.subprocess.Popen", wraps=subprocess.Popen) as start:
                error = self.cli.failure(cancel=cancelled, timeout=10)
                self.assertIn(reason, str(error))
                self.assertEqual(error.usage, UNKNOWN)
                start.assert_not_called()

    def test_stderr_overflow_after_stdout_eof_preserves_only_unambiguous_usage(self):
        # Synchronize on the parent's observation of EOF, avoiding timing races
        # between reading stdout and the child filling the diagnostic pipe.
        marker = self.cli.root / "stdout-closed"
        read = os.read
        popen = subprocess.Popen
        stdout = None

        def start(*args, **kwargs):
            nonlocal stdout
            child = popen(*args, **kwargs)
            stdout = child.stdout.fileno()
            return child

        def notice_eof(fd, count):
            chunk = read(fd, count)
            if fd == stdout and not chunk:
                marker.touch()
            return chunk

        for copies, expected in ((1, KNOWN), (2, UNKNOWN)):
            stdout = None
            self.cli.fake(fixture.events() * copies, after=f"""
os.close(1)
while not Path({str(marker)!r}).exists():
    time.sleep(.01)
sys.stderr.buffer.write(b'private-diagnostic' * 1024)
sys.stderr.flush()
""")
            with self.subTest(copies=copies), patch("planner_transport.subprocess.Popen", new=start), \
                    patch("planner_transport.os.read", new=notice_eof):
                error = self.cli.failure(max_bytes=2048, timeout=5)
                self.assertIn("output limit", str(error))
                self.assertNotIn("private-diagnostic", repr(vars(error)))
                self.assertEqual(error.usage, expected)
            marker.unlink()

    def test_abort_inside_unsuccessful_schema_validation_preserves_reason_and_usage(self):
        self.cli.fake(fixture.events('{"choice":"outside"}'))
        for reason in ("cancelled", "timeout"):
            cancelled = Event()
            offset = 0
            transport = self.cli.transport(cancel=cancelled, timeout=10)
            validate = transport.matches

            def interrupt(proposal):
                nonlocal offset
                if reason == "cancelled":
                    cancelled.set()
                else:
                    offset = 20
                return validate(proposal)

            transport.matches = interrupt
            with self.subTest(reason=reason), patch("planner_transport.time.monotonic",
                                                     side_effect=lambda: monotonic() + offset):
                with self.assertRaises(CodexError) as caught:
                    transport.request("fixture", 32)
                self.assertEqual(caught.exception.usage, KNOWN)
                self.assertIn(reason, str(caught.exception))
