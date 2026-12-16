import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bd
from providers import Plan, OpenAIPlanner


class ExperimentTest(unittest.TestCase):
    def test_same_seed(self):
        plan = Plan("median", "control")
        self.assertEqual(bd.experiment(2, plan), bd.experiment(2, plan))

    def test_paired_injections(self):
        for method in ("mean", "median"):
            for seed in (0, 1, 42):
                with self.subTest(method=method, seed=seed):
                    result = bd.experiment(seed, Plan(method, "test"))
                    self.assertEqual(result["kind"], "synthetic-directed")
                    signal = result["injected"]["track_score"]
                    self.assertGreater(signal, result["empty"]["track_score"] + 4)
                    self.assertGreater(signal, abs(result["injected"]["reversed_score"]) + 4)

    def test_bad_geometry(self):
        for track in ([], [(-1, 0)], [(bd.SIZE, 0)]):
            with self.assertRaises(ValueError):
                bd.stack([[1]], track)

    def test_flat_control_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "dispersion"):
            bd.measure([[0] * bd.SIZE**2 for _ in bd.TRACK], Plan("mean", "test"))

    def test_reject_unapproved_plans(self):
        for bad in ("shell", "execute", ""):
            with self.assertRaises(ValueError):
                Plan(bad, "untrusted")

    @patch("providers.subprocess.run")
    def test_codex_contract_offline(self, run):
        def respond(args, **kwargs):
            self.assertIn("read-only", args)
            self.assertEqual(kwargs["input"], bd.BRIEF)
            target = kwargs["cwd"] / args[args.index("-o") + 1]
            target.write_text('{"background":"median","rationale":"robust"}')
        run.side_effect = respond
        self.assertEqual(bd.propose(OpenAIPlanner()), Plan("median", "robust"))
        run.assert_called_once()

    def test_replay_and_tamper(self):
        engine = str(Path(bd.__file__).resolve())
        with tempfile.TemporaryDirectory() as tmp:
            def invoke(*args):
                return subprocess.run([sys.executable, engine, *args], cwd=tmp,
                                      text=True, capture_output=True)
            self.assertEqual(invoke("demo").returncode, 0)
            self.assertNotEqual(invoke("demo").returncode, 0)
            self.assertEqual(invoke("replay").returncode, 0)
            self.assertNotEqual(invoke("replay", "--provider", "openai").returncode, 0)
            path = Path(tmp) / "runs/demo.json"
            data = json.loads(path.read_text())
            data["injected"]["track_score"] = 1000
            path.write_text(json.dumps(data))
            self.assertIn("mismatch", invoke("replay").stderr)


if __name__ == "__main__":
    unittest.main()
