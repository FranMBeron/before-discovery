from copy import deepcopy
from dataclasses import FrozenInstanceError
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmark import preview
from fixture_tools import SyntheticTools
from isolation import allocate
from ledger import digest


class AllocationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = Path(temp.name) / "empty"
        self.parent.mkdir()
        self.plan = preview(seed=11)
        self.inputs = {"samples": [1, 2, 4], "controls": [0, 1, 0]}
        self.sha = digest(self.inputs)

    def test_private_directories_and_only_assigned_capabilities(self):
        with patch("subprocess.Popen", side_effect=AssertionError), \
             patch("socket.socket", side_effect=AssertionError):
            allocated = allocate(self.plan, self.parent, self.inputs, self.sha)
        jobs = self.plan["assignments"]
        self.assertEqual(list(allocated), [job["workspace"] for job in jobs])
        self.assertEqual(set(self.parent.iterdir()), {a.root for a in allocated.values()})
        seen = set()
        tools = set()
        for job in jobs:
            a = allocated[job["workspace"]]
            self.assertEqual(a.root, self.parent / job["workspace"])
            children = {a.home, a.scratch, a.cache, a.conversation}
            self.assertEqual(set(a.root.iterdir()), children)
            self.assertEqual(len(children), 4)
            for directory in children | {a.root}:
                self.assertTrue(directory.is_dir())
                self.assertFalse(directory.is_symlink())
                self.assertEqual(directory.stat().st_mode & 0o077, 0)
                self.assertNotIn(directory.resolve(), seen)
                seen.add(directory.resolve())
            for directory in children:
                self.assertEqual(list(directory.iterdir()), [])
                (directory / "marker").write_text(job["workspace"])
            self.assertEqual(a.input_sha256, self.sha)
            self.assertEqual(a.inputs, self.inputs)
            self.assertIs(a.harness, job["arm"] == "C")
            if job["arm"] == "A":
                self.assertIsNone(a.tools)
            else:
                self.assertIs(type(a.tools), SyntheticTools)
                self.assertEqual(a.tools.input_sha256, self.sha)
                self.assertNotIn(a.tools, tools)
                tools.add(a.tools)
        self.assertEqual(len(tools), 12)

    def test_input_mutations_do_not_cross_or_change_trials(self):
        allocations = allocate(self.plan, self.parent, self.inputs, self.sha)
        self.inputs["samples"].clear()
        first = next(iter(allocations.values()))
        first.inputs["controls"].append(8)
        with self.assertRaises(FrozenInstanceError):
            first.harness = True
        for a in allocations.values():
            self.assertEqual(digest(a.inputs), self.sha)
            if a.tools:
                args = {"input_sha256": self.sha, "index": 1}
                self.assertEqual(a.tools.execute("pair_sum.v1", args), {"value": 6, "control": 1})

    def test_invalid_plan_or_fixture_leaves_no_partial_allocation(self):
        labeled = dict(self.inputs, labels=[1])
        malformed = dict(self.inputs, controls=[True, 1, 0])
        for data, expected in ((self.inputs, "a" * 64), (self.inputs, None),
                               (labeled, digest(labeled)), (malformed, digest(malformed))):
            with self.subTest(data=data, expected=expected), self.assertRaises(ValueError):
                allocate(self.plan, self.parent, data, expected)
            self.assertEqual(list(self.parent.iterdir()), [])
        for change in ({"workspace": "../escape"}, {"workspace": self.plan["assignments"][0]["workspace"]},
                       {"harness": "yes"}, {"tools": 1}, {"labels": []}):
            altered = deepcopy(self.plan)
            altered["assignments"][-1].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                allocate(altered, self.parent, self.inputs, self.sha)
            self.assertEqual(list(self.parent.iterdir()), [])
            self.assertFalse((self.parent.parent / "escape").exists())

    def test_contamination_collision_and_reuse_are_rejected(self):
        for name in (".history", self.plan["assignments"][-1]["workspace"]):
            marker = self.parent / name
            marker.write_text("existing")
            with self.assertRaises(ValueError):
                allocate(self.plan, self.parent, self.inputs, self.sha)
            self.assertEqual(list(self.parent.iterdir()), [marker])
            self.assertEqual(marker.read_text(), "existing")
            marker.unlink()
        allocate(self.plan, self.parent, self.inputs, self.sha)
        with self.assertRaises(ValueError):
            allocate(self.plan, self.parent, self.inputs, self.sha)

    def test_symlinks_cannot_redirect_writes(self):
        link = self.parent.parent / "link"
        link.symlink_to(self.parent, target_is_directory=True)
        with self.assertRaises(ValueError):
            allocate(self.plan, link, self.inputs, self.sha)
        child = self.parent / "nested"
        child.mkdir()
        with self.assertRaises(ValueError):
            allocate(self.plan, link / "nested", self.inputs, self.sha)
        clean = self.parent.parent / "clean"
        clean.mkdir()
        (clean / self.plan["assignments"][-1]["workspace"]).symlink_to(child)
        with self.assertRaises(ValueError):
            allocate(self.plan, clean, self.inputs, self.sha)
        self.assertEqual(list(child.iterdir()), [])
        self.assertEqual(len(list(clean.iterdir())), 1)
