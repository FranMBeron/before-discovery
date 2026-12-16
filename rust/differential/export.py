"""Rebuild differential checks from committed Python and Rust sources only."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory


BASE = Path(__file__).resolve().parents[2]


def git(env, *args, data=b""):
    restricted = dict(env, GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1",
                      GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return subprocess.check_output(["git", *args], cwd=BASE, env=restricted, input=data)


def export(env, destination):
    revision = git(env, "rev-parse", "--verify", "HEAD").decode("ascii").strip()
    files = {}
    # Visit root metadata only. Read blobs for the exact Python inventory,
    # workspace manifests and Rust subtree. Never walk the working directory.
    for folder in ("", "harness", "rust"):
        tree = revision + (":" + folder if folder else "")
        listing = git(env, "ls-tree", "-rz" if folder == "rust" else "-z", tree)
        for entry in listing.split(b"\0"):
            if not entry:
                continue
            metadata, name = entry.split(b"\t", 1)
            if folder != "rust" and not (re.fullmatch(rb"[a-z_][a-z0-9_]*\.py", name)
                                         or not folder and name in (b"Cargo.toml", b"Cargo.lock")):
                continue
            mode, kind, oid = metadata.split()
            if (kind != b"blob" or mode not in (b"100644", b"100755")
                    or not re.fullmatch(rb"[a-zA-Z0-9_/-]+\.[a-z0-9]+", name)
                    or name.startswith(b"/")):
                raise ValueError("unexpected export entry")
            files[Path(folder) / name.decode("ascii")] = oid
    stream = BytesIO(git(env, "cat-file", "--batch", data=b"".join(oid + b"\n" for oid in files.values())))
    manifest = {}
    for path, expected in files.items():
        oid, kind, size = stream.readline().split()
        content = stream.read(int(size))
        if oid != expected or kind != b"blob" or len(content) != int(size) or stream.read(1) != b"\n":
            raise ValueError("invalid Git object")
        target = destination / path
        target.parent.mkdir(exist_ok=True, parents=True)
        with target.open("xb") as output:
            output.write(content)
        manifest[str(path)] = sha256(content).hexdigest()
    if (destination / "rust/differential/export.py").read_bytes() != Path(__file__).read_bytes():
        raise ValueError("run the committed export script")
    inventory = sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    print(f"revision={revision} files={len(files)} sha256={inventory}", flush=True)


def toolchain(directory):
    """Require the caller's direct local bin directory. Never invoke a shim to discover tools."""
    if not directory.is_absolute() or directory.resolve() != directory:
        raise ValueError("expected a canonical absolute native bin directory")
    shims = (directory / "rustup", Path.home() / ".cargo/bin/rustup")
    result = {}
    for name in ("cargo", "rustc", "rustdoc"):
        tool = directory / name
        if (not tool.is_file() or tool.is_symlink() or not os.access(tool, os.X_OK)
                or any(shim.exists() and shim.samefile(tool) for shim in shims)):
            raise ValueError(f"missing or indirect {name}")
        result[name] = str(tool)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--python-only", action="store_true")
    mode.add_argument("--toolchain", type=Path, metavar="BIN", help="trusted installed native bin directory")
    parser.add_argument("--seed", type=int, choices=(101, 202))
    args = parser.parse_args()
    native = None if args.python_only else toolchain(args.toolchain)
    with TemporaryDirectory() as temporary:
        home = Path(temporary)
        root = home / "export"
        env = dict(PATH=os.defpath, HOME=temporary, TMPDIR=temporary)
        export(env, root)

        def run(*command):
            subprocess.run(command, cwd=root, env=env, stdin=subprocess.DEVNULL, check=True)

        python = [sys.executable, "-ISB"]
        run(*python, "rust/differential/checks.py", "-v")
        run(*python, "rust/bridge_test.py", "-v")
        if native:
            env.update(CARGO_HOME=str(home / "cargo"), CARGO_NET_OFFLINE="true",
                       RUSTUP_AUTO_INSTALL="0", RUSTUP_NO_UPDATE_CHECK="1",
                       RUSTC=native["rustc"], RUSTDOC=native["rustdoc"])
            for command in ("test", "build"):
                run(native["cargo"], command, "--locked", "--offline")
        options = ["--python-only"] if args.python_only else []
        if args.seed is not None:
            options.extend(["--seed", str(args.seed)])
        run(*python, "rust/differential/compare.py", *options)


if __name__ == "__main__":
    main()
