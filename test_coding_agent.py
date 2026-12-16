"""Common coding surface, independent of participant tool access."""
import json
import unittest

from agent_workbench import Workbench
from agent_double import FixtureProvider
from synthetic_sky import make_scene, sky_tools
from ledger import digest


class CodingTests(unittest.TestCase):
    def setUp(self):
        self.scene = make_scene(77, dx=-4, flux=60.)
        self.base = Workbench(self.scene)
        self.provider = FixtureProvider()

    def propose(self, **context):
        return self.provider.propose(json.dumps(context), 2)[0]

    def test_closed_coding_surface_handles_raw_arrays_without_tools(self):
        write = self.propose(phase="edit")
        self.assertEqual(self.base.run(write), {"program_sha256": digest(write["program"])})
        self.assertEqual(self.base.run({"op": "read"}), write)
        self.assertEqual(self.base.run(self.propose(phase="test")), {"value": 3.})
        tools = sky_tools(self.scene)
        for dx in (0, 2, -2, -4):
            program = self.provider.raw_program(dx)
            result = self.base.run(program)
            independent = tools.execute("stack.v1", dict(dx=dx, dy=0, input_sha256=digest(self.scene)))
            for key in ("flux", "uncertainty"):
                self.assertAlmostEqual(result[key], independent[key])
            self.assertEqual(result["unit"], "adu")

    def test_malformed_programs_have_no_side_effects(self):
        for bad in ({"op": "shell"}, {"op": "write", "program": "print(1)"},
                    {"op": "write", "program": ["import", "os"]},
                    {"op": "write", "program": [1] * 100},
                    {"op": "write", "program": [True]},
                    {"op": "write", "program": [float("nan")]},
                    {"op": "read", "path": "../anything"},
                    {"op": "stack.v1"}, {"op": "test", "values": [1., 2.]},
                    dict(self.provider.raw_program(1), boxes=[[-1, 0, 0, 0]] * 5)):
            with self.assertRaises(ValueError):
                self.base.run(bad)
        with self.assertRaises(ValueError):
            self.base.run({"op": "read"})

    def test_provider_follows_evidence_without_access_to_truth(self):
        for side in (1, -1):
            samples = [{"dx": dx, "snr": 10 if dx == 2 * side else 0} for dx in (0, 2, -2)]
            reply = self.propose(phase="plan", samples=samples, input_sha256=digest(self.scene),
                                 tools=True)
            self.assertEqual(reply["arguments"]["dx"], side * 4)
            self.assertEqual(reply["stop"], "always")
