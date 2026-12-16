"""Invented declarations only. No paths in these fixtures are opened."""
import copy
import unittest
from unittest.mock import patch

from benchmark import preview
from ledger import digest
from preflight import validate_freeze


def fixture():
    plan = preview(seed=7)
    isolation = {}
    for job in plan["assignments"]:
        key = job["workspace"]
        root = "/invented/" + key
        isolation[key] = {
            "root": root, "home": root + "/home", "scratch": root + "/scratch",
            "cache": root + "/cache", "conversation": "session-" + key,
            "verified": {
                "clean_workspace": True, "fresh_session": True, "cold_cache": True,
                "private_state": True, "process_isolated": True, "filesystem_isolated": True,
                "read_only_inputs": True, "history_excluded": True, "checkout_excluded": True,
                "labels_hidden": True, "capabilities_enforced": True, "limits_enforced": True,
            },
        }
    return {
        "schema": 1, "plan": plan, "repetitions": 6,
        "inputs": {
            "brief_sha256": digest("brief"), "raw_inputs_sha256": digest("toy data"),
            "task_definitions_sha256": digest("task"), "software_images_sha256": digest("images"),
            "tool_registry_sha256": digest("registry"), "harness_commit": "a" * 40,
            "evaluator_rules_sha256": digest("rules"), "labels_sha256": digest("hidden"),
        },
        "model": {
            "provider": "openai", "revision": "gpt-6.3-astra-2001-01-01",
            "effort": "high", "tier": "standard", "context_window": 8192,
            "sampling": {"temperature": 0, "top_p": 1.0, "seed": None},
            "unobservable": ["seed"], "fallback": False,
        },
        "environment": {
            "server_id": "fixture", "device_allocation_sha256": digest("device"),
            "storage_policy_sha256": digest("storage"), "network_policy_sha256": digest("network"),
            "serial": True, "reset_between_trials": True,
        },
        "isolation": isolation,
    }


class FreezeTests(unittest.TestCase):
    def setUp(self):
        self.spec = fixture()
        self.first, self.second, *_ = self.spec["isolation"]

    def reject(self, path, *values):
        # Recommit each malformed fixture so the schema checks have to detect it.
        for value in values:
            with self.subTest(path=path, value=value):
                spec = copy.deepcopy(self.spec)
                parent = spec
                for key in path[:-1]:
                    parent = parent[key]
                if value is ...:
                    del parent[path[-1]]
                else:
                    parent[path[-1]] = value
                with self.assertRaises(ValueError):
                    validate_freeze(spec, digest(spec))

    def test_validates_without_mutation_or_external_access(self):
        frozen = digest(self.spec)
        with patch("builtins.open", side_effect=AssertionError), \
             patch("pathlib.Path.resolve", side_effect=AssertionError), \
             patch("subprocess.Popen", side_effect=AssertionError), \
             patch("socket.socket", side_effect=AssertionError):
            self.assertIsNone(validate_freeze(self.spec, frozen))
        self.assertEqual(self.spec, fixture())

    def test_external_commitment_catches_otherwise_valid_changes(self):
        frozen = digest(self.spec)
        self.spec["inputs"]["labels_sha256"] = digest("changed")
        for expected in (frozen, None, "", "x" * 64, "0" * 64):
            with self.assertRaises(ValueError):
                validate_freeze(self.spec, expected)
        validate_freeze(self.spec, digest(self.spec))

    def test_requires_complete_inputs_and_one_common_environment(self):
        for field in self.spec:
            self.reject([field], ...)
        for field in self.spec["inputs"]:
            self.reject(["inputs", field], ..., "", "0" * 64, "main")
        for field in self.spec["environment"]:
            self.reject(["environment", field], ..., False, 1)
        self.reject(["schema"], True, 2)
        self.reject(["repetitions"], 5, 6.0, 12)
        self.reject(["launch"], True)
        self.reject(["inputs", "extra"], {})
        self.reject(["environment", "arm_overrides"], {})

    def test_rejects_assignment_or_resource_drift_despite_recommitment(self):
        plan = self.spec["plan"]
        self.reject(["plan", "seed"], plan["seed"] + 1)
        self.reject(["plan", "assignments"], plan["assignments"][1:], tuple(plan["assignments"]))
        self.reject(["plan", "assignments", 0, "tools"], not plan["assignments"][0]["tools"])
        for field in plan["shared"]["limits"]:
            self.reject(["plan", "shared", "limits", field], ..., None, False, -1)

    def test_model_revision_and_settings_must_be_fixed(self):
        for field in self.spec["model"]:
            self.reject(["model", field], ...)
        self.reject(["model", "revision"], "gpt-6.3-astra", "gpt-6.3-astra-latest",
                    "gpt-6.3-astra-2001-02-29", "other-2001-01-01", None)
        self.reject(["model", "provider"], "other")
        self.reject(["model", "fallback"], 0, True, "auto")
        self.reject(["model", "tier"], "auto")
        self.reject(["model", "effort"], "low")
        self.reject(["model", "context_window"], 0, True)
        self.reject(["model", "sampling", "top_p"], ..., 2, "auto", None)
        self.reject(["model", "sampling", "temperature"], -1, True)
        self.reject(["model", "sampling", "seed"], 3, ...)
        self.reject(["model", "unobservable"], [], ["seed", "seed"], ["seed", "revision"])
        self.reject(["model", "overrides"], {})

    def test_every_assignment_needs_complete_isolation(self):
        self.reject(["isolation", self.first], ...)
        self.reject(["isolation", "extra"], {})
        row = self.spec["isolation"][self.second]
        for field in row:
            self.reject(["isolation", self.second, field], ...)
        for flag in row["verified"]:
            self.reject(["isolation", self.second, "verified", flag], ..., False, 1)
        self.reject(["isolation", self.second, "shared_mount"], "/other")

    def test_unobservable_names_cannot_mask_fixed_fields(self):
        for name in ("model.revision", "tokens", "labels_hidden", "limits_enforced",
                     "revisoin", "provider.", "provider.revision", "provider.tokens",
                     "provider.seed", "provider.model.revision", "provider.labels_hidden"):
            self.reject(["model", "unobservable"], ["seed", name])
        model = self.spec["model"]
        model["sampling"]["temperature"] = None
        model["unobservable"] = ["seed", "temperature", "provider.internal_routing"]
        validate_freeze(self.spec, digest(self.spec))

    def test_rejects_aliases_escapes_and_shared_state(self):
        first, second, *_ = self.spec["isolation"].values()
        prefix = ["isolation", self.second]
        self.reject(prefix + ["conversation"], first["conversation"], "")
        self.reject(prefix + ["cache"], first["cache"], second["root"], second["scratch"],
                    second["home"] + "/cache", second["root"] + "/../escape",
                    second["root"] + "//cache", "relative", "/outside")
        for root in (first["root"], first["root"] + "/child", "/invented"):
            replacement = dict(second, root=root, home=root + "/home",
                               scratch=root + "/scratch", cache=root + "/cache")
            self.reject(prefix, replacement)
