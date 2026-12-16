"""Invented two-document projects and the common offline worker contract."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import project


def edit(offset=10, gain=1, minimum=0, maximum=20):
    return dict(op="edit", files={"calibration.json": dict(offset=offset, gain=gain),
                                  "selection.json": dict(minimum=minimum, maximum=maximum)})


class PrivateProjects(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.parent = Path(directory.name).resolve()
        self.root = self.parent / "slot"
        self.raw = b"invented\0raw"
        self.assertEqual(project.prepare(self.root, self.raw), len(self.raw))
        self.previous = None

    def act(self, decision, **opts):
        before = deepcopy(self.previous)
        expected = project.replay(self.raw, decision, self.previous)
        result = project.perform(self.root, self.raw, decision, self.previous, **opts)
        self.assertEqual(before, self.previous)
        self.assertEqual(result, expected)
        self.previous = json.loads(json.dumps(result))
        project.verify(self.root, self.raw, self.previous)
        return result

    def test_edit_fail_repair_retest_restore_retest_and_payload_accounting(self):
        first = self.act(edit(offset=7, gain=3))
        for filename, fields in first["files"].items():
            self.assertEqual(json.loads((self.root / "v1" / filename).read_bytes()), fields)
        size = sum((self.root / "v1" / filename).stat().st_size for filename in first["files"])
        self.assertEqual(first["data_bytes"], size)
        self.assertIsNone(first["passed"])
        read = self.act(dict(op="read"))
        self.assertEqual(read, dict(first, op="read"))
        failed = self.act(dict(op="test"))
        self.assertIs(failed["passed"], False)
        self.assertEqual(failed["data_bytes"], size + len(self.raw))
        self.assertEqual(failed["diagnostics"], [
            dict(file="calibration.json", field="offset", expected=10, actual=7),
            dict(file="calibration.json", field="gain", expected=1, actual=3)])
        repair = {d["field"]: d["expected"] for d in failed["diagnostics"]}
        revised = self.act(dict(op="edit", files={"calibration.json": repair}))
        self.assertEqual(revised["revision"], 2)
        self.assertEqual(revised["files"]["selection.json"], first["files"]["selection.json"])
        self.assertIs(self.act(dict(op="test"))["passed"], True)
        restored = self.act(dict(op="restore", revision=1))
        self.assertEqual(restored["files"], first["files"])
        self.assertEqual(restored["data_bytes"], size * 2)
        self.assertIsNone(restored["passed"])
        self.assertEqual(len({x["digest"] for x in (first, revised, restored)}), 3)
        self.assertIs(self.act(dict(op="test"))["passed"], False)
        self.assertIsNone(self.act(dict(op="restore", revision=2))["passed"])
        self.assertIs(self.act(dict(op="test"))["passed"], True)

    def test_identical_arm_api_and_fresh_private_artifacts(self):
        receipts = []
        inodes = set()
        for arm in "ABC":
            root = self.parent / arm
            project.prepare(root, self.raw)
            state = project.perform(root, self.raw, edit(minimum=-6, maximum=19))
            receipt = project.perform(root, self.raw, {"op": "test"}, state)
            self.assertEqual([d["field"] for d in receipt["diagnostics"]], ["minimum", "maximum"])
            receipts.append(receipt)
            for path in root.rglob("*"):
                self.assertNotIn(path.stat().st_ino, inodes)
                inodes.add(path.stat().st_ino)
        self.assertEqual(receipts, [receipts[0]] * 3)
        project.perform(self.parent / "A", self.raw, edit(), receipts[0])
        for arm in "BC":
            project.verify(self.parent / arm, self.raw, receipts[0])
            self.assertFalse((self.parent / arm / "v2").exists())

    def test_pure_replay_no_process_no_files_no_aliased_history(self):
        saved = []
        bad = edit(8)
        for decision in (bad, dict(op="test"), edit(), dict(op="test"), dict(op="restore", revision=1)):
            saved.append((deepcopy(decision), self.act(decision)))
        bad["files"].clear()
        summary = project.summary(saved[-1][1])
        self.assertNotIn("history", summary)
        summary["files"].clear()
        self.assertIsNone(project.summary(None))
        self.root.rename(self.parent / "quarantined")
        with patch.object(subprocess, "Popen", side_effect=AssertionError):
            for _ in range(2):
                previous = None
                for decision, receipt in saved:
                    previous = project.replay(self.raw, decision, previous)
                    self.assertEqual(previous, receipt)

    def test_schema_scope_unknown_paths_binary_code_and_invalid_types(self):
        schema = project.schema()
        self.assertEqual(set(schema), {"edit", "test", "read", "restore"})
        schema.clear()
        self.assertIn("edit", project.schema())
        invalid = [None, [], {}, {"op": "test"}, {"op": "read"}, {"op": "shell"},
                   {"op": "test", "script": "exit()"}, {"op": "edit", "files": {}},
                   {"op": "edit", "files": {"calibration.json": dict(offset=0, gain=1)}},
                   dict(edit(), path="raw.fits"), edit(gain=0), edit(gain=1001),
                   edit(minimum=50), edit(maximum=-1001), edit(offset=1.0), edit(offset=True),
                   edit(offset=b"1"), edit(offset="print(0)"), edit(offset=None),
                   *({"op": "restore", "revision": v} for v in (0, -1, 1, True, 1.0, 33, "1"))]
        for path in ("../out", "/tmp/out", "raw.fits", "cache", "selection.json\0", "worker.py"):
            decision = edit()
            decision["files"][path] = {}
            invalid.append(decision)
        with patch.object(subprocess, "Popen") as execute:
            for decision in invalid:
                with self.subTest(decision=decision), self.assertRaises(ValueError):
                    project.perform(self.root, self.raw, decision)
            execute.assert_not_called()
        project.verify(self.root, self.raw)

    def test_fixture_command_is_pinned_and_backend_result_checked(self):
        edited = self.act(edit())
        with patch.object(subprocess, "Popen", wraps=subprocess.Popen) as launch:
            self.act({"op": "test"})
        argv = launch.call_args.args[0]
        options = launch.call_args.kwargs
        root, env = options["cwd"], options["env"]
        self.assertTrue(project.trusted_child(argv[0], argv, root, env))
        self.assertEqual(argv[7], sha256(self.raw).hexdigest())
        self.assertEqual(env, {"HOME": str(self.root / "home"),
                               "TMPDIR": str(self.root / "scratch"),
                               "XDG_CACHE_HOME": str(self.root / "cache")})
        self.assertFalse(options.get("shell"))
        for i in range(len(argv)):
            wrong = argv.copy()
            wrong[i] += "!"
            self.assertFalse(project.trusted_child(argv[0], wrong, root, env))
        self.assertFalse(project.trusted_child("other", argv, root, env))
        self.assertFalse(project.trusted_child(argv[0], argv, root, dict(env, PATH=".")))
        self.assertFalse(project.trusted_child(argv[0], argv, self.parent, env))
        for wrong in (1, None, False):
            backend = Mock()
            backend.check.return_value = wrong
            with self.assertRaises(ValueError):
                project.perform(self.root, self.raw, {"op": "test"}, edited, backend=backend)
            backend.check.assert_called_once()

    def test_unknown_edit_never_retried_and_staging_checked(self):
        first = self.act(edit())
        decision = edit(5)
        with patch.object(os, "rename", side_effect=InterruptedError), self.assertRaises(InterruptedError):
            project.perform(self.root, self.raw, decision, first)
        for _ in range(2):
            project.verify(self.root, self.raw, first, pending=decision)
            with self.assertRaises(ValueError):
                project.verify(self.root, self.raw, first, pending=edit(6))
            with self.assertRaises(ValueError):
                project.perform(self.root, self.raw, decision, first)
        os.rename(self.root / "staging", self.root / "v2")
        project.verify(self.root, self.raw, first, pending=decision)
        with self.assertRaises(ValueError):
            project.verify(self.root, self.raw, first)
        project.verify(self.root, self.raw, project.replay(self.raw, decision, first))

    def test_partial_publication_only_accepts_canonical_prefix(self):
        path = self.root / "staging"
        path.mkdir(mode=0o700)
        first = path / "calibration.json"
        first.write_bytes(b'{"gain":')
        first.chmod(0o400)
        project.verify(self.root, self.raw, pending=edit())
        with self.assertRaises(ValueError):
            project.verify(self.root, self.raw)
        (path / "junk").touch()
        with self.assertRaises(ValueError):
            project.verify(self.root, self.raw, pending=edit())

    def test_reject_swapped_revisions_older_drift_and_forged_receipts(self):
        first = self.act(edit(7))
        second = self.act(edit())
        other = self.parent / "other"
        project.prepare(other, self.raw)
        project.perform(other, self.raw, edit(7))
        with self.assertRaises(FileExistsError):
            project.prepare(self.root, self.raw)
        for wrong in (dict(second, revision=1), dict(second, files=first["files"]),
                      dict(second, passed=True), dict(second, history=[edit(), edit()])):
            with self.assertRaises(ValueError):
                project.verify(self.root, self.raw, wrong)
        with self.assertRaises(ValueError):
            project.replay(self.raw + b"!", dict(op="test"), second)
        (self.root / "v1").rename(self.parent / "old")
        (other / "v1").rename(self.root / "v1")
        with self.assertRaises(ValueError):
            project.verify(self.root, self.raw, second)
        (self.root / "v1").rename(other / "v1")
        (self.parent / "old").rename(self.root / "v1")
        file = self.root / "v1" / "selection.json"
        file.chmod(0o600)
        file.write_bytes(b"{}")
        file.chmod(0o400)
        with patch.object(subprocess, "Popen") as launch, self.assertRaises(ValueError):
            project.perform(self.root, self.raw, dict(op="test"), second)
        launch.assert_not_called()

    def test_links_and_unknown_workspace_contents_rejected_before_dispatch(self):
        edited = self.act(edit())
        file = self.root / "v1" / "selection.json"
        other = self.parent / "outside"
        os.link(file, other)
        with self.assertRaises(ValueError):
            project.perform(self.root, self.raw, edit(), edited)
        file.unlink()
        file.symlink_to(other)
        with self.assertRaises(ValueError):
            project.verify(self.root, self.raw, edited)
        file.unlink()
        other.rename(file)
        project.verify(self.root, self.raw, edited)
        (self.root / "cache" / "old").touch()
        with self.assertRaises(ValueError):
            project.verify(self.root, self.raw, edited)

    def test_bounded_history_and_unknown_revision(self):
        state = project.replay(self.raw, edit())
        with self.assertRaises(ValueError):
            project.replay(self.raw, dict(op="restore", revision=2), state)
        for _ in range(project.MAX_REVISIONS - 1):
            state = project.replay(self.raw, dict(op="restore", revision=1), state)
        with self.assertRaises(ValueError):
            project.replay(self.raw, edit(), state)
        self.assertTrue(project.replay(self.raw, dict(op="test"), state)["passed"])

    def test_verify_rejects_implicit_json_conversions(self):
        altered = dict(self.act(edit()), diagnostics=())
        with self.assertRaises(ValueError):
            project.verify(self.root, self.raw, altered)
        with self.assertRaises(ValueError):
            project.replay(self.raw, dict(op="test"), altered)

    def test_pending_reads_and_tests_require_a_published_revision(self):
        with patch.object(subprocess, "Popen", side_effect=AssertionError):
            for op in ("read", "test"):
                with self.subTest(op=op), self.assertRaises(ValueError):
                    project.verify(self.root, self.raw, pending=dict(op=op))
            edited = self.act(edit())
            for op in ("read", "test"):
                project.verify(self.root, self.raw, edited, pending=dict(op=op))

    def test_cancel_before_write_and_reap_in_flight_child(self):
        with self.assertRaises(InterruptedError):
            project.perform(self.root, self.raw, edit(), cancel=lambda: True)
        project.verify(self.root, self.raw)
        edited = self.act(edit())
        children = []
        spawn = subprocess.Popen

        def start(*args, **kwargs):
            child = spawn(*args, **kwargs)
            children.append(child)
            return child

        with patch.object(subprocess, "Popen", start):
            with self.assertRaises(InterruptedError):
                project.perform(self.root, self.raw, dict(op="test"), edited,
                                cancel=lambda: bool(children))
            with patch.object(project.storage, "_WALL_SECONDS", 0), self.assertRaises(TimeoutError):
                project.perform(self.root, self.raw, dict(op="test"), edited)
        self.assertEqual(len(children), 2)
        self.assertTrue(all(child.returncode is not None for child in children))
        project.verify(self.root, self.raw, edited)
