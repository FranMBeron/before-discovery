# Desktop engineering record · 17 December 2026

## 14:34 ART · Desktop 0.2.0 read-only lookup

The desktop changes are local to harness-abc. `9246ead` adds a native typed
HTTPS client. `62595c2` adds the lookup panel, per-request confirmation and
offline integration tests. See [Papers](PAPERS.md) for supported fields and
limits. No OpenReview credentials, live queries, research, uploads, publication
or update feed were used. The desktop app receives no automatic updates.

### Reproduction

1. At the repository root run both Python unittest suites. The baseline and
   final results were 528 tests (43 skipped with system Python, all 528 passing in the virtual environment). The preview listed 18 assignments and a fresh
   temporary demo matched replay. The branch diff passed whitespace checks.
2. Under `apps/desktop` run `make native`, `npm test` and `make browser`.
   21 Rust and 60 Node tests passed. All 14 isolated browser workflow groups
   passed. Test cases cover malformed requests, host and credential isolation,
   rate limiting after failure, oversized and mismatched replies, XML handling,
   editing after confirmation, denied access and invitation transfer.
3. Run `cargo test --release --locked --offline` and build with
   `cargo build --release --locked --offline --features smoke`. Launch the
   disposable smoke binary. All 21 release tests and both native WKWebView
   smoke profiles passed. Each smoke build uses a compiled-in fake transport.
4. Run `python3 -B release_test.py -v`, `python3 -B release.py build` and
   `python3 -B release.py sources`. All four packaging tests passed.
   A clean source extraction passed npm ci offline, TypeScript, Vite, 60
   Node tests, packaging tests, Cargo metadata and discovery-display check.
   New TLS dependencies were cached from crates.io for the app only.

| Local package | SHA-256 |
| --- | --- |
| macOS ARM64 | `0a765495b63b2a26cd8fd749d4f978b431a2d5d4648f7b2b1293750c26b02f89` |
| Source kit at 62595c2 | `9785603e91155d89d93880a77502e1876b73b09880f7c4025c30eb49e121dc21` |

Installed and launched the verified release in the user's Applications folder.
The signature is ad hoc. Public signing, notarization and native Linux and
Windows verification remain pending. Service behavior with real accounts and
data remains unverified. Empty results only describe what the account can see.

## 13:52 ART · Paper review and local downloads

- `9fe55f5` isolates the display modules from the POSIX runner. Windows
  file identity, locking, replacement and navigation require native review.
- `4b8e90a` adds the [Papers panel](PAPERS.md). The only additional IPC
  operation writes a fresh bounded JSON worksheet to app data. No outbound
  client, login, manuscript dispatch or automatic portal navigation.
- `c60ac45` and `a7c94fe` add [manual packaging](DOWNLOADS.md) and report
  missing native files before generating any links. The README links to
  build instructions. Neither binaries nor live release URLs were published.

From `apps/desktop`, `make browser` passed 13 Chromium workflow groups,
including export with invented text, identity field omission and approval
reset after an edit. `npm test` passed 57 tests. `make native` and the release
equivalents (`cargo test --locked --offline --release` and a release build
with `--features smoke` followed by launching the disposable smoke executable)
passed 14 tests per profile and both native IPC smoke checks. Rebuild without
the smoke feature for distribution.

On the project Mac, `python3 -B release_test.py -v` passed 4 tests.
`python3 -B release.py build` produced an ad hoc signed ARM64 ZIP, verified
after extraction with `codesign --verify --deep --strict`. Tauri's filesystem
watcher required a native host process. `python3 -B release.py sources` at
`a7c94fe` produced a portable source kit. Both SHA-256 sidecars verified.
A fresh extraction passed offline npm ci, TypeScript/Vite build, 57 Node
tests, 4 packaging tests, Cargo metadata and offline discovery-display check.

| Local archive | SHA-256 |
| --- | --- |
| Before-Discovery-0.1.0-macos-arm64.zip | `c8f7324fef61b0c049c35155225e2872cc298327fe6a319d5bdbf77c9c20f803` |
| Before-Discovery-0.1.0-source.zip | `ac0fc1a62b7462fc2074682c26521aca62bc67a1e780179b3d7b5c828d16b599` |

Native Linux and Windows builds remain unverified. This host lacks the
target environments and the offline Cargo tree checks stopped at missing
async-channel 2.5.0 and unicode-segmentation 1.14.0 respectively. The link
generator refused the incomplete set. Next, build from this source kit on
each native host, verify storage, export, restart and signatures, then
review distribution separately. Apple notarization is also pending.

Repository regression checks before and after editing used
`python3 -m unittest -v` (528 tests, 43 skipped) and
`.venv/bin/python -m unittest -v` (528 passed). The synthetic
`python3 -m benchmark` preview listed 18 assignments. Demo and replay
matched using a new temporary report. `git diff --check` passed.

## 12:49 ART · Desktop opening

Local revision `1a3e65e` adds the black opening screen, vector bD monogram,
three moving star layers and one 2.3-second orbit. Loading starts immediately.
Click, Enter or Escape skips the orbit. Reduced motion skips it automatically.
The workspace appears only after a valid read. A failed read shows the retry
screen immediately. No new packages, permissions or persistent state.

From `apps/desktop`, run `make verify` and `make app` with the existing caches
and toolchain below. The opening was verified using the individual targets
and `npm test`. All 51 Node tests, 12 Chromium workflow groups and 13 Rust
tests in each of debug and release passed. Both native smoke builds passed
startup, restart and IPC checks. Chromium caught a detached trail during
development. The regression now checks the tip against the planet center,
along with star drift, automatic handoff, a delayed read, Escape, reduced
motion and corrupt data. Inspect the generated `.smoke/opening.png`.

The rebuilt app passed `codesign --verify --deep --strict`. Executable SHA-256
`5d0191e26fe69f14ad32071032219d8ae0399dab5cfd05aca111dc2f4fc1ce39`.
The root regression commands below passed before and after the UI change
for system Python (528 tests, 43 optional skips) and the venv (528 tests,
no skips). The final preview had 18 assignments and a new temporary demo
replayed identically. Verification covers this Mac and synthetic data only.

## Original desktop sprint

ART (UTC−03). T3 start 11:56:11, first Mac clock 11:56:17, integration
reserve 13:14:11–13:26:11. This window supersedes earlier sprints.
Base harness-abc 096e9413be6d13fb58d31acc966cbdc86b26e702.
All eight native Astra participants observed running concurrently at startup.
Integrator owns shell, IPC, wiring, Git and regression. Peers own store,
files, assistant, graph, viewer, agents and compute respectively.
No scientific runs or performance claims. Only invented local fixtures.

## Verified desktop build · 8/8 offline gates PASS

Code revision `bf26e52453144e2a77078227d2a3e1938a28a56e`. Only the
engineering record changed afterward. Verification finished early at 12:26:54 ART. All changes from the base are inside
`apps/desktop`. No frozen Python or Rust source, root lock or server changed.
The seven peers finished independent reviews and exited. The integrator
completed the cross-panel changes in 693cea2 and focus fix in bf26e52.
No gates remain PARTIAL or BLOCKED for this local simulation.

| Gate | Owner / independent review | Evidence on the integrated build |
|---|---|---|
| 1 · PASS | Lead / all peers checked their own panels, lead integrated | React 19, strict TypeScript, Tauri 2.13.1. Embedded arm64 .app. Keyboard focus returns on Escape. Enter executes a command once. Verified pointer and keyboard resizing and compact layout. |
| 2 · PASS | Store / Compute, Store reviewed lead IPC | 10 persistence tests plus 3 IPC, CSP and frozen contract tests in both Rust profiles. WKWebView persisted a note and VPS cores, rejected stale, malformed and extra fields, reloaded the UI and checked rendered pixels. |
| 3 · PASS | Files / Viewer | 6 unit tests plus browser coverage for two dirty files, UTF-8 limits, citations, save and restart. A stale write retained the editor draft and the newer disk version. |
| 4 · PASS | Assistant / Files | 11 unit tests. Scripted lookups, cancellation, fault, retry, named aperture comparison and timeline navigation exercised in Chromium. |
| 5 · PASS | Graph / Agents | 6 unit tests. Shared aperture measurements, two scripted predictions, origins, contradictory evidence and viewer round trip. Native graph selection reached a notebook draft. |
| 6 · PASS | Viewer / Assistant | 7 unit tests. 640 × 400 generated pixels, palette, overlays, zoom, high-zoom focus recovery, empty state, profile and measured apertures. |
| 7 · PASS | Agents / Graph | 8 unit tests. A raw access, same B/C stack, C-only planning. Equal ceilings read from the frozen Rust library. Missing usage leaves totals unknown and the hold intact. No scores. |
| 8 · PASS | Compute / Store | 8 unit tests. Three ordered slots. Invalid metadata blocked, simulated shortfall corrected and saved, profile reselected from timeline. No endpoints or credentials. |

### Build evidence

- `make verify` passed at 12:21:39. The 51 Node tests include 5 shell
  tests in addition to the panel counts. All nine Chromium workflow groups
  passed. Reviewed 1400 × 890 and 800 × 620 captures in the ignored
  `.smoke/` directory. The script regenerates them. An added keyboard test
  exposed lost focus and an Enter event reopening the palette. Both were
  corrected and retested. The stale-write test now explicitly selects the
  file it edits after switching panels.
- `cargo test --offline --locked --release` passed 13/13, matching debug.
  Both native smoke builds passed with a visible window, including the
  optimized build at 12:22:03. The smoke checked that capture alone does
  not commit a new note. For the optimized smoke, use the toolchain and
  cache below. Set `DYLD_FALLBACK_LIBRARY_PATH` for each release Cargo
  command as in the Makefile. Run
  `cargo build --offline --locked --release --features smoke` and
  `target/release/before-discovery`, then `make app` to restore production.
- `make app` completed at 12:22:31. The Tauri bundler skipped remote
  signing and binary patching by design. Local ad hoc signing followed.
  `codesign --verify --deep --strict` passed on the 10.85 MiB app.
  At 12:22:59 the unmodified packaged executable also opened with HOME,
  CFFIXED_USER_HOME and TMPDIR set to a fresh temporary directory. Its
  first IPC read created the private workspace directory with no automatic
  save. The check stopped only that child. Executable SHA-256
  `f44207cfb589f6c8ed528dffaf795412dbd33cee9c44b8c0d5b0defd69f3bf34`.
- Toolchain on this Mac was rustc 1.100.1, Node 22.15.0 and npm 10.9.2.
  The only registry sources were official npm and crates.io. The added
  npm Tauri CLI and native Mac package are local development dependencies.

### Final regression at the code revision

From the repository root, with `PIP_NO_INDEX=1` and
`PYTHONDONTWRITEBYTECODE=1`, the two suites ran serially from 12:22:38
through 12:26:54. System Python passed 528 discovered with 43 optional
skips in 119.041 s. The venv passed 528/528 in 135.989 s. This was the
second successful serial pair. A fresh preview returned mode
`offline-preview` and 18 assignments. The fresh demo replay matched.

```sh
python3 -m unittest -v
.venv/bin/python -m unittest -v
tmp=$(mktemp -d)
python3 -m benchmark > "$tmp/plan.json"
.venv/bin/python bd.py demo --report "$tmp/fixture.json"
.venv/bin/python bd.py replay --report "$tmp/fixture.json"
git diff --check 096e9413 HEAD
```

### Scope, risks and next steps

Saved notes and numeric profile metadata live in a fixed workspace file
in the app data directory. Only the two application IPC commands are granted.
A checksum detects corruption. Advisory locking protects cooperating writers.
The parent directory is trusted and restoring an older intact file cannot
be detected. Keep a copy of a draft before reopening a conflicted workspace.
Drafts, chat, selections, pane widths and timeline are session-only. Save
before closing. The assistant retains up to 24 turns and the event list up
to 100 entries. No text is executed. Use invented content only.

This is a locally signed build for this Mac. Distribution signing,
notarization, testing on other devices and real infrastructure are outside
the sprint. A useful future offline increment would be a conflict comparison
view for two simultaneous editors. There is no research launcher, provider
connection, remote compute client, scientific inference or benchmark result.

## 11:59 ART · bootstrap

Gates 1–8 PARTIAL, under construction. Both Python baselines queued before
desktop edits. With explicit approval, npm install --ignore-scripts installed
26 packages from the npm registry and cargo fetch --target aarch64-apple-darwin
resolved the separate Cargo workspace from crates.io into a local Cargo home.
All builds and tests after acquisition use offline mode.

## 12:09 ART · integrated first pass

Bootstrap adc8c62. Native store 297d959 and 1ef2a93 passed 10 standalone
Rust tests including CAS, recovery, corruption and racing writers. The store
owner repeated the two-writer test 20 times. Compute 371a94b and 7b98df3,
agent inspector 4009884, graph 3da27b5. System Python baseline 528 tests,
43 optional skips. Preview 4464 bytes. The fresh venv demo replay matched.

The first strict production build and separate browser build succeeded.
48/48 Node tests passed at that point. Chromium passed the initial navigation
smoke through all five views with no server. Native packaging and the longer
workflow suite were still outstanding. Gates 1–2 PARTIAL, 3–8 PASS in
isolated components pending integration. Peer review found and retested
offscreen marker selection at high zoom, explicit assistant citations,
Unicode spacing, profile key checks, inconsistent graph values and extra retries.

## 12:17 ART · first native round

The shell and scripted assistant landed in 3da9539 and 9bcea22. Browser
workflows 4a56290 passed all six groups after correcting the test's assumption
about trailing spaces and a narrow-window shortcut. File editing 700ec5b
and viewer c5432d6 share the same three fixture IDs. The native debug
smoke confirmed a visible WKWebView and real IPC save, reload and rejection
of stale, invalid and extra fields. 12 Rust tests passed. Release packaging
d6fab1a used the official project-local Tauri CLI and a local ad hoc signature.
The first release emitted a rust-objcopy warning. Makefile scopes the bundled
LLVM search path to the release build. No system configuration was changed.

The baseline venv suite completed 528 tests with one failure during concurrent
compilation. A disposable fake transport hit its two-second timeout before
reporting the expected output limit. All 14 tests in test_codex_transport then
passed in isolation. No reference source or timeout was changed. System Python
passed again at 12:16:43 (528 discovered, 43 optional skips, 107.829 s).
Serial venv and the expanded smoke suites are pending. All seven peers
completed their work by 12:10:10. Further integration is by the lead.

## Local operation

Run the commands from this directory on an Apple Silicon Mac. The checked-in
locks are independent of the enclosing Cargo workspace. This checkout has its
own ignored registry caches, build directories and npm installation. Use the
direct stable toolchain, Node 22.15 or compatible, npm and the local macOS
build tools. No global package installation or web server is needed.

```sh
make verify
make app
open "target/release/bundle/macos/Before Discovery.app"
```

Use `make run` for an ordinary development build. `make native` builds the
embedded frontend, runs Rust tests, runs the disposable macOS smoke and then
restores the ordinary debug binary. The smoke feature exclusively opens a new
temporary workspace and exits automatically. `make browser` uses an already
installed Playwright-compatible Chromium (build 1208 on this machine).
It intercepts a reserved test origin in memory and rejects unexpected URLs.
The Chromium storage double is compiled only for that test mode. The native
build has no fallback when IPC fails. `npm test` runs pure Node tests.

For a fresh checkout only, initial acquisition needs separate network approval.
These are the only registry steps. Afterward all Make targets run offline.
The browser executable is external to these commands. Do not fetch a browser
as part of a test.

```sh
export PATH="$HOME/.rustup/toolchains/stable-aarch64-apple-darwin/bin:$PATH"
export CARGO_HOME="$PWD/.cargo-home"
npm ci --registry=https://registry.npmjs.org --cache="$PWD/.npm-cache" --ignore-scripts --no-audit --no-fund
cargo fetch --locked --target aarch64-apple-darwin
```

### Walkthrough

1. Start in Field 07. Select the reference aperture, zoom, switch the color
   map and adjust exposure. Display controls leave the integer pixel data
   unchanged. Clear the frame from the frame selector to check the empty state.
2. Use **Open in graph**. Follow H2 to E3. The inspector explains the generated
   source and the fixed contrast rule. **Add to notebook** appends the measured
   aperture to a draft or selects the existing block. Save explicitly with ⌘S.
3. In the file tree, open the mission or review checklist and insert its outline.
   Switch between notes to retain separate drafts. A save commits only the
   selected document. Plain text never supplies HTML, instructions or file paths.
4. Ask the local script to compare E1 and E2. Try **Test failure**, cancel
   during the lookup, then try the failure again and retry it. Filter Timeline
   and revisit a linked object. History is session-only and bounded.
5. Inspect B's missing receipt and C's linked retry in **Agents & costs**.
   The inspector is for the developer. It never passes any cross-arm state
   to a participant. Only C has a runtime projection. A has no supplied
   stack and B/C use the same stack version.
6. In **Compute**, simulate the frame stack against VPS, set 8 cores and
   16 GiB, then repeat the check. Save this profile explicitly. No machine
   is queried. Labels are display names, never endpoints or credentials.

⌘K opens commands. Use arrows, Enter and Escape in the palette. ⌘1–5 switch
views in sidebar order. ⌘B and ⌘J toggle sidebar and assistant. Drag a divider
or focus it and use arrows, Home or End. Double-click to reset its width.
At compact widths the two side panes alternate. Minimum window is 800 × 620.
