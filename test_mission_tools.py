"""B/C parity on generated exposures, typed C proposal and recovery."""
from copy import deepcopy
from dataclasses import replace
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness.planning import Policy
from harness.runtime import Runtime
from ledger import digest


def arguments(tools, **overrides):
    base = dict(input_sha256=tools.input_sha256, dx=0, dy=0, day_shift=0, reverse=0, half=0)
    return dict(base, **overrides)


def measure(tools, **overrides):
    return tools.execute("mission_stack.v1", arguments(tools, **overrides))


@unittest.skipUnless(find_spec("astropy"), "optional Astropy unavailable")
class MissionToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from mission_fixture import invented_inputs
        from mission_tools import mission_tools
        cls.inputs = invented_inputs(101)
        cls.b = mission_tools(cls.inputs, cls.inputs.sha256)
        cls.c = mission_tools(cls.inputs, cls.inputs.sha256)

    def test_stateless_b_c_share_registry_measurements_and_bounds(self):
        self.assertEqual(self.b.registry_sha256, self.c.registry_sha256)
        self.assertEqual(self.b.implementation_sha256, self.c.implementation_sha256)
        nominal = measure(self.b)
        self.assertEqual(nominal, measure(self.c))
        self.assertEqual(len(nominal["frames"]), 8)
        self.assertEqual(nominal["frames"][1]["excluded"], "quality")
        self.assertIsNone(nominal["frames"][1]["flux"])
        self.assertAlmostEqual(nominal["flux"], 90, delta=6)
        self.assertGreater(nominal["uncertainty"], 0.)
        for part in (1, 2):
            half = measure(self.b, half=part)
            self.assertEqual(len(half["frames"]), 4)
            self.assertGreater(half["flux"], 70)
        for control in (dict(dx=48), dict(reverse=1), dict(day_shift=-4), dict(day_shift=4)):
            self.assertLess(abs(measure(self.b, **control)["flux"]), 8.)
        for bad in (dict(reverse=True), dict(day_shift=5), dict(dx=49), dict(half=3),
                    dict(input_sha256=digest("other")), dict(injected=True)):
            with self.assertRaises(ValueError):
                measure(self.c, **bad)
        nominal["frames"][0]["weight"] = -10
        self.assertEqual(measure(self.b), measure(self.c))

    def test_larger_synthetic_stack_without_legacy_frame_cap(self):
        from mission_fixture import invented_inputs
        from mission_tools import mission_tools
        x = invented_inputs(202, frames=40)
        with self.assertRaises(ValueError):
            mission_tools(x, self.inputs.sha256)
        large = mission_tools(x, x.sha256)
        row = measure(large)
        self.assertEqual(len(row["frames"]), 40)
        self.assertAlmostEqual(row["flux"], 90., delta=3.)
        self.assertLess(row["uncertainty"], measure(self.c)["uncertainty"])

    def test_masked_missing_coverage_cannot_be_a_measured_zero(self):
        from mission_tools import mission_tools
        x = self.inputs
        frames = tuple(replace(e, mask=bytes([1])*len(e.mask)) for e in x.exposures)
        empty = replace(x, exposures=frames)
        result = measure(mission_tools(empty, empty.sha256))
        self.assertTrue(all(r["excluded"] in ("quality", "masked_aperture") for r in result["frames"]))
        self.assertIsNone(result["flux"])
        self.assertIsNone(result["uncertainty"])
        self.assertIsNone(result["centroid"])

    def test_domain_rejects_mutated_units_and_inconsistent_measurements(self):
        from mission_domain import MissionDomain
        domain = MissionDomain()
        prediction = dict(unit="adu", min_snr=5., min_frames=4)
        for fields in (dict(min_snr=1), dict(unit="mag"), dict(min_frames=0), dict(extra=True)):
            with self.assertRaises(ValueError):
                domain.validate_prediction("mission_stack.v1", dict(prediction, **fields))
        plan = dict(arguments=arguments(self.c), prediction=prediction)
        for change in (lambda r: r.update(unit="mag"), lambda r: r.update(uncertainty=-1.),
                       lambda r: r.update(flux=r["flux"] + 1),
                       lambda r: r["frames"][0].update(weight=0.),
                       lambda r: r["frames"][0].update(excluded="quality"),
                       lambda r: r["stack"][0].__setitem__(0, float("nan"))):
            result = measure(self.c)
            change(result)
            with self.assertRaises(ValueError):
                domain.assess(plan, result)

    def test_c_domain_through_runtime_and_resume_against_b_measurement(self):
        from mission_domain import MissionDomain
        with TemporaryDirectory() as root:
            def open_runtime(resume=False):
                return Runtime(Path(root)/"state.json", "opaque", digest("protocol"), self.c, 20,
                               Policy(2, 4096, 3), domain=MissionDomain(), resume=resume)

            runtime = open_runtime()
            refs = []
            for shift, stop in ((4, "continue"), (0, "match")):
                self.assertTrue(runtime.prepare_next())
                request = runtime.claim_prepared()
                proposal = dict(name="mission_stack.v1", arguments=arguments(self.c, day_shift=shift),
                                prediction=dict(unit="adu", min_snr=5., min_frames=4),
                                refs=deepcopy(refs), max_tokens=1, stop=stop)
                self.assertTrue(runtime.submit(request.action, 2, proposal))
                self.assertTrue(runtime.prepare_next())
                self.assertTrue(runtime.execute_prepared())
                refs = [r["ref"] for r in map(json.loads, runtime.context.splitlines())
                        if r["type"] == "observation"]
                self.assertTrue(refs)
            self.assertEqual(runtime.status, "complete")
            self.assertEqual(runtime.result, measure(self.b))
            with patch.object(self.c, "execute", side_effect=AssertionError):
                resumed = open_runtime(True)
                self.assertEqual(resumed.records, runtime.records)
                self.assertEqual(resumed.remaining, 16)
