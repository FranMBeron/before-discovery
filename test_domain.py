import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fixture_tools import SyntheticTools
from harness.planning import Policy
from harness.runtime import Runtime
from ledger import digest


class DomainTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tools = SyntheticTools({"samples": [1, 2], "controls": [1, -1]})
        self.args = (Path(tmp.name) / "state", "trial", digest("protocol"),
                     self.tools, 20, Policy())
        self.runtime = Runtime(*self.args)

    def test_version_and_code_are_bound_even_if_arguments_are_identical(self):
        for obj, attr, new in (
            (self.tools.domain, "version", "arithmetic.v2"),
            (self.tools.domain, "implementation_sha256", digest("new validation")),
            (self.tools, "_implementation", digest("new handlers")),
        ):
            with self.subTest(attr=attr), patch.object(obj, attr, new):
                with self.assertRaises(ValueError):
                    self.runtime.reserve_next()
                with self.assertRaises(ValueError):
                    Runtime(*self.args, resume=True)
        self.assertEqual(Runtime(*self.args, resume=True).remaining, 20)

    def test_unversioned_or_unpinned_contract_cannot_start(self):
        for attr, value in (("version", "latest"), ("implementation_sha256", "0"*64)):
            with patch.object(self.tools.domain, attr, value), self.assertRaises(ValueError):
                Runtime(*self.args, resume=True)
