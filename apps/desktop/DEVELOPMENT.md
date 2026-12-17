# Desktop engineering record · 17 December 2026

ART (UTC−03). T3 start 11:56:11, first Mac clock 11:56:17, integration
reserve 13:14:11–13:26:11. This window supersedes earlier sprints.
Base harness-abc 096e9413be6d13fb58d31acc966cbdc86b26e702.
All eight native Astra participants observed running concurrently at startup.
Integrator owns shell, IPC, wiring, Git and regression. Peers own store,
files, assistant, graph, viewer, agents and compute respectively.
No scientific runs or performance claims. Only invented local fixtures.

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
