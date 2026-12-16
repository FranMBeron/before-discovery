"""Exercise the trusted two-offset script with temporary synthetic inputs only."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness.planning import Policy
from harness.runtime import Runtime
from ledger import digest, file_digest
from mock_provider import ScriptedProvider
from sky_task import SkyDomain
import sky_worker
from synthetic_sky import make_scene, sky_tools
from tool_registry import ToolRegistry


def request(raw, route, tokens=5):
    return dict(task="sky-pair.v1", session="fresh", route=route, brief="Measure the pair.",
                inputs=raw, input_sha256=digest(raw), protocol_sha256=digest("checked"),
                limits={"tokens": tokens})


class SkyWorkerTests(unittest.TestCase):
    def test_two_identical_turns_with_matching_raw_and_tool_measurements(self):
        propose = ScriptedProvider.propose
        calls, operations = [], []

        def provider(obj, prompt, limit):
            reply, used = propose(obj, prompt, limit)
            calls.append((prompt, limit, reply, used))
            return reply, used

        def instrument(raw):
            tools = sky_tools(raw)
            execute = tools.execute

            def tool(name, args):
                operations.append((name, args))
                return execute(name, args)

            tools.execute = tool
            return tools

        for seed, injected in ((7, True), (7, False), (-91, True), (2**31, False)):
            raw = make_scene(seed, flux=60., injected=injected)
            original = digest(raw)
            reference = None
            for route in ("raw", "tools", "runtime"):
                calls.clear()
                operations.clear()
                req = request(raw, route)
                prompt = json.dumps({"brief": req["brief"], "input_sha256": original}, sort_keys=True)
                with self.subTest(seed=seed, injected=injected, route=route), TemporaryDirectory() as tmp:
                    state = Path(tmp) / "state.json"
                    with patch.object(sky_worker, "_STATE", state), \
                         patch.object(ScriptedProvider, "propose", provider), \
                         patch("synthetic_sky.sky_tools", side_effect=instrument):
                        packet = sky_worker.run(req)
                    self.assertEqual(calls, [(prompt, 2, {"dx": dx}, 2) for dx in (6, 0)])
                    expected = [("stack.v1", dict(dx=dx, dy=0, input_sha256=original))
                                for dx in (6, 0)]
                    self.assertEqual(operations, [] if route == "raw" else expected)
                    self.assertEqual(digest(raw), original)
                    self.assertEqual(packet.keys(), {"request_sha256", "simulated_tokens",
                                                     "state_sha256", "measurements", "report"})
                    self.assertEqual(packet["request_sha256"], digest(req))
                    self.assertEqual(packet["simulated_tokens"], 4)
                    verdict = {"value": int(injected), "control": 0}
                    self.assertEqual(packet["report"], dict(verdict, evidence_sha256=digest(verdict)))
                    pair = packet["measurements"]
                    self.assertEqual(len(pair), 2)
                    if route == "raw":
                        reference = pair
                    for result, baseline in zip(pair, reference):
                        self.assertEqual(set(result), {"flux", "uncertainty", "unit"})
                        self.assertEqual(result["unit"], "adu")
                        self.assertGreater(result["uncertainty"], 0.0)
                        for key in ("flux", "uncertainty"):
                            self.assertAlmostEqual(result[key], baseline[key], delta=1e-7)
                    if route == "runtime":
                        self.assertEqual(packet["state_sha256"], file_digest(state))
                        self.check_checkpoint(state, req, pair)
                    else:
                        self.assertFalse(state.exists())
                        self.assertIsNone(packet["state_sha256"])

    def check_checkpoint(self, state, req, pair):
        tools = sky_tools(req["inputs"])
        with patch.object(ScriptedProvider, "propose", side_effect=AssertionError), \
             patch.object(tools, "execute", side_effect=AssertionError):
            runtime = Runtime(state, req["session"], req["protocol_sha256"], tools,
                              5, Policy(2, 4096, 2), domain=SkyDomain(), resume=True)
        self.assertEqual((runtime.status, runtime.steps, runtime.remaining), ("complete", 2, 1))
        self.assertEqual(runtime.result, pair[1])
        records = runtime.records
        self.assertEqual([r["used"] for r in records], [2, 0, 2, 0])
        prior = next(r for r in map(json.loads, records[2]["proposal"]["context"].splitlines())
                     if r["key"] == "tool-0")
        for i, stop in enumerate(("continue", "always")):
            proposal = records[2*i + 1]["proposal"]
            self.assertEqual(proposal["stop"], stop)
            self.assertEqual(proposal["max_tokens"], 1)
            self.assertEqual(proposal["prediction"], {"min_snr": 15.0, "unit": "adu"})
            self.assertEqual(proposal["refs"], [prior["ref"]] if i else [])
            self.assertEqual(records[2*i + 1]["receipt"], {"result": pair[i]})

    def test_signal_in_control_never_short_circuits_the_nominal_measurement(self):
        raw = make_scene(77, dx=6, flux=60., size=25, frames=5)
        reference = sky_tools(raw)
        expected = [reference.execute("stack.v1", dict(dx=dx, dy=0, input_sha256=digest(raw)))
                    for dx in (6, 0)]
        for route in ("raw", "tools", "runtime"):
            with self.subTest(route=route), TemporaryDirectory() as tmp:
                state = Path(tmp) / "state.json"
                req = request(raw, route)
                with patch.object(sky_worker, "_STATE", state):
                    packet = sky_worker.run(req)
                self.assertEqual(packet["simulated_tokens"], 4)
                self.assertEqual(len(packet["measurements"]), 2)
                for result, baseline in zip(packet["measurements"], expected):
                    for field in ("flux", "uncertainty"):
                        self.assertAlmostEqual(result[field], baseline[field], delta=1e-7)
                values = dict(value=0, control=1)
                self.assertEqual(packet["report"], dict(values, evidence_sha256=digest(values)))
                if route == "runtime":
                    self.check_checkpoint(state, req, packet["measurements"])

    def test_raw_uses_supplied_ephemeris_and_masks_without_importing_tools(self):
        raw = make_scene(16, flux=60.)
        # Move each supplied position, retain its observation time and contaminate
        # one registered aperture sample. A must use the metadata and the mask.
        for point in raw["ephemeris"]:
            point["ra_deg"] = raw["wcs"]["ra_deg"]
            point["dec_deg"] = raw["wcs"]["dec_deg"]
        raw["frames"][1]["pixels"][12][12] = 1e10
        raw["frames"][1]["mask"][12][12] = True
        original_import = __import__

        def audited(name, *args, **kwargs):
            if name.split(".")[0] in ("harness", "sky_task", "synthetic_sky", "tool_registry"):
                self.fail("unexpected import by A")
            return original_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=audited):
            baseline = sky_worker.run(request(raw, "raw", tokens=4))
        reference = sky_worker.run(request(raw, "tools", tokens=4))
        for a, b in zip(baseline["measurements"], reference["measurements"]):
            for key in ("flux", "uncertainty"):
                self.assertAlmostEqual(a[key], b[key], delta=1e-7)

    def test_malformed_requests_and_insufficient_tokens_never_call_provider(self):
        raw = make_scene(3)
        labeled = make_scene(3)
        labeled["frames"][1]["truth"] = 1
        bad_mask = make_scene(3)
        bad_mask["frames"][2]["mask"][4][7] = 1
        with patch.object(ScriptedProvider, "propose", side_effect=AssertionError):
            for req in (request(raw, "server"), request(raw, "raw", 3), request(raw, "runtime", 4),
                        request(raw, "tools", True), dict(request(raw, "raw"), task="other"),
                        dict(request(raw, "raw"), input_sha256=digest("stale")),
                        dict(request(raw, "raw"), truth=1), request(labeled, "raw"),
                        request(make_scene(3, size=28), "raw"), request(bad_mask, "raw"),
                        request(dict(raw, truth=True), "raw")):
                with self.subTest(digest=digest(req)), self.assertRaises(ValueError):
                    sky_worker.run(req)

    def test_script_cannot_redirect_the_pair_or_understate_usage(self):
        raw = make_scene(7)
        for output in (({"dx": 0}, 2), ({"dx": 6.0}, 2), ({"dx": 6}, 1), ({"dx": 6}, True)):
            with patch.object(ScriptedProvider, "propose", return_value=output), \
                 patch.object(ToolRegistry, "execute", side_effect=AssertionError), \
                 self.assertRaises(ValueError):
                sky_worker.run(request(raw, "tools"))

    def test_all_routes_reject_the_same_malformed_coordinate_metadata_before_dispatch(self):
        for name, change in (
            ("frame-bool", lambda s: s["frames"][1].update(time_s=True)),
            ("point-bool", lambda s: s["ephemeris"][1].update(time_s=True)),
            ("duplicate", lambda s: [s[k][2].update(time_s=1) for k in ("frames", "ephemeris")]),
            ("time-bounds", lambda s: [s[k][4].update(time_s=10**9+1) for k in ("frames", "ephemeris")]),
            ("origin-ra", lambda s: s["wcs"].update(ra_deg=s["wcs"]["ra_deg"] + 360)),
            ("point-ra", lambda s: s["ephemeris"][0].update(ra_deg=s["ephemeris"][0]["ra_deg"] + 360)),
            ("declination", lambda s: s["ephemeris"][2].update(dec_deg=-90.1)),
            ("scale", lambda s: s["wcs"].update(scale_arcsec=True)),
            ("tiny-scale", lambda s: s["wcs"].update(scale_arcsec=1e-4)),
        ):
            raw = make_scene(7)
            change(raw)
            with patch.object(ScriptedProvider, "propose", side_effect=AssertionError):
                for route in ("raw", "tools", "runtime"):
                    with self.subTest(case=name, route=route), self.assertRaises(ValueError):
                        sky_worker.run(request(raw, route))
