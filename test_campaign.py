"""Offline campaign freeze, checked against actual local source and synthetic bytes."""
from copy import deepcopy
from importlib.util import find_spec
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import campaign
from fixture_tools import SyntheticTools
from ledger import digest
from test_preflight import fixture
from tool_registry import IntegerArgument, Operation


class CampaignTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = Path(temp.name).resolve()
        self.raw = dict(samples=[3, 4], controls=[-1, 0])
        self.tools = SyntheticTools(self.raw)
        self.settings = fixture()["model"]
        self.limits = dict(tokens=64, wall_seconds=30, cpu_seconds=10,
                           gpu_seconds=0, cost=0, data_bytes=4096, memory_bytes=2**20)
        source = Path(__file__).with_name("fixture_tools.py").read_bytes()
        self.artifacts = {
            "brief": b"Sum one pair.", "raw_inputs": json.dumps(
                self.raw, sort_keys=True, separators=(",", ":")).encode(),
            "task": b"paired-arithmetic.v1", "image": b"invented-base-image",
            "tools": source, "domain": source, "evaluator": Path(
                __file__).with_name("evaluator.py").read_bytes(),
            "rules": b"paired sum must match", "labels": b"hidden",
            "harness": Path(__file__).with_name("harness").joinpath("runtime.py").read_bytes(),
            "provider": Path(__file__).with_name("mock_provider.py").read_bytes(),
            "schema": b"paired arithmetic", "device": b"cpu-only",
            "storage": b"private", "network": b"denied",
        }
        with patch("benchmark.preview", side_effect=AssertionError):
            self.spec = self.build()
        self.pin = digest(self.spec)
        self.probes = campaign.synthetic_evidence(self.spec, self.parent)
        self.anchor = digest(self.probes)

    def build(self, nonce=digest("cycle")):
        return campaign.build_campaign(81, self.limits, self.settings, self.artifacts,
                                       self.tools, self.tools.domain,
                                       harness_commit="d" * 40, nonce=nonce)

    def validate(self):
        return campaign.validate_campaign(
            self.spec, self.pin, self.artifacts, self.tools, self.tools.domain,
            self.probes, self.anchor, parent=self.parent)

    def test_balanced_and_immutable(self):
        with patch("benchmark.preview", side_effect=AssertionError):
            frozen = self.validate()
        self.assertEqual(frozen.sha256, self.pin)
        self.assertFalse(frozen.live_ready)
        self.assertEqual(frozen.limits, self.limits)
        self.assertEqual(frozen.settings, self.settings)
        slots = frozen.assignments
        self.assertEqual(len(slots), 18)
        self.assertEqual(len({r["workspace"] for r in slots}), 18)
        self.assertEqual(len({tuple(r["arm"] for r in slots if r["block"] == i)
                              for i in range(6)}), 6)
        self.assertFalse({r["workspace"] for r in slots} &
                         {r["workspace"] for r in self.build(digest("new"))["assignments"]})
        slots[0]["tools"] = None
        self.spec["seed"] += 1
        self.settings["sampling"]["top_p"] = 0.1
        self.assertEqual(digest(frozen.manifest), self.pin)
        self.assertEqual(frozen.settings["sampling"]["top_p"], 1.0)
        with self.assertRaises((AttributeError, TypeError)):
            frozen.sha256 = digest("replaced")

    def test_drift_of_each_artifact_including_tool_evaluator_and_image(self):
        for name, value in list(self.artifacts.items()):
            for change in (b"", value + b".", None):
                with self.subTest(name=name, change=type(change)), self.assertRaises(ValueError):
                    self.artifacts[name] = change
                    self.validate()
                self.artifacts[name] = value
        self.artifacts["tools"] = b"wrong tool bytes"
        with self.assertRaises(ValueError):
            self.build()

    def test_registry_input_and_actual_code_binding(self):
        self.tools = SyntheticTools(dict(samples=[1, 2], controls=[-1, 0]))
        with self.assertRaises(ValueError):
            self.build()
        self.tools = SyntheticTools(self.raw)
        with patch.object(self.tools, "validate", return_value=None):
            with self.assertRaises(ValueError):
                self.validate()

    def test_active_registry_bounds_and_execution_cannot_hide_behind_static_pins(self):
        op = self.tools._operations["pair_sum.v1"]
        widened = Operation(op.name, (IntegerArgument("index", 0, 4096),), op.handler)
        with patch.object(self.tools, "_operations", {op.name: widened}):
            with self.assertRaises(ValueError):
                self.validate()
        with patch.object(self.tools, "execute", return_value={"value": 777}):
            with self.assertRaises(ValueError):
                self.validate()
        foreign = SyntheticTools(dict(samples=[9, 9], controls=[0, 0]))
        with patch.object(self.tools, "_operations", foreign._operations):
            with self.assertRaises(ValueError):
                self.validate()

    @unittest.skipUnless(find_spec("astropy"), "optional Astropy unavailable")
    def test_exposure_manifest_is_bound_to_actual_tool_closure(self):
        from dataclasses import replace
        from mission_domain import MissionDomain
        from mission_fixture import invented_inputs
        from mission_tools import mission_tools

        inputs = invented_inputs(101)
        domain = MissionDomain()
        tools = mission_tools(inputs, inputs.sha256)
        self.artifacts.update(
            raw_inputs=json.dumps(inputs.manifest, sort_keys=True, separators=(",", ":")).encode(),
            domain=Path(__file__).with_name("mission_domain.py").read_bytes(),
            tools=Path(__file__).with_name("mission_tools.py").read_bytes())

        def build():
            return campaign.build_campaign(
                81, self.limits, self.settings, self.artifacts, tools, domain,
                harness_commit="d" * 40, nonce=digest("exposures"))

        self.assertEqual(build()["artifacts"]["raw_inputs"], inputs.sha256)
        alternate = replace(inputs, solution="foreign")
        swapped = mission_tools(alternate, alternate.sha256)
        with patch.object(tools, "_operations", swapped._operations):
            with self.assertRaises(ValueError):
                build()

    def test_rejects_missing_limits_bad_settings_and_fallback(self):
        for group in (self.settings, self.limits):
            for name in list(group):
                value = group.pop(name)
                with self.subTest(name=name), self.assertRaises(ValueError):
                    self.build()
                group[name] = value
        for name, value in (("revision", "gpt-6.3-astra"), ("provider", "other"),
                            ("fallback", True), ("context_window", False)):
            original = self.settings[name]
            self.settings[name] = value
            with self.assertRaises(ValueError):
                self.build()
            self.settings[name] = original

    def test_independent_anchors_and_recommitted_schedule(self):
        self.pin = digest("other")
        with self.assertRaises(ValueError):
            self.validate()
        self.pin = digest(self.spec)
        self.anchor = digest("other")
        with self.assertRaises(ValueError):
            self.validate()
        self.anchor = digest(self.probes)
        self.spec["assignments"].reverse()
        self.pin = digest(self.spec)
        with self.assertRaises(ValueError):
            self.validate()

    def test_bad_or_missing_evidence_even_if_recommitted(self):
        key, other, *_ = self.probes["slots"]
        original = deepcopy(self.probes)
        for replacement in ({}, self.probes["slots"][other], True):
            self.probes["slots"][key] = replacement
            self.anchor = digest(self.probes)
            with self.assertRaises(ValueError):
                self.validate()
        self.probes = original
        del self.probes["slots"][key]
        self.anchor = digest(self.probes)
        with self.assertRaises(ValueError):
            self.validate()

    def test_rejects_stale_state_and_filesystem_aliases(self):
        first, second, *_ = self.spec["assignments"]
        cache = self.parent / first["workspace"] / "cache"
        marker = cache / "old"
        marker.touch()
        with self.assertRaises(ValueError):
            self.validate()
        marker.unlink()
        cache.rmdir()
        cache.symlink_to(self.parent / second["workspace"] / "cache")
        with self.assertRaises(ValueError):
            self.validate()
        with self.assertRaises(ValueError):
            campaign.synthetic_evidence(self.spec, self.parent)
