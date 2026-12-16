"""Independent adversarial review of projection recovery and aggregate limits."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from dispatch_ledger import DispatchLedger, LimitError
from harness.budget import ActionId
from harness.checkpoint import TrialStore
from ledger import digest
from observer import Observer
from test_dispatch_ledger import USAGE, LIMITS


def replace_head(path, old):
    # Leave the completed projection completely intact. Recompute *only*
    # the sidecar hash and present the projection as a crash predecessor.
    head = path.with_name(path.name + ".ledger")
    body = dict(current=old, previous=digest(json.loads(path.read_text())))
    head.write_text(json.dumps(dict(body, sha256=digest(body))))


class DurableReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_forged_sidecar_cannot_erase_an_intact_settled_dispatch(self):
        path = self.root/"dispatch"
        args = (path, "trial", digest("contract"), LIMITS)
        book = DispatchLedger(*args)
        book.reserve("act", "provider", {}, USAGE, 1)
        prepared = json.loads(path.read_text())
        book.claim("act")
        book.settle(book.record("act", {}, USAGE, 1))
        complete = path.read_bytes()
        replace_head(path, prepared)
        with self.assertRaises(ValueError):
            DispatchLedger(*args, resume=True)
        self.assertEqual(path.read_bytes(), complete)

    def test_forged_sidecar_cannot_erase_a_completed_c_action(self):
        path = self.root/"checkpoint"
        args = (path, "trial", digest("contract"), digest("fixture"), 5)
        store = TrialStore.create(*args)
        action = ActionId("trial", "one")
        store.prepare(action, 5, dict(value=1))
        prepared = json.loads(path.read_text())
        store.claim(action)
        store.close(action, 5, dict(result=2))
        complete = path.read_bytes()
        replace_head(path, prepared)
        with self.assertRaises(ValueError):
            TrialStore.resume(*args)
        self.assertEqual(path.read_bytes(), complete)

    def test_small_but_positive_delta_after_ceiling_is_not_free(self):
        for field in ("cpu_seconds", "gpu_seconds", "cost", "wall_seconds"):
            with self.subTest(field=field):
                args = self.root/field, "trial", digest("contract"), LIMITS
                book = DispatchLedger(*args)
                wall = field == "wall_seconds"
                usage = USAGE if wall else dict(USAGE, **{field: LIMITS[field]})
                duration = LIMITS[field] if wall else 1
                self.assertTrue(book.reserve("act", "provider", {}, usage, duration))
                self.assertTrue(book.claim("act"))
                self.assertTrue(book.settle(book.record("act", {}, usage, duration)))
                delta = USAGE if wall else dict(USAGE, **{field: 1e-18})
                with self.assertRaises(LimitError):
                    book.reserve("next", "provider", {}, delta, 1e-18 if wall else 1)
                self.assertIsNone(DispatchLedger(*args, resume=True).pending)

    def test_observer_does_not_approve_absorbed_excess(self):
        for field in ("cpu_seconds", "gpu_seconds", "cost"):
            with self.subTest(field=field):
                observer = Observer(LIMITS)
                observer.record("provider", 1, usage=dict(USAGE, **{field: LIMITS[field]}))
                observer.record("retry", 2, usage=dict(USAGE, **{field: 1e-18}))
                observer.record("finish", 3)
                self.assertIn(field, observer.summary()["exceeded"])

    def test_excess_receipt_does_not_poison_durable_recovery(self):
        args = self.root/"dispatch", "trial", digest("contract"), dict(LIMITS, cost=1.7e308)
        book = DispatchLedger(*args)
        usage = dict(USAGE, cost=1e308)
        book.reserve("one", "provider", {}, usage, 1)
        book.claim("one")
        book.settle(book.record("one", {}, usage, 1))
        book.reserve("two", "provider", {}, USAGE, 1)
        book.claim("two")
        try:
            receipt = book.record("two", {}, usage, 1)
        except ValueError:
            pass  # A refused observation must still leave the claim pending.
        else:
            self.assertFalse(book.settle(receipt))
        recovered = DispatchLedger(*args, resume=True)
        self.assertEqual(recovered.pending["action"], "two")
        self.assertFalse(recovered.claim("two"))
        self.assertIsNotNone(recovered.summary("ok")["failure_reason"])
