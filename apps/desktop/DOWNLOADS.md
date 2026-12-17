# Desktop downloads · 0.2.0

**Local preview. No public binaries have been released.** These instructions
prepare native builds and links without publishing anything. Keep the source
kit's directory layout when extracting it. Use one native machine per target.
Do not run builds against a workspace containing personal research material.

## Installing and updating

The local preview has no background updater. Check the version in the status
bar. On macOS, quit the app after saving notes and exporting any session-only
drafts, verify the trusted archive, and copy the extracted app into
`~/Applications`. Replace only the previous bundle. Workspace data is held
separately under the application identifier `org.before-discovery.studio`.
Preserve a backup before changing versions. Ad hoc signatures do not
authenticate a publisher. There is no public update feed or signing key.

## Requirements

Start in `apps/desktop` with Python 3.9+, Node 22.15+ or 24, npm, stable Rust
with Cargo (1.89+ for file locking) and the host tools below. Use a clean tree
and the two tracked lockfiles. On a host with the required project dependency
caches already populated, prepare the frontend with
`npm ci --offline --no-audit --no-fund` in the disposable build tree. Use an
existing populated Cargo cache. Hosts missing dependencies require separate
provisioning. Nothing here installs system tools or enables a network service.

The build type-checks the frontend, runs Node and Rust release tests, builds
the native app offline and writes the versioned package plus a SHA-256
sidecar in `target/downloads/`. A rebuild replaces local outputs of the same
version. Preserve any prior builds separately. The same Python commands work
on all three hosts, using `py -3` instead of `python3` on Windows.

## macOS

Apple Silicon with Xcode command line tools. On the project Mac use
`export CARGO_HOME="$PWD/.cargo-home"` and the existing Rust toolchain on
PATH. Use the matching `.npm-cache` if preparing a clean frontend.

```sh
python3 -B release.py build
cd target/downloads
shasum -a 256 -c Before-Discovery-0.2.0-macos-arm64.zip.sha256
```

The ZIP contains Before Discovery.app. The script checks the architecture,
signs locally, extracts a test copy and verifies it. This is an ad hoc build
without Developer ID signing or notarization. Do not bypass Gatekeeper.

## Linux

Use an x86-64 Debian-compatible host with the native Tauri build toolchain,
WebKitGTK 4.1 development libraries, GTK 3, pkg-config, OpenSSL, librsvg,
Ayatana AppIndicator and Debian packaging tools available.

```sh
python3 -B release.py build
cd target/downloads
sha256sum -c Before-Discovery-0.2.0-linux-x64.deb.sha256
dpkg-deb --info Before-Discovery-0.2.0-linux-x64.deb
```

The script checks package version and architecture. Verify installation,
launch, restart, worksheet export and removal on a disposable Linux host.

## Windows

Use x64 Windows with the MSVC Rust toolchain, Visual Studio C++ build tools,
Windows SDK and an existing WebView2 runtime. The portable ZIP contains the
executable. It does not install WebView2, run an installer or sign the binary.

```powershell
py -3 -B release.py build
Set-Location target/downloads
$file = 'Before-Discovery-0.2.0-windows-x64.zip'
if ((Get-FileHash $file -Algorithm SHA256).Hash -ne (Get-Content "$file.sha256").Split(' ')[0]) { throw "Hash mismatch" }
```

The script checks the x64 PE header and ZIP contents. Verify launch, workspace
locking, restart, export, and platform signing on a disposable Windows host.

## Manual release preparation

### GitHub About

The First ARE for Astronomy · An open-source Agentic Research Environment. Put your tokens to work. Help humanity understand the universe.

### Release introduction

**Before Discovery · The First ARE for Astronomy**

*Put your tokens to work. Help humanity understand the universe.*

Before Discovery is an open-source Agentic Research Environment (ARE).

### Package checks

From the full checkout, `python3 -B release.py sources` exports the committed
desktop sources, seven shared Rust files and license as
`Before-Discovery-0.2.0-source.zip`. It excludes dependencies, binaries and
user state. The kit supports native builds without the rest of the project.
Run `python3 -B release_test.py -v` for offline packaging tests.

Collect the three independently verified native packages and their matching
sidecars under `target/downloads/`. Run `python3 -B release.py links` to print
future Markdown links for review. Missing or changed artifacts block output.
An attacker could replace both the file and its checksum.
Verify provenance, platform signatures and clean-host smoke tests separately.

Reserved destinations for a later GitHub release, currently **inactive**:

- `https://github.com/FranMBeron/Before-Discovery/releases/download/desktop-v0.2.0/Before-Discovery-0.2.0-macos-arm64.zip`
- `https://github.com/FranMBeron/Before-Discovery/releases/download/desktop-v0.2.0/Before-Discovery-0.2.0-linux-x64.deb`
- `https://github.com/FranMBeron/Before-Discovery/releases/download/desktop-v0.2.0/Before-Discovery-0.2.0-windows-x64.zip`

No script creates tags, publishes assets or contacts GitHub. Keep README
links pointing here until a release is approved and the remote files verified.
