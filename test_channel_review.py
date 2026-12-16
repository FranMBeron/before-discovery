"""Independent hostile checks for bounded worker traffic and admission."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from controller import _stage
from dispatch_ledger import LimitError
from ledger import digest
from offline_process import Channel, MAX_PACKET, Meter, encode
from test_agent_session import request


class ChannelReviewTests(unittest.TestCase):
    def setUp(self):
        self.trial = request("raw", 4)
        self.opening = dict(intent={"kind": "provider", "payload": {}}, cpu=0.001, peak=1024)
        self.limits = dict(tokens=64, cost=20, cpu_seconds=30, wall_seconds=60,
                           gpu_seconds=0, memory_bytes=2**30, data_bytes=2**20)

    def launch(self, packet, after="", **limits):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        # A disposable worker announces an initial intent and waits for one grant.
        source = ("import sys\n"
                  f"print({encode(packet).decode()!r}, flush=True)\n"
                  "grant = sys.stdin.buffer.readline()\n" + after)
        _stage(root, {"agent_worker.py": source.encode()})
        meter = Meter({**self.limits, **limits})
        channel = Channel(root, self.trial, 0, meter)
        self.addCleanup(channel.close)
        return channel

    def test_initial_packet_must_respect_measured_memory_cpu_and_data(self):
        for limits in (dict(memory_bytes=1), dict(data_bytes=len(encode(self.trial)) + 1),
                       dict(cpu_seconds=0.1)):
            with self.subTest(limits=limits), self.assertRaises(LimitError):
                self.launch(dict(self.opening, cpu=0.5), **limits)

    def test_opening_packet_rejects_additional_fields_and_missing_intent(self):
        for packet in (dict(self.opening, unsolicited=True), dict(self.opening, intent=None),
                       {k: v for k, v in self.opening.items() if k != "intent"}):
            with self.subTest(packet=packet), self.assertRaises(ValueError):
                self.launch(packet)

    def test_known_grant_size_cannot_exceed_remaining_bytes(self):
        used = len(encode(self.trial)) + len(encode(self.opening)) + 1
        channel = self.launch(self.opening, data_bytes=used + 1)
        meter = channel.meter
        self.assertEqual(meter.read + meter.traffic, used)
        with self.assertRaises(LimitError):
            channel.grant(digest("grant"))
        self.assertEqual(meter.read + meter.traffic, used)

    def test_duplicate_result_after_terminal_response_is_rejected(self):
        action = digest("terminal")
        end = dict(action=action, status="ok", result={"value": 1},
                   intent={"status": "ok"}, cpu=0.002, peak=1024)
        wire = encode(end).decode()
        after = (f"print({wire!r}, flush=True)\n"
                 "import time\ntime.sleep(.1)\n"
                 f"print({wire!r}, flush=True)\n")
        channel = self.launch(self.opening, after)
        with self.assertRaises(ValueError):
            channel.grant(action)
            channel.close(complete=True)

    def test_over_budget_reply_cannot_be_returned(self):
        action = digest("terminal")
        end = dict(action=action, status="ok", result={"value": 1},
                   intent={"status": "ok"}, cpu=0.002, peak=2**31)
        channel = self.launch(self.opening, f"print({encode(end).decode()!r}, flush=True)\n")
        with self.assertRaises(LimitError):
            channel.grant(action)
        self.assertEqual(channel.meter.peak, end["peak"])

    def test_billing_cursor_tracks_only_measured_deltas(self):
        meter = Meter(self.limits)
        self.assertEqual(meter.billed_seconds, 0)
        projected, _ = meter.reserve("provider")
        self.assertEqual(projected["bytes_transferred"], 2 * MAX_PACKET)
        self.assertEqual(meter.billed_seconds, 0)
        meter.traffic += 72
        delta, first = meter.delta("provider")
        self.assertEqual(delta["bytes_transferred"], 72)
        self.assertEqual(meter.billed_seconds, first)
        meter.traffic += 12
        delta, second = meter.delta("coding")
        self.assertEqual(delta["bytes_transferred"], 12)
        self.assertAlmostEqual(meter.billed_seconds, first + second)
