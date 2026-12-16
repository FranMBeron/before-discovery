"""Optional, exhaustive offline interruption matrix for the generated C session."""
from collections import Counter
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_audit import assess
from agent_control import Trial
from dispatch_ledger import DispatchLedger
from ledger import digest
from offline_campaign import Fixture, _validate_row
from offline_process import Channel


BOUNDARIES = ("prepared", "claimed", "lost", "recorded", "settled")


def check(seed, position, boundary):
    """Exercise the actual worker and disk ledger. Return independent dispatch counts."""
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        fixture = Fixture(seed, 4 if seed % 2 else -4, secrets.token_hex(32))
        _, evidence, _ = fixture.prepare(root)
        job = next(j for j in fixture.spec["assignments"] if j["arm"] == "C")
        slot = job["workspace"]
        evidence = evidence["slots"][slot]
        request = fixture.request(job, evidence)
        trial = Trial(job, request, fixture.image, evidence, root / "slots" / slot,
                      root / "book", fault=boundary, position=position)
        calls = Counter()
        grant = Channel.grant

        def counted(channel, key, **kwargs):
            if kwargs.get("mode") != "restore":
                calls[key] += 1
            return grant(channel, key, **kwargs)

        with patch.object(Channel, "grant", counted):
            row = trial.run()
        _validate_row(fixture, job, evidence, row, 0)
        score = assess(request, row, True)
        interrupted = boundary in ("claimed", "lost")
        expected = position - int(boundary == "claimed") if interrupted else 16
        if len(calls) != expected or sum(calls.values()) != expected:
            raise AssertionError((seed, position, boundary, len(calls), expected, row["status"], row["terminal_cause"]))
        if (score["success"] == interrupted or row["generation"] != 1
                or row["status"] != ("interrupted" if interrupted else "ok")):
            raise AssertionError("incorrect interruption disposition")
        ledger = DispatchLedger(*trial.args, resume=True)
        if interrupted:
            if ledger.pending is None or ledger.claim(ledger.pending["action"]):
                raise AssertionError("unknown work could be repeated")
        elif ledger.pending or score["observation"]["metrics"]["tokens"] != 12:
            raise AssertionError("incorrect participant charge")
        before = digest(ledger.records)
        receipts = [r["receipt"] for r in ledger.records if r["receipt"]]
        for _ in range(2):
            ledger = DispatchLedger(*trial.args, resume=True)
            if any(ledger.settle(r) for r in receipts) or digest(ledger.records) != before:
                raise AssertionError("double settlement or changed state")
        return len(calls), len(receipts)


def matrix(seed):
    counts = [check(seed, i, boundary) for i in range(1, 17) for boundary in BOUNDARIES]
    return dict(seed=seed, interrupted_trials=len(counts), dispatches=sum(n for n, _ in counts),
                receipt_redeliveries=2*sum(n for _, n in counts))
