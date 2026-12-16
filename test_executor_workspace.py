"""Disposable coding operation and isolation checks for all three arms."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

import executor_workspace as workspace


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = Path(temp.name)
        self.root = self.parent / "slot"
        self.raw = b"generated\x00fixture"
        self.assertEqual(workspace.prepare(self.root, self.raw), len(self.raw))

    def act(self, op, value=0, cancel=None):
        return workspace.perform(self.root, self.raw, dict(op=op, value=value), cancel)

    def test_edit_read_fail_revise_and_pass_in_private_interpreters(self):
        with patch.object(subprocess, "Popen", wraps=subprocess.Popen) as launch:
            for value in (0, 1):
                edited = self.act("edit", value)
                content = (self.root / "policy.json").read_bytes()
                self.assertIs(json.loads(content)["subtract_pedestal"], bool(value))
                self.assertEqual(edited["digest"], sha256(content).hexdigest())
                self.assertEqual(edited["data_bytes"], len(content))
                self.assertEqual(self.act("read"), dict(edited, op="read"))
                self.assertEqual(self.act("test"), dict(
                    edited, op="test", passed=bool(value), raw_sha256=sha256(self.raw).hexdigest(),
                    data_bytes=len(content) + len(self.raw)))
        self.assertEqual(launch.call_count, 2)
        for call in launch.call_args_list:
            args, kwargs = call.args[0], call.kwargs
            self.assertEqual(args[1:6], ["-I", "-B", "-S", "-c", workspace._FIXTURE])
            self.assertFalse(kwargs.get("shell"))
            self.assertEqual(kwargs["cwd"], self.root.resolve())
            self.assertEqual(kwargs["env"], {
                "HOME": str(self.root.resolve() / "home"),
                "TMPDIR": str(self.root.resolve() / "scratch"),
                "XDG_CACHE_HOME": str(self.root.resolve() / "cache")})
        workspace.verify(self.root, self.raw, 1)

    def test_replay_in_fresh_slot_agrees_and_does_not_share_edits(self):
        other = self.parent / "other"
        workspace.prepare(other, self.raw)
        self.act("edit", 1)
        with self.assertRaises(ValueError):
            workspace.perform(other, self.raw, {"op": "read", "value": 0})
        workspace.perform(other, self.raw, {"op": "edit", "value": 1})
        self.assertEqual(self.act("test"), workspace.perform(
            other, self.raw, {"op": "test", "value": 0}))
        workspace.perform(other, self.raw, {"op": "edit", "value": 0})
        workspace.verify(other, self.raw, 0)
        workspace.verify(self.root, self.raw, 1)

    def test_closed_actions_and_validation_before_spawn(self):
        with patch.object(subprocess, "Popen") as launch:
            for proposal in [None, {}, {"op": "read", "value": 0}, {"op": "test", "value": 0},
                             {"op": "edit", "value": 1, "path": "../other"}, {"op": "edit"},
                             {"op": "test", "value": 1}, {"op": "read", "value": 1},
                             {"op": "shell", "value": 0}, {"op": ["edit"], "value": 1},
                             *({"op": "edit", "value": bad} for bad in
                               ("print(1)", False, 1.0, 2, -1, {}, [], None))]:
                with self.subTest(proposal=proposal), self.assertRaises(ValueError):
                    workspace.perform(self.root, self.raw, proposal)
            launch.assert_not_called()
        workspace.verify(self.root, self.raw)

    def test_reject_reuse_aliases_and_extra_files(self):
        with self.assertRaises(FileExistsError):
            workspace.prepare(self.root, self.raw)
        alias = self.parent / "alias"
        alias.symlink_to(self.root)
        with self.assertRaises(ValueError):
            workspace.prepare(alias / "new", self.raw)
        with self.assertRaises(ValueError):
            workspace.verify(alias, self.raw)
        (self.root / "home" / "old").touch()
        with self.assertRaises(ValueError):
            self.act("edit", 1)

    def test_reject_swapped_home_even_if_fresh_and_empty(self):
        other = self.parent / "other"
        workspace.prepare(other, self.raw)
        (self.root / "home").rename(self.parent / "old")
        (other / "home").rename(self.root / "home")
        with self.assertRaises(ValueError):
            workspace.verify(self.root, self.raw)

    def test_raw_drift_or_writable_input_denies_admission(self):
        self.act("edit", 1)
        path = self.root / "raw.fits"
        with patch.object(subprocess, "Popen") as launch:
            with self.assertRaises(ValueError):
                workspace.verify(self.root, self.raw + b"!", 1)
            path.chmod(0o600)
            with self.assertRaises(ValueError):
                self.act("test")
            path.write_bytes(b"!" * len(self.raw))
            path.chmod(0o400)
            with self.assertRaises(ValueError):
                self.act("test")
            launch.assert_not_called()

    def test_policy_alias_or_noncanonical_edit_never_runs(self):
        self.act("edit", 1)
        path = self.root / "policy.json"
        other = self.parent / "outside"
        os.link(path, other)
        with self.assertRaises(ValueError):
            self.act("edit", 0)
        path.unlink()
        path.symlink_to(other)
        with self.assertRaises(ValueError):
            self.act("edit", 0)
        self.assertTrue(json.loads(other.read_bytes())["subtract_pedestal"])
        path.unlink()
        path.write_bytes(b'{"subtract_pedestal":true,"unknown":0}')
        path.chmod(0o600)
        with patch.object(subprocess, "Popen") as launch, self.assertRaises(ValueError):
            self.act("test")
        launch.assert_not_called()

    def test_interrupted_edit_may_only_be_inspected_as_pending(self):
        self.act("edit", 0)
        with patch.object(os, "replace", side_effect=InterruptedError), self.assertRaises(InterruptedError):
            self.act("edit", 1)
        for _ in range(2):
            self.assertEqual(workspace.verify(self.root, self.raw, 0, pending=1), 0)
            with self.assertRaises(ValueError):
                workspace.verify(self.root, self.raw, 0)
            with self.assertRaises(ValueError):
                self.act("test")
        os.replace(self.root / "policy.new", self.root / "policy.json")
        self.assertEqual(workspace.verify(self.root, self.raw, 0, pending=1), 1)
        with self.assertRaises(ValueError):
            workspace.verify(self.root, self.raw, 0)

    def test_cancel_before_edit_leaves_no_artifact(self):
        event = Event()
        event.set()
        with self.assertRaises(InterruptedError):
            self.act("edit", 1, event)
        workspace.verify(self.root, self.raw)

    def test_deadline_and_midflight_cancellation_reap_real_child(self):
        self.act("edit", 1)
        spawn = subprocess.Popen
        children = []

        def launch(*args, **kwargs):
            children.append(spawn(*args, **kwargs))
            return children[-1]

        with patch.object(subprocess, "Popen", launch):
            with self.assertRaises(InterruptedError):
                self.act("test", cancel=lambda: bool(children))
            with patch.object(workspace, "_WALL_SECONDS", 0), self.assertRaises(TimeoutError):
                self.act("test")
        self.assertEqual(len(children), 2)
        for child in children:
            self.assertIsNotNone(child.returncode)
        workspace.verify(self.root, self.raw, 1)
