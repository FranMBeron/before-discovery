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
