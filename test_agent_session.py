from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from agent_session import AgentSession
from ledger import digest
from synthetic_sky import make_scene


def request(route, dx):
    scene = make_scene(42, dx=dx or 0, flux=60., injected=dx is not None)
    return dict(route=route, inputs=scene, input_sha256=digest(scene), session=digest("opaque"),
                brief="Invented task", protocol_sha256=digest("fixture"),
                limits={"tokens": 64, "cpu_seconds": 30})


def drive(session):
    intent = session.start()
    records = []
    while "kind" in intent:
        result = session.execute()
        records.append((intent, result))
        intent = session.apply(result)
    return records, intent


class SessionTests(unittest.TestCase):
    def test_actual_c_context_selects_the_opposite_next_action_and_replays(self):
        for dx in (4, -4, None):
            with self.subTest(side=dx), TemporaryDirectory() as tmp:
                req = request("runtime", dx)
                session = AgentSession(req, Path(tmp)/"state.json")
                history, final = drive(session)
                tools = [step["payload"]["arguments"]["dx"] for step, _ in history if step["kind"] == "tool"]
                self.assertEqual(tools, [0, 2, -2] + ([] if dx is None else [dx]))
                plans = [(step["payload"], r) for step, r in history if step["kind"] == "provider"]
                self.assertIn("context", plans[-1][0]["prompt"])
                self.assertEqual(len(plans[-1][1]["refs"]), 3)
                self.assertEqual(final["status"], "abstention" if dx is None else "ok")
                self.assertEqual(len(session.runtime.records), 7 if dx is None else 8)
                rebuilt = AgentSession(req, Path(tmp)/"rebuilt.json")
                intent = rebuilt.start()
                for step, receipt in history:
                    self.assertEqual(intent, step)
                    intent = rebuilt.apply(receipt)
                self.assertEqual(intent, final)
                self.assertEqual(rebuilt.runtime.records, session.runtime.records)

    def test_shared_edit_test_and_ordinary_coding_route(self):
        for route in ("raw", "tools", "runtime"):
            with self.subTest(route=route), TemporaryDirectory() as tmp:
                session = AgentSession(request(route, -4), Path(tmp)/"state")
                history, final = drive(session)
                self.assertEqual(final["status"], "ok")
                self.assertEqual(final["report"]["value"], 1)
                self.assertEqual(final["report"]["control"], 0)
                self.assertEqual([s["kind"] for s, _ in history[:4]],
                                 ["provider", "coding", "provider", "coding"])
                self.assertEqual((session.tools is not None), route != "raw")
                self.assertEqual((session.runtime is not None), route == "runtime")
                self.assertEqual(sum(s["kind"] == "tool" for s, _ in history),
                                 0 if route == "raw" else 4)
