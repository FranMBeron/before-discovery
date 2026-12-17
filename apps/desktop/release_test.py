"""Offline package checks with invented artifacts and no native toolchain."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import release


class Packages(unittest.TestCase):
    def test_host_mapping_rejects_cross_builds(self):
        for system, cpu, expected in [("Darwin", "arm64", "macos-arm64"),
                                      ("Windows", "AMD64", "windows-x64"),
                                      ("Linux", "x86_64", "linux-x64")]:
            self.assertEqual(release.native(system, cpu), expected)
        with self.assertRaises(ValueError):
            release.native("Darwin", "x86_64")
        with patch.object(release, "native", return_value="linux-x64"), self.assertRaises(ValueError):
            release.build("windows-x64", None)

    def test_future_links_need_all_three_matching_sidecars(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for key in release.FORMATS:
                with self.assertRaisesRegex(FileNotFoundError, key):
                    release.links(root)
                path = root / release.filename(key)
                path.write_bytes(b"fixture")
                Path(str(path) + ".sha256").write_text(release.checkline(path))
            markdown = release.links(root)
            self.assertEqual(markdown.count(release.BASE), 6)
            for key in release.FORMATS:
                self.assertIn("/" + release.filename(key) + ")", markdown)
            path.write_bytes(b"unexpected change")
            with self.assertRaises(ValueError):
                release.links(root)
            path.write_bytes(b"")
            with self.assertRaises(ValueError):
                release.checkline(path)

    def test_portable_windows_archive_rejects_wrong_machine(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(release, "APP", Path(tmp)), \
                patch.object(release, "run"), patch.object(release, "native", return_value="windows-x64"), \
                patch.dict(release.os.environ, {"CARGO_BUILD_TARGET": ""}):
            release.os.environ.pop("CARGO_BUILD_TARGET")
            exe = Path(tmp) / "target/release/before-discovery.exe"
            exe.parent.mkdir(parents=True)
            out = Path(tmp) / "fixture.zip"
            for cpu in [b"\x4c\x01", b"\x64\x86"]:
                exe.write_bytes(b"MZ" + bytes(58) + (64).to_bytes(4, "little") + b"PE\0\0" + cpu)
                if cpu == b"\x4c\x01":
                    with self.assertRaises(ValueError):
                        release.build("windows-x64", out)
                else:
                    release.build("windows-x64", out)
                    with zipfile.ZipFile(out) as archive:
                        self.assertEqual(archive.namelist(), [exe.name])
                        self.assertEqual(archive.read(exe.name), exe.read_bytes())

    def test_linux_deb_requires_correct_metadata(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(release, "APP", Path(tmp)), \
                patch.object(release, "run"), patch.object(release, "native", return_value="linux-x64"), \
                patch.dict(release.os.environ), patch.object(release.subprocess, "check_output") as query:
            release.os.environ.pop("CARGO_BUILD_TARGET", None)
            deb = Path(tmp) / "target/release/bundle/deb" / f"fixture_{release.VERSION}_amd64.deb"
            deb.parent.mkdir(parents=True)
            deb.write_bytes(b"test")
            out = Path(tmp) / "fixture.deb"
            query.side_effect = ["arm64", "amd64", release.VERSION]
            with self.assertRaises(ValueError):
                release.build("linux-x64", out)
            release.build("linux-x64", out)
            self.assertEqual(out.read_bytes(), deb.read_bytes())


if __name__ == "__main__":
    unittest.main()
