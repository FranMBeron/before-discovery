"""Rejected scripted turns must not lose or invent a token receipt."""
import unittest
from threading import Event
from unittest.mock import patch
from time import monotonic

from codex_transport import CodexError

import test_codex_transport as fixture


KNOWN = dict(input_tokens=11, output_tokens=4, cached_tokens=5, reasoning_tokens=None)
UNKNOWN = dict.fromkeys(KNOWN)


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.cli = fixture.TransportTests()
        self.addCleanup(self.cli.doCleanups)
        self.cli.setUp()

    def test_one_completed_turn_retains_usage_even_without_a_valid_message(self):
        rows = fixture.events()
        started = dict(type="item.started", item=dict(id="item_0", type="agent_message"))
        for case, stream in (
            ("missing message", rows[:2] + rows[-1:]),
            ("unexpected item", rows[:2] + [started] + rows[2:]),
        ):
            with self.subTest(case=case):
                self.cli.fake(stream)
                self.assertEqual(self.cli.failure().usage, KNOWN)
        self.assertEqual(len(self.cli.trace.read_text().splitlines()), 2)

    def test_invalid_receipts_cannot_supply_usage_for_rejected_turns(self):
        for override in (dict(output_tokens=True), dict(total_tokens=19),
                         dict(cached_input_tokens=12)):
            with self.subTest(override=override):
                rows = fixture.events(usage=dict(fixture.USAGE, **override))
                self.cli.fake(rows[:2] + rows[-1:])
                self.assertEqual(self.cli.failure().usage, UNKNOWN)

    def test_no_receipt_selection_from_partial_or_ambiguous_turns(self):
        rows = fixture.events()
        second = fixture.events(usage=dict(input_tokens=3, output_tokens=1))
        for case, stream in (
            ("missing completion", rows[:-1]),
            ("two threads", rows + second),
            ("two turns", rows + second[1:]),
            ("overlapping starts", rows[:2] + second[1:]),
            ("two completions", rows + second[-1:]),
            ("unfinished second turn", rows + second[1:-1]),
        ):
            with self.subTest(case=case):
                self.cli.fake(stream)
                self.assertEqual(self.cli.failure().usage, UNKNOWN)
        self.cli.fake(rows[:-1], after="""sys.stdout.write('{"type":"turn.completed","usage":')""")
        self.assertEqual(self.cli.failure().usage, UNKNOWN)

    def test_timeout_after_complete_output_retains_one_receipt(self):
        # The fake flushes all four JSONL records before closing both output pipes.
        self.cli.fake(after="os.close(1)\nos.close(2)\ntime.sleep(5)")
        error = self.cli.failure(timeout=1)
        self.assertIn("timeout", str(error))
        self.assertEqual(error.usage, KNOWN)
        self.assertEqual(len(self.cli.trace.read_text().splitlines()), 1)

    def test_validation_cannot_publish_after_cancellation_or_deadline(self):
        self.cli.fake()
        for reason in ("cancelled", "timeout"):
            cancelled = Event()
            transport = self.cli.transport(cancel=cancelled, timeout=10)
            validate = transport.matches
            offset = 0

            def trigger(proposal):
                nonlocal offset
                if reason == "cancelled":
                    cancelled.set()
                else:
                    offset = 20
                return validate(proposal)

            transport.matches = trigger
            with self.subTest(reason=reason), patch("planner_transport.time.monotonic",
                                                    side_effect=lambda: monotonic() + offset):
                with self.assertRaisesRegex(CodexError, reason) as error:
                    transport.request("fixture", 32)
                self.assertEqual(error.exception.usage, KNOWN)

    def test_cancel_after_stdout_eof_retains_only_unambiguous_usage(self):
        marker = self.cli.root / "cancel"

        class Cancelled:
            def is_set(self):
                return marker.exists()

        for usage, expected in ((fixture.USAGE, KNOWN), (None, UNKNOWN),
                                ({"input_tokens": 11}, dict(UNKNOWN, input_tokens=11))):
            self.cli.fake(fixture.events(usage=usage),
                          after=f"os.close(1)\ntime.sleep(.2)\nPath({str(marker)!r}).touch()\ntime.sleep(5)")
            with self.subTest(usage=usage):
                error = self.cli.failure(cancel=Cancelled(), timeout=4)
                self.assertIn("cancelled", str(error))
                self.assertEqual(error.usage, expected)
            marker.unlink()
