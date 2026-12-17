"""Manual native packaging and future link generation. No publication step."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
import zipfile

APP = Path(__file__).resolve().parent
OUT = APP / "target/downloads"
VERSION = json.loads((APP / "package.json").read_text())["version"]
FORMATS = {"macos-arm64": "zip", "linux-x64": "deb", "windows-x64": "zip"}
BASE = "https://github.com/FranMBeron/Before-Discovery/releases/download/desktop-v" + VERSION
MANIFEST = ("json.rs", "json/hash.rs", "memory.rs", "budget.rs",
            "policy.rs", "policy/project.rs", "policy/fixture.rs")


def native(system, machine):
    key = (system, machine.lower())
    try:
        return {("Darwin", "arm64"): "macos-arm64", ("Linux", "x86_64"): "linux-x64",
                ("Windows", "amd64"): "windows-x64", ("Windows", "x86_64"): "windows-x64"}[key]
    except KeyError:
        raise ValueError("Unsupported architecture or host") from None


def filename(key):
    return f"Before-Discovery-{VERSION}-{key}.{FORMATS[key]}"


def checkline(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"Missing or invalid package {path.name}")
    return f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"


def links(folder):
    lines = []
    missing = [key for key in FORMATS if not all(
        (folder / (filename(key) + ext)).is_file() for ext in ("", ".sha256")
    )]
    if missing:
        raise FileNotFoundError("Missing packages or SHA-256 files for " + ", ".join(missing))
    for key in FORMATS:
        path = folder / filename(key)
        sidecar = path.with_suffix(path.suffix + ".sha256")
        if sidecar.is_symlink() or sidecar.read_text(encoding="ascii") != checkline(path):
            raise ValueError(f"Checksum mismatch for {key}")
        url = f"{BASE}/{path.name}"
        lines.append(f"[{key}]({url}) · [SHA-256]({url}.sha256)")
    return "\n\n".join(lines)


def run(*args):
    subprocess.run(args, cwd=APP, check=True)


def build(key, dest):
    if key != native(platform.system(), platform.machine()):
        raise ValueError("Use a matching native host")
    os.environ.update(CARGO_NET_OFFLINE="true", npm_config_offline="true",
                      npm_config_update_notifier="false", CARGO_TARGET_DIR=str(APP / "target"))
    if "CARGO_BUILD_TARGET" in os.environ:
        raise ValueError("Use the default native Cargo target")
    if key == "macos-arm64":
        # System Python can strip inherited DYLD variables. Set this for child tools only.
        sysroot = subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip()
        os.environ.setdefault("DYLD_FALLBACK_LIBRARY_PATH", str(Path(sysroot) / "lib"))
    release = APP / "target/release"
    binary = release / ("before-discovery.exe" if key == "windows-x64" else "before-discovery")
    run("node", "node_modules/typescript/bin/tsc", "--noEmit")
    run("node", "node_modules/vite/bin/vite.js", "build")
    run("node", "--experimental-strip-types", "--test", *sorted(APP.glob("src/*/*.test.ts")))
    for command in ("test", "build"):
        run("cargo", command, "--release", "--locked", "--offline")
    if key == "windows-x64":
        with binary.open("rb") as stream:
            if stream.read(2) != b"MZ":
                raise ValueError("Missing DOS header")
            stream.seek(60)
            stream.seek(int.from_bytes(stream.read(4), "little"))
            if stream.read(6) != b"PE\0\0\x64\x86":
                raise ValueError("Expected a Windows x64 executable")
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(binary, binary.name)
        with zipfile.ZipFile(dest) as archive:
            if archive.read(binary.name) != binary.read_bytes():
                raise ValueError("ZIP validation failed")
        return
    mac = key == "macos-arm64"
    run("node", "node_modules/@tauri-apps/cli/tauri.js", "bundle", "--ci", "--bundles",
        "app" if mac else "deb", "--no-sign", "--no-binary-patching")
    if mac:
        bundle = release / "bundle/macos/Before Discovery.app"
        run("lipo", "-verify_arch", "arm64", bundle / "Contents/MacOS/before-discovery")
        run("codesign", "--force", "--sign", "-", "--timestamp=none", bundle)
        run("ditto", "-c", "-k", "--keepParent", "--sequesterRsrc", bundle, dest)
        with tempfile.TemporaryDirectory() as tmp:
            run("ditto", "-x", "-k", dest, tmp)
            run("codesign", "--verify", "--deep", "--strict", Path(tmp) / bundle.name)
    else:
        (deb,) = (release / "bundle/deb").glob(f"*_{VERSION}_amd64.deb")
        for field, value in [("Architecture", "amd64"), ("Version", VERSION)]:
            actual = subprocess.check_output(["dpkg-deb", "-f", deb, field], text=True)
            if actual.strip() != value:
                raise ValueError(f"Unexpected Debian {field}")
        shutil.copyfile(deb, dest)


def sources(dest):
    # Only committed source, including precisely the root modules display/build.rs uses.
    root = APP.parents[1]
    files = ["LICENSE", *("rust/src/" + name for name in MANIFEST)]
    tracked = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", "HEAD",
                                       "apps/desktop"], cwd=root, text=True)
    allowed = {"Cargo.lock", "Cargo.toml", "tsconfig.json", "package.json", "package-lock.json",
               "index.html", "Makefile", "release.py", "release_test.py", "smoke.mjs",
               "DOWNLOADS.md", "PAPERS.md", "display/lib.rs", "display/build.rs", "display/Cargo.toml",
               "src-tauri/build.rs", "src-tauri/Cargo.toml", "src-tauri/tauri.conf.json",
               "src-tauri/tauri.windows.conf.json", "src-tauri/tauri.linux.conf.json"}
    for name in tracked.splitlines():
        relative = name.removeprefix("apps/desktop/")
        if relative in allowed or re.fullmatch(
            r"(src/[\w./-]+\.(ts|tsx|css)|src-tauri/(src/[\w-]+\.rs|icons/[\w-]+\.(png|svg|ico|icns)))", relative
        ):
            files.append(name)
    run_git = ["git", "archive", "--format=zip", "--prefix=Before-Discovery/",
               "--output=" + str(dest), "HEAD", "--", *files]
    subprocess.run(run_git, check=True, cwd=root)
    with zipfile.ZipFile(dest) as archive:
        if archive.testzip() or any("Before-Discovery/" + name not in archive.namelist() for name in files):
            raise ValueError("Incomplete source kit")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "sources", "links"])
    action = parser.parse_args().action
    if not re.fullmatch(r"\d+\.\d+\.\d+", VERSION) or f'version = "{VERSION}"' not in (
            APP / "src-tauri/Cargo.toml").read_text().split("[build-dependencies]")[0].splitlines():
        raise ValueError("Inconsistent application version")
    if action == "links":
        try:
            print(links(OUT))
        except (OSError, ValueError) as error:
            parser.error(str(error))
        return
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        if action == "sources":
            path = Path(tmp) / f"Before-Discovery-{VERSION}-source.zip"
            sources(path)
        else:
            key = native(platform.system(), platform.machine())
            path = Path(tmp) / filename(key)
            build(key, path)
        checksum = checkline(path)
        sidecar = path.with_suffix(path.suffix + ".sha256")
        sidecar.write_bytes(checksum.encode("ascii"))
        path.replace(OUT / path.name)
        sidecar.replace(OUT / sidecar.name)
        print(checksum, end="")


if __name__ == "__main__":
    main()
