# Native Rust verification · 2026-12-16 · harness-abc

All times are ART (UTC−03). The new sprint began at **20:48:51** on
`a3ece61`. Integration and handoff have the last twelve minutes from
**22:06:51** until the hard stop at **22:18:51**. This supersedes prior
windows. All eight native participants confirmed active by 20:49:46.
Only generated software fixtures are in scope. The Python inventory at
`0838926` and its four reference traces are read-only.

## Final handoff · 21:45:52 ART · 8/8 offline gates passed

Two independent clean exports of `c72d9408e2a7d8de6bf811e691f17c9163800840`
completed at 21:32:56 and 21:45:47 ART. Each used 190 committed files with
inventory SHA-256 `70862f01806f1c924fd21e887e1afe43f6f2f47318c70d9b0ff615af1eb56ed1`.
Only this engineering record changed after the exported revision. All seven
peers finished their assignments and independent reviews. Verification
finished early within the authorized window.

| Gate | Owner / reviewer | Changes | Executed evidence | Scope and remaining risks |
|---|---|---|---|---|
| 1 · PASS | Integrator / Differential | 19327cd 50dbe9f 92fc7d7 e102367 | 5 JSON, 2 native bridge, 5 external controller tests. Release CLI seed 317 matched four sealed reopens byte for byte. Each export passed all 5 Python bridge tests. | Native orchestration. Isolated Python regenerates, measures and scores synthetic fields. Needs the pinned sources and local interpreter |
| 2 · PASS | Policy / Integrator | 1e44fb6 | 10 module and 6 public tests. Both strategies responded to opposite evidence. C-only typed plans, revision, abandonment, stopping, abstention and turn limits. | Two deterministic policies |
| 3 · PASS | Evidence / Policy | 619aee9 | 9 module and 7 public tests. Checked stale, edited, retired and foreign evidence, changed versions, bounded views and mixed numeric types. | Trusts the caller's external manifest pin |
| 4 · PASS | Budget / Evidence | 1f5982f | 10 module and 3 public tests. Seven ceilings, exact exhaustion, cancellation, linked retries, unknown holds and idempotent billing. | CPU and RSS sampled. Abrupt death can lose time since the last sample |
| 5 · PASS | Journal / Budget, Integrator / Journal | c254f8e e102367 | 14 module and 1 public test. Reversed intent rejected, partial writes interrupted, duplicate descriptor regression and forced provider exit. Reopened twice without dispatch. | Coordinated replacement of all local authorities requires an independent witness |
| 6 · PASS | Provider / Journal | 9adce0b | 13 module and 3 public tests. Multi-turn identity and settings, malformed and partial I/O, usage, timeouts, cancellation, overflow and cleanup. | Fake child only. Custom callbacks need cooperative cancellation |
| 7 · PASS | Observer / Provider | 9b5cca0 16fec57 88ae542 | 12 module and 7 public tests. Six orders, equal private inputs, A raw, identical B/C tools, only C runtime, blind scoring, missingness, costs and paired contrasts. | Workspaces share an OS user |
| 8 · PASS | Differential / Observer, Integrator | 09b4fb4 c72d940 | 8 comparator checks and 72/72 native matches in each export. All four normalized digests matched between exports. | Equivalence covers these generated cases and the documented host-counter rules |

**Reproduction.** Use [the offline toolchain instructions](rust/README.md)
and [the comparison rules](rust/differential/README.md). The integration
commands below ran serially. Both clean exports independently repeated
the debug build and 107 Rust tests. Each also ran 8 differential tests
and 5 bridge tests. No test was ignored in either native profile.

```sh
cargo build --locked --offline
cargo test --locked --offline
cargo build --locked --offline --release
cargo test --locked --offline --release
python3 -ISB rust/differential/export.py --toolchain "$BIN"
python3 -ISB rust/differential/export.py --toolchain "$BIN"
git diff --check a3ece61 HEAD
git diff --check
```

| Integrated execution | Counts | Elapsed |
|---|---|---|
| Checkout debug / release | 107/107 in each profile | 112.41 / 108.59 s for tests |
| Python system before / after | 528 discovered, 43 optional skips each | 187.913 / 171.195 s |
| Python venv before / after | 528/528 each | 211.574 / 208.451 s |
| Export 1, 21:20:30–21:32:56 | 107 + 8 + 5 tests, 72 matches | 12 min 26 s |
| Export 2, 21:32:56–21:45:47 | 107 + 8 + 5 tests, 72 matches | 12 min 50.85 s |

Each export validated 852 grants, 10 forced exits, 8 sealed resumes and
8 independent verifications **per implementation**. The comparator checked
actions, state, receipts, charges, fault handling, verdicts, replay and paired
statistics. It rejected 36 normalized mutations and 32 raw corruptions per
implementation and export. No unexplained mismatch remained. The following
seconds measure fixture dispatch and interruption recovery. They exclude
prepare, verification and comparison. They are not performance estimates.

| Cycle | Matches in each export | Grants | Python 1 / 2 (s) | Rust 1 / 2 (s) | Normalized SHA-256 in both |
|---|---:|---:|---|---|---|
| 101-normal | 18/18 | 258 | 33.428 / 37.706 | 64.433 / 92.353 | `9c8b7e432c5d991c1c4342082ad7399267c600209aa8918d1d10584e6ac07101` |
| 101-faulted | 18/18 | 163 | 24.412 / 25.169 | 47.155 / 47.545 | `85442b3451b6e598479949abd7cab91b4479b143c1018fd243050a9f013adfad` |
| 202-normal | 18/18 | 264 | 38.324 / 36.636 | 70.388 / 67.653 | `5498380ec55e191326c2cc0b97d786e85b71fe47d2e53be8645a0b558f58ab7a` |
| 202-faulted | 18/18 | 167 | 26.451 / 25.360 | 50.501 / 49.924 | `65d4d9930c157d82f301aeae4c0fad3baf74fc7df45889cb54243ff6bf4f4d3b` |

The oracle inventory and reference traces are unchanged. All work stayed
local on the harness branch. No live readiness or scientific claim follows
from these software checks.

## First clean integrated export · 21:32:56 ART · c72d940

| Gates | Owner / reviewer | Command and timing | Result and risk |
|---|---|---|---|
| 1–7 | Integrator / six module owners and Differential | `python3 -ISB rust/differential/export.py --toolchain "$BIN"` started at 21:20:30. Clean Cargo home and target. | 107/107 Rust tests, 8/8 comparison tests in 0.220 s, 5/5 bridge tests in 20.634 s. Offline build passed |
| 8 | Differential / Observer, Integrator | Same export. 12 min 26 s wall including build, tests, dispatch, forced exits and replay. | First integrated PASS 72/72. No differences. Second export started from the identical revision at 21:32:56 |

Each implementation rejected 36 deliberate changes to normalized results and
32 corruptions of the original trace. Both exports identified the same 190
files before testing. Only the second complete result remained outstanding.

## Pre-export freeze · 21:20:17 ART · 1367356

| Scope | Owner / reviewer | Executed result | Remaining risk |
|---|---|---|---|
| 1–7 and Python | Integrator / rotating peers | Post-edit `.venv/bin/python -m unittest -v` 528/528 in 208.451 s. System suite 528 discovered, 43 skipped in 171.195 s. Fresh `python3 -m benchmark` matched the validated preview. New temporary 523-byte demo matched on `python3 -m bd replay`. | Standard interpreter lacks optional dependencies |
| 8 | Differential / Observer, Integrator | Frozen implementation `e102367`. Root Python and harness files unchanged from `0838926`. Oracle adapter and references unchanged from `a3ece61`. | Pending two serial clean exports of this code |

## Thirty-minute checkpoint · 21:18:51 ART · 9529dbd

| Gates | Owner / reviewer | Command and result at 30 min | Remaining verification |
|---|---|---|---|
| 1–7 | Integrator / seven peer reviews below | `e102367` debug and release each passed 107/107 in 112.41 and 108.59 s. Seed 317 matched all four sealed reopens. `git diff --check a3ece61 HEAD` clean. | No pending native corrections. Process timing and local custody limits remain |
| Python | Integrator | Serial post-edit `python3 -m unittest -v` 528 discovered, 43 optional skips, 171.195 s. `.venv/bin/python -m unittest -v` started 21:16:47. | Venv, fresh preview and demo/replay in progress |
| 8 | Differential / Observer | First diagnostic matched 72/72 in 575.63 s at a3ece61. All seven peers finished. | Two full committed exports pending. No parity conclusion on the integrated revision yet |

## Native suites and CLI · 21:13:56 ART · e102367

| Gates | Owner / reviewer | Command | Counts and elapsed time | Status and risks |
|---|---|---|---|---|
| 1–7 | Integrator / rotating reviewers below | `cargo build --locked --offline`, `cargo test --locked --offline` | 21:08:52–21:10:45. Build 0.067 s warm. 107/107 tests in 112.41 s | PASS after the lock fix |
| 1–7 | Integrator / rotating reviewers below | Same two commands with `--release` | 21:10:45–21:12:39. Build 5.897 s. 107/107 tests in 108.59 s | PASS, no ignored tests |
| 1 | Integrator / Differential | Release `bd-rust prepare` with seed 317 and partition, `run`, two `resume` and two `verify` with `--deny-dispatch` | 18 assignments. Prepare 1.282 s, run 49.988 s. Reopens 6.465, 6.043, 6.406, 6.413 s. All four `cmp` checks passed | PASS, generated inputs only |
| 5 | Integrator / Journal | `cargo test --locked --offline --lib journal::` | 14/14 in 4.54 s. Independent descriptor and writer tests 2/2 in 0.11 s. | PASS, forced exit still relies on OS handle cleanup |
| 8 | Differential / Observer | Clean post-integration exports | Initial 72/72 diagnostic only | Pending two complete exports |

The first integrated debug suite on `3c9b6ba` failed one test at 21:07:57.
The final checkpoint contamination check received `WouldBlock` before
inspecting the workspace. The isolated test passed. A duplicated descriptor
reproduced the lock lifetime failure deterministically. Commit `e102367`
explicitly releases the shared lock at transaction end before the final
descriptor closes. The regression verifies that a new writer remains
exclusive after the old duplicate closes. The original process interleaving
was not directly observed. Full reruns used default Cargo concurrency and
unchanged acceptance assertions.

Both suites ran 75 library tests, 27 additional gate tests (6, 7, 3, 1, 3, 7)
and five external controller tests. The separate seed 317 report SHA-256
was `d25523ab11d30da97f7d4014b96eca88321c0d0bc7a58a9a1b1d874f6da339f4`.
Fresh sessions and host readings change this hash between preparations.

## First full differential · 21:05:52 ART

| Gate | Owner / reviewer | Revision | Execution | Result and boundary |
|---|---|---|---|---|
| 8 | Differential / Observer | a3ece61 | `python3 -ISB rust/differential/compare.py` on a clean 184-file export, 20:56:17–21:05:52 (575.63 s) | Initial PASS 72/72. Two final exports still required with the stronger checks in 09b4fb4 |
| 7 | Observer / Provider | 88ae542 | 12 module tests in 0.23 s and gate7 7/7 in 11.25 s. Invalid in-memory floating-point values now return an error before scoring. | Targeted PASS |
| 1 | Integrator / Differential | 92fc7d7 20af1df | `cargo test --locked --offline --test investigation interrupted_setup` passed in 11.67 s. Build succeeded in debug and release. All test executables compiled in both profiles. | A valid partial setup retained its hold. A foreign file blocked replay. Full suites started at 21:06:03 |

| Diagnostic | Assignments matched | Grants per implementation | Python seconds | Rust seconds |
|---|---:|---:|---:|---:|
| 101 survey | 18 | 258 | 75.250 | 69.798 |
| 101 survey with faults | 18 | 163 | 35.763 | 43.581 |
| 202 partition | 18 | 264 | 30.299 | 58.954 |
| 202 partition with faults | 18 | 167 | 20.724 | 41.849 |

The four cycles included 852 grants, ten forced exits, eight sealed resumes
and eight independent verifications per implementation. The original
diagnostic rejected 36 normalized mutations and 20 invalid Python traces.
Separate checks on the same generated journals reconciled the new grant,
host and evidence commitments. Timings cover dispatch and crash recovery
only. Concurrent compilation and targeted checks affected the first cycle.

## Targeted integration · 20:58:18 ART · 16fec57

| Gate | Owner / independent reviewer | Local SHA | Executed evidence (test times) | Status and risk |
|---|---|---|---|---|
| 1 | Integrator / Differential | 19327cd 50dbe9f | `cargo test --locked --offline --lib` 74 passed in 6.01 s at 16fec57. JSON 5/5 in 0.17 s, bridge 2/2 in 1.65 s. First release build 10.18 s. Rejected both signs of numeric overflow. | Full CLI and release suite pending |
| 2 | Policy / Integrator | 1e44fb6 | Policy 10/10 and gate2 6/6 independently rerun in 0.17 and 0.02 s. Both strategies changed course on uncertainty. Tested C-only revision, abandonment, stop and abstention. | Targeted PASS. Scripted policies only |
| 3 | Evidence / Policy | 619aee9 | Memory 9/9 and gate3 7/7 in 0.07 and 18.54 s. Independent temporary check of 2,400 generated projections went from 125 mismatches to zero. 2,048 context and state steps matched. | Targeted PASS. Full-state replay pending |
| 4 | Budget / Evidence | 1f5982f | Budget 10/10 and gate4 3/3 in 0.03 and <0.01 s. Exact wall, CPU and peak limits now leave zero turns. Closed meters cannot grant more work. | Targeted PASS. Host sampling is not kernel enforcement |
| 5 | Journal / Budget | c254f8e | Journal 13/13 and gate5 1/1 in 6.55 and 26.77 s. Inverted or skipped transitions rejected. Seven forced exits including four partial writes. Lost claim held through two resumes and two verifies. | Targeted PASS. All three authorities share local custody |
| 6 | Provider / Journal | 9adce0b | Transport 13/13 and gate6 3/3 in 0.52 and 1.09 s, also release 0.41 and 0.47 s. Partial I/O, overflow, cancellation, teardown, malformed usage, identity and settings. | Targeted PASS. Trusted injected callbacks must cooperate |
| 7 | Observer / Provider | 9b5cca0 16fec57 | Experiment and workspace 12/12 in 0.49 s, gate7 6/6 in 16.81 s. Raw A, common B/C tools, private C, 72 separate directory identities, paired results and exact costs. | Further direct API validation under review |
| 8 | Differential / Observer | 09b4fb4 | `python3 -ISB rust/differential/checks.py -v` 8/8 in 1.369 s. Rejected changed CPU, wall and request pins previously lost in normalization. Initial `compare.py` started at 20:56:17 on clean a3ece61. | Native parity pending |

Module filters use `cargo test --locked --offline --lib MODULE::` and
`cargo test --locked --offline --test gateN`. A temporary 50,000-pair
probe compared native integer division with Python by bits and JSON.
All pairs matched. Additional temporary reviewer probes used 100,000
numeric cases and 2,400 scripted decisions. The repository retains focused
regressions. On this Mac, setting `DYLD_FALLBACK_LIBRARY_PATH="$BIN/../lib"`
for the release build lets the installed rust-objcopy locate libLLVM.

## Baseline · 20:48:51 ART

| Gate | Owner / independent reviewer | ART and revision | Evidence | Status and risk |
|---|---|---|---|---|
| 1 · Native controller | Integrator / Differential | 20:50:48 a3ece61 | Rust and Cargo 1.100.1, debug build 2.436 s, CLI prepare 101 2.773 s | Pending full replay, bridge overflow fix |
| 2 · C policy | Policy / Integrator | 20:49:33 a3ece61 | 10 policy tests, 0.05 s | Pending review of controls |
| 3 · Evidence | Evidence / Policy | a3ece61 | Mixed-number precision issue reproduced | Pending exact comparisons |
| 4 · Resources | Budget / Evidence | 20:49:33 a3ece61 | 9 tests, 0.01 s | Turn count at exact exhaustion under review |
| 5 · Recovery | Journal / Budget | 20:49:42 a3ece61 | 11 tests, 4.53 s | Pending predecessor and partial-write checks |
| 6 · Provider | Provider / Journal | 20:49:49 a3ece61 | 12 tests, 0.44 s | Pending additional process checks |
| 7 · Observer | Observer / Provider | 20:49:49 a3ece61 | 11 tests, 0.16 s | Pending strict cost and capability checks |
| 8 · Differential | Differential / Observer | a3ece61 | Two preliminary stop points exited 77 | Pending 72 native comparisons |
| Baseline | Integrator | 20:49:33–20:56:14 a3ece61 | Serial `python3 -m unittest -v` 528 discovered, 43 skipped in 187.913 s. `.venv/bin/python -m unittest -v` 528 passed in 211.574 s. `python3 -m benchmark` verified 18 workspaces and six orders. `python3 -m bd demo --report "$tmp/demo.json"` and `python3 -m bd replay --report "$tmp/demo.json"` matched, 523 bytes. | Baseline passed before checkout edits. Native suites pending |

Local builds use the installed `$HOME/.rustup/toolchains/stable-aarch64-apple-darwin/bin`
as `BIN`, direct compiler and rustdoc, offline Cargo with temporary home and
target, automatic rustup install and update checks disabled. Targeted checks
use `cargo test --locked --offline --lib MODULE::`. Each full suite runs serially
with respect to the other suites.

# Rust migration · 2026-12-16 · harness-abc

| ART | Participants | Revision | Evidence and commands | Status and gaps |
|---|---|---|---|---|
| 19:58:15 · final verification | Integrator · seven peers finished | 3a0f319 219515c | PASS · serial checkout reruns of `python3 -m unittest -v` (528 discovered, 43 skipped, 196.812 s) and `.venv/bin/python -m unittest -v` (528 passed, 202.548 s). The 1 s receipt test passed in both. Clean diffs against 0838926 for existing Python and 3a0f319 for the native export. | PARTIAL · offline source handoff complete. Rust tests/build still exit 127, comparison exits 2. Native CLI, performance and equivalence BLOCKED |
| 19:51:19 | Integrator | 9964a2a 1f23912 | PASS · `python3 -B -S verify_offline.py --science --seed 202` and repeat with `--seed 101`. 151 Python files, inventory `07f7e4b616997380b0ab8ed39577d41cacddf3de59bdb43b334b95f818ea3eec`. System 528 discovered / 43 skipped, venv 528 passed in each. 202 timings 257.147 / 365.498 s, 101 repeat 378.398 / 207.385 s. | Both clean exports exited 0, including demo replay, historical fixtures and four investigation cycles. Three focused synthetic pipe checks under load took 0.862–0.981 s before waiting, close to the 1 s test deadline. Exact cause unconfirmed. Serial checkout suites started |
| 19:40:30 · 30 min | Integrator, seven peer reviews finished | 3a0f319 9964a2a 1f23912 | PASS · `python3 -ISB rust/differential/export.py --python-only` at 3a0f319, 184 files, SHA-256 `cd17e81a9ffe18d4fa104906dc5525c3edd4f756152e3c54f7b748941dbd8f77`. 5 comparison and 5 bridge tests, 72 reference matches, 852 claims, 10 forced exits, 8 sealed resumes, 8 verifies, 36 altered outcomes and 20 invalid traces rejected. | PARTIAL · 0 Rust slots, parity BLOCKED. During overlapping Python checks the first seed 101 venv export and post-edit system suite each failed one 1 s fake-receipt timeout. Focused venv module passed 6/6. Fresh full checks in progress with reduced concurrency. No oracle edits |
| 19:32:37 | Integrator, policy, transport, journal, budget, differential | 22e4628 beb223b ca1b82e 233baa3 a3d567b 3a0f319 | PASS · `python3 -ISB rust/differential/checks.py -v` 5 tests, `python3 -B -S rust/bridge_test.py -v` 5 tests including 300 independently decoded field offsets. Second preview 18 slots, six orders. New temporary demo and replay matched. All 20 source inventory entries resolved. | PARTIAL · external test channel pinned, timeout and cancellation guards, pre-score journal reconstruction. Tree-sitter found zero syntax errors across 18 Rust files. All 69 Rust tests unexecuted. Seven peers completed. Exports and post-edit Python suites in progress |
| 19:25:01 | Integrator and seven peers | 93547d0 5975c9e 1c3215a fd11447 9964a2a | PASS · `python3 -ISB rust/differential/export.py --python-only` at fd11447, 178 files. 5 bridge tests, 5 comparison checks, 72 Python assignments, 852 claims, 10 exits, 8 resumes, 8 verifies, 56 mutations rejected. 16 Rust files parsed at integration. | PARTIAL · terminal cancellation and private state review fixes landed. BLOCKED · `cargo test --locked --offline` and `cargo build --locked --offline` exit 127, `python3 -ISB rust/differential/compare.py` exits 2 without native binary. 0 native comparisons |
| 19:18:47 | Integrator, memory, budget, journal, transport, experiment | 18138ad 82a93da 396c200 44d45a5 18e1502 7119f19 6446ad3 59dee9d 250e757 | PASS · baseline system Python 528 discovered, 43 skipped, 306.532 s. Venv 528 passed, 359.505 s. `python3 -m benchmark` validated, `python3 -m bd demo --report "$tmp/report.json"` 523 bytes, `python3 -m bd replay --report "$tmp/report.json"` matched. | PARTIAL · peer review fixed floating-point roundtrip, single-use metering and interval clipping. Local Tree-sitter parsed 12 Rust files. Type checking and runtime BLOCKED |
| 19:12:21 | Integrator | 0838926 | `which -a rustc cargo rustfmt rust-analyzer` and local toolchain directory searches found no compiler or Cargo. No rustup, install or download. | BLOCKED · compilation, native execution and differential parity |
| 19:10:25 | Integrator + policy, memory, budget, journal, transport, experiment, differential | 0838926 | Clean base via `git status --short --branch`, `git rev-parse HEAD`. Native roster showed all eight running together. Both `python3 -m unittest -v` and `.venv/bin/python -m unittest -v` started before edits. | PARTIAL · integration window until 20:28:25. Absolute stop 20:40:25 |

### Rust gates and independent review

The 90-minute window began at 19:10:25 ART. Its final verification reserve
starts at 20:28:25, with a hard stop at 20:40:25. Only the new Rust window
applies. The integrator and seven native Astra peers ran concurrently. All
seven peers completed their reviews. The Python tree at `0838926` stayed
unchanged. The local toolchain search found neither rustc nor Cargo. The
status below separates source delivery and executable Python checks from
native runtime evidence. Nothing here establishes research readiness.

| Gate | Owner · reviewer | Source commits | Evidence | Status and gap |
|---|---|---|---|---|
| 1 · Library, CLI and bridge | Integrator · differential, policy, journal, transport | e49972f 59dee9d 5975c9e 9964a2a 22e4628 beb223b 233baa3 a3d567b | Fresh Python bridge checks passed 5/5, including 12 generated fields with 25 offsets each. Rechecked private state after callbacks and reconstructed durable journals before scoring. | PARTIAL · 4 CLI/library tests and 3 JSON/hash tests unexecuted |
| 2 · Policies | Policy · integrator, transport | 93547d0 | Two fake policies, typed actions, private project transitions, 52 Python toy decisions and three operation schema commitments reviewed. | PARTIAL · 10 Rust tests unexecuted |
| 3 · Evidence | Memory · policy | 396c200 | Checked schema and two toy projection digests against the oracle. Scoped advancement, retirement and context limits reviewed. | PARTIAL · 9 Rust tests unexecuted |
| 4 · Resources | Budget · memory | 44d45a5 22e4628 | Cross-checked seven ceilings and tariffs. Reviewed macOS accounting layout, single-use meters, terminal cancellation and unknown usage. | PARTIAL · 9 Rust tests unexecuted |
| 5 · Recovery | Journal · budget | 82a93da a3d567b | Reviewed lock and anchor recovery, incomplete initialization, lost receipts, predecessor checks and fresh claims. | PARTIAL · 11 Rust tests unexecuted |
| 6 · Fake transport | Transport · journal, integrator | 6446ad3 22e4628 ca1b82e 233baa3 | Bounded pipes, exact identity, private disposable CLI, callback deadline checks, cancellation and receipt validation reviewed. | PARTIAL · 12 Rust tests unexecuted |
| 7 · Experiment | Experiment · transport | 7119f19 b4d7bbc | Reviewed six orders, blind schema, C−B primary, missingness and costs. Corrected clipped interval types. | PARTIAL · 11 Rust tests unexecuted |
| 8 · Differential | Differential · experiment, integrator | 1c3215a fd11447 3a0f319 | PASS for the Python-only checks and 72 references. The fresh oracle and reference files agree. | BLOCKED · 0/72 native comparisons, no native timing or parity evidence |

The final clean comparison export used 184 committed files at `3a0f319`.
The elapsed seconds are Python fixture dispatch and interruption recovery
only. These measurements include concurrent test load.

| Oracle cycle | Assigned | Claims | Forced exits | Sealed resumes | Verifies | Python seconds |
|---|---:|---:|---:|---:|---:|---:|
| 101 survey | 18 | 258 | 0 | 2 | 2 | 67.646 |
| 101 survey faulted | 18 | 163 | 5 | 2 | 2 | 42.762 |
| 202 partition | 18 | 264 | 0 | 2 | 2 | 71.659 |
| 202 partition faulted | 18 | 167 | 5 | 2 | 2 | 59.946 |

### Offline handoff

See the [Rust runbook](rust/README.md) for the exact CLI sequence and the
[comparison contract](rust/differential/README.md) for normalization and
tolerances. On a host with an already installed Rust 1.89+ toolchain, use
the canonical absolute native bin directory. The last command runs locked
offline tests, build and the complete comparison from a fresh export.

```sh
python3 -m unittest -v
.venv/bin/python -m unittest -v
python3 -m benchmark
tmp=$(mktemp -d)
python3 -m bd demo --report "$tmp/demo.json"
python3 -m bd replay --report "$tmp/demo.json"
python3 -B -S verify_offline.py --science --seed 101
python3 -B -S verify_offline.py --science --seed 202
python3 -ISB rust/differential/export.py --python-only
git diff --check 0838926 HEAD
git diff --check
python3 -ISB rust/differential/export.py --toolchain /absolute/path/to/installed/toolchain/bin
```

Resolve any compiler, test or comparison failures and rerun the full export.
Equivalence requires all 72 actual native comparisons and zero unexplained
differences. Retain all negative checks. The Rust code has only had static
review, including local Tree-sitter syntax parsing. Host CPU and memory are
sampled. A crash can lose time between samples. Manifest pins and local
anchors require independent custody for stronger guarantees. No live path,
installation, network research, server operation or push was performed.

# Offline autonomy handoff · 2026-12-16 · 19:01:20 ART · harness-abc

The authorized window started at 18:14:11 ART. The reserved verification
period begins at 19:32:11 and the absolute stop is 19:44:11. Verification
finished early. This supersedes all older windows. Base `624007e` had 439
tests. The integrator and seven native peers were all running concurrently.
No cap or second wave was needed. All seven peers completed their assignments
and independent review. The last changes after the verified revision are
engineering notes only.

| Gate | Status | Owners, reviewers and local SHA | Reproduced evidence | Boundary |
|---|---|---|---|---|
| 1 · Autonomy | PASS | autonomy, statistics, integrator · 18674ba 8a4fd18 | `test_autonomy`, `test_investigation`. Same brief, different measurement and project order. Opposite evidence changes the next action. Replayed revision, abandonment, stop, abstention and budget exhaustion | Two deterministic doubles demonstrate software flexibility only |
| 2 · Projects | PASS | workspace, transport · eed2c48 2aba94d | `test_project`. Both JSON files, all 16 diagnostic masks, versioned edits, failed tests, repair, retest and restore. A later restore requires a fresh test | Prewritten Python only, shared local UID |
| 3 · Transport | PASS | transport, autonomy, integrator · 5c394a2 99ee253 8626115 | `test_transport`, `test_investigation`. Verified frozen settings, context, usage, retry scope and cancellation. Partial pipe I/O retained one child and bill. Returned objects cannot change the approved action | Invented token units, prices and model identity |
| 4 · Linux | PASS | deployment, workspace · 3ceece3 | `python3 -B -S -m deployment`, `test_deployment`. 18 private profiles, isolated evaluator, parsed cgroup observations, negative network and mount probes, supervision and independent commitment checks | Inert definitions and simulated custody. See [runbook](deploy/README.md) |
| 5 · Generated fields | PASS | fits, audit, integrator · 6c61c1f c46d073 | `test_synthetic_fields`, `test_integration_audit`. A received raw pixels. B/C had the same additional stack. 2,016 independently compared reductions on 336 generated fields matched after signed-zero and masked-peak corrections | Canonical invented FITS subset only |
| 6 · Analysis | PASS | statistics, deployment, integrator · 85c8cd6 8eb3583 7dc5565 | `test_preregistration`. Frozen C−B primary and secondary B−A/C−A, paired intervals, costs, censoring and seeded power. Independent checks separated delivery time from sealing and excluded cancelled reservations from retries | [Preregistration](PREREGISTRATION.md) is illustrative. No evidence of model performance |
| 7 · Audit | PASS | audit, fits, transport, statistics · 985a3e2 92cd39d 8626115 | `test_integration_audit` plus independent interruption and drift checks. Thirty mutated provider replies across both controllers could not redirect grants. Reopened with provider, worker and subprocess calls disabled | Coordinated replacement of local journals and anchors requires independent protection |
| 8 · Executor | PASS | integrator · e8fa3c0 f12ca8b 0dbf7b2 656ac40 | Same committed Python inventory for both seeds. Four open cycles, 72 assignments, 852 unique claims checked against exclusive dispatch files, 10 controller exits, eight reopens and eight independent replays | [Offline entry point and interfaces](ARCHITECTURE.md#open-investigation-path) |
| Real use | BLOCKED | All participants | No external research, network, model service, deployment, install or push. No transition to a live run | Requires separate authorization and independently verified server controls |

### Final verification

Both exports used `656ac402ccdf0a49b57153cfd9a446da75b7be7c`, 151 Python
files, inventory SHA-256 `07f7e4b616997380b0ab8ed39577d41cacddf3de59bdb43b334b95f818ea3eec`.
Each included the historical checks as well as the new path. Standard Python
skips optional science dependencies. The venv runs every discovered test.

| Check | System Python | Local venv |
|---|---|---|
| Before edits | 439 discovered, 42 skipped, 127.783 s | 439 passed, 148.094 s |
| After all fixes | 528 discovered, 43 skipped, 205.204 s | 528 passed, 225.792 s |
| Clean export 101 | 528 discovered, 43 skipped, 250.292 s | 528 passed, 246.257 s |
| Clean export 202 | 528 discovered, 43 skipped, 226.602 s | 528 passed, 262.265 s |

```sh
python3 -m unittest -v
.venv/bin/python -m unittest -v
python3 -m benchmark
tmp=$(mktemp -d)
python3 -m bd demo --report "$tmp/report.json"
python3 -m bd replay --report "$tmp/report.json"
python3 -B -S verify_offline.py --science --seed 101
python3 -B -S verify_offline.py --science --seed 202
git diff --check 624007e HEAD
git diff --check
```

The preview had 18 assignments and six orders. The 523-byte fresh demo
matched on replay. A separate standard-library CLI exercise on seed 374901
produced identical reports on run, resume and verify.

| New path | Claims | Verified fixtures / assigned | Verified step counts | Verified shifts outside the old three choices |
|---|---:|---:|---|---|
| 101 survey | 258 | 18 / 18 | 6, 7 | −6, −2, 1, 10 |
| 101 faulted | 163 | 8 / 18 | 6, 7 | −6, −2 |
| 202 partition | 264 | 18 / 18 | 6, 7, 8 | −11, −3, 1, 5 |
| 202 faulted | 167 | 8 / 18 | 6, 7, 8 | −3, 1 |

All six orders and all six pairs per contrast survived each cycle. Each
adverse cycle retained seven pending claims, one abstention, one missing
result and one missing replay. Three billed transient replies per adverse
cycle used one authorized retry each. Unknown costs remain unknown. Elapsed
time lost since the last sample on abrupt exit is unobserved.

A preliminary concurrent 202 diagnostic had one unexpected pending claim.
It was never resubmitted in that session. Fresh sequential and concurrent
diagnostics and the final clean export did not reproduce it. A separate
forced pipe-backpressure regression was fixed, with no established causal
link. No normal claim remained pending in either final export.

### Deferred server work

Independently build and attest images and dependency hashes. Verify actual
Linux namespace, cgroup, mount, network and evaluator isolation. Establish
external custody, trusted time and supervision, enforce billing ceilings
and verify the exact resolved model with no fallback. Separately freeze
authorized inputs, blind keys, task family, repetition plan and scientific
criteria. None of those actions is authorized by this handoff.

# Committed export milestone · 18:59:21 ART · 2026-12-16 · harness-abc 656ac40

Window 18:14:11–19:44:11 ART. Verification-only cutoff 19:32:11.
All seven peers finished their rotations. The integrator checked both exports
against the same source inventory and is repeating the direct suites after fixes.

| Gate | Status | Agents and revisions | Commands and evidence | Remaining |
|---|---|---|---|---|
| 1–5 | PASS | autonomy, workspace, transport, deployment, fits · 656ac40 | `python3 -B -S verify_offline.py --science --seed 101` and `--seed 202` each ran both policies' shared test coverage. Normal campaigns used survey and partition respectively. Six orders per cycle, 36 verified normal deliveries, durations of 6–8 decisions | Fixture strategies and Linux simulation only |
| 6–7 | PASS | statistics, audit, transport · 7dc5565 8626115 | Rechecked delivery versus closing time and cancellation before retry. Thirty mutated returned objects across both executors could not redirect A or change settled costs. Two adverse cycles retained 14 outstanding claims, two abstentions and four missing deliveries or replays | Unknown costs stay reserved |
| 8 | PARTIAL | integrator · 656ac40 | Both committed exports passed 528 tests per interpreter, 43 standard skips. Shared 151-file inventory. Four new cycles, 72 assigned slots, 852 claims, 10 controller exits, eight independent verifications and eight sealed resumptions | Finish final direct tests and handoff |
| Server | BLOCKED | All | No launch capability | Require independently verified images, isolation, supervision, external custody, frozen tasks and model settings before separate authorization |

# Thirty-minute checkpoint · 18:44:11 ART · 2026-12-16 · harness-abc 8626115

Started 18:14:11. Verification only from 19:32:11. Hard stop 19:44:11 ART.
Eight participants in parallel at start, two returning reviewers for the latest fixes.

| Gate | Status | Agents and revisions | Commands and evidence | Remaining |
|---|---|---|---|---|
| 1–3, 5 | PASS | autonomy, fits, workspace, transport, audit · c46d073 99ee253 8a4fd18 | `python3 -B -S -m investigation` prepare, run, resume and verify on fresh seed 374901. Identical reports, 18 slots with 6–7 steps. Reviewed 2,016 independent pixel reductions. 43 fake transport checks passed after forcing EAGAIN | An early 202 diagnostic left one unknown grant. Repeated isolated and concurrent checks did not reproduce it. EAGAIN was independently reproducible, causality unknown |
| 4, 6 | PASS | deployment, statistics, integrator · 3ceece3 85c8cd6 8eb3583 | `python3 -B -S -m deployment` checked 18 profiles and the evaluator. Controlled cost reporting retains unresolved holds separately | Simulated host, tariffs and outcomes |
| 7–8 | PARTIAL | audit, integrator, statistics and transport · 7dc5565 8626115 | `python3 -B -S verify_offline.py --science --seed 101` at f12ca8b passed 520 tests per interpreter with 43 standard skips, 258 normal and 163 adverse investigation claims. Preview validated six orders and the 523-byte demo replay matched. Latest review reproduced retained-reply mutation, prepared retry counting and late event time | Recheck fixes. Repeat both direct suites and both exports on identical final code |
| Server | BLOCKED | All | No live activity | Independent host isolation, image and model verification, immutable inputs, custody and enforcement remain separate |

# Integrated offline investigations · 18:25:56 ART · 2026-12-16 · harness-abc e8fa3c0

Window 18:14:11–19:44:11 ART, verification-only cutoff 19:32:11.
All eight participants ran together. Repeated focused suites from the root
with both `python3` and `.venv/bin/python` using `-B -m unittest -v test_transport test_autonomy test_project test_synthetic_fields test_preregistration test_deployment test_integration_audit`.
75 checks in 21.683s with one optional skip, 75 in 22.267s with none in the venv.

| Gate | Status | Agents and revision | Observations and corrections | Outstanding |
|---|---|---|---|---|
| 1 | PASS | autonomy 18674ba, statistics review | Two evidence-dependent policies, adaptive step counts and budgets. Rejected mixed hashes and overflow after independent reproduction | Deterministic software only |
| 2–3 | PASS | workspace 2aba94d, transport 5c394a2, autonomy review | Private project, diagnostic masks and restores, confirmed receipt checks without CLI. Rejected impossible pending reads and malformed history | No hostile worker or real model |
| 4 | PASS | deployment 3ceece3, workspace review | Inert Linux configuration and blocked preflight reject inconsistent assignments and impossible telemetry | No actual host attestation |
| 5–6 | PASS | fits 6c61c1f, statistics 85c8cd6, audit and deployment review | Reproduced and fixed signed-zero drift, masked neighbor scoring and unverifiable assistance | Synthetic controls and planning simulations only |
| 7–8 | PARTIAL | audit and integrator b4a2824 e8fa3c0 | Interrupted block, no duplicate charging. A source edit during one test triggered the expected freeze rejection. Reran both focused suites on stable files. Bound actual dependency sources after independent drift finding | Complete review, extended recovery checks and two guarded exports |
| Server | BLOCKED | All | No live access | Independent image build and pins, actual resource and isolation enforcement, verified model and billing, custody, frozen inputs and separate authorization |

# Offline autonomy sprint · 2026-12-16 · 18:14:11 ART · harness-abc 624007e

This window supersedes all earlier deadlines. Verification and handoff only
from 19:32:11. Hard stop 19:44:11 ART. Eight native participants confirmed
running simultaneously. All development uses disposable synthetic inputs.

| Gate | Status | Agents and revision | Commands and evidence | Gap |
|---|---|---|---|---|
| 1–3 | PARTIAL | autonomy, workspace, transport at 624007e | Required design and handoff read. Public context and CLI contract agreed | Exercise multiple strategies, project revisions and faults |
| 4–6 | PARTIAL | deployment, fits, statistics at 624007e | Checked existing manifest and assignment interfaces | Connect simulated Linux observations, held-out fields and frozen analysis |
| 7–8 | PASS | audit and integrator at 624007e | Tracked diff clean. Baselines before source edits, `python3 -m unittest -v` 439 in 127.783s, 42 optional skips. `.venv/bin/python -m unittest -v` 439 passed in 148.094s | Baseline only. Reject pre-created future homes before any claim. Integrate, rotate review and export twice |
| Server | BLOCKED | All | No external activity | Independent build, enforcement, model and budget verification, external custody and separate authorization remain outstanding |

# A/B/C executor handoff · 2026-12-16 · 18:06 ART

| Gate | Status | Agents and local revisions | Command and observed evidence | Boundary and next step |
|---|---|---|---|---|
| 1 · External controller | PASS | Integrator f5678d8 aec9e3c 05d3ff6 | `.venv/bin/python -m unittest -v test_executor` and the four CLI phases documented in ARCHITECTURE.md. All 18 slots exist before dispatch. Drift, missing authorities and loss of a published report block reuse | Retain the caller's pin independently |
| 2 · Planning | PASS | Provider 2791145, integrator 5d3a500 bfc5f18 | `python3 -m unittest test_executor_provider test_executor` and both guarded exports. Normal scripts used 10 parsed turns each. Three billed transients per adverse cycle retried once with the same context. Invalid metadata remained pending | Only a disposable Codex JSONL executable, invented revision, usage and prices |
| 3 · Private files | PASS | Workspace dcedfc2, integrator 93ab9ab 600e240 | `python3 -m unittest test_executor_workspace` and 36 normal slots with failed calibration test, revision and passing child retest. Changed final edits invalidate credit | Fixed policy edits and trusted child fixtures only, same host user |
| 4 · Generated FITS | PASS | Mission 952f903, integrator 600e240 | `.venv/bin/python -m unittest test_executor_mission` and both seeds. A used raw pixels, B/C shared the stack. Only C rebuilt the runtime and selected signed probes from its evidence. Two empty blocks per seed. Independent checks included 84 offsets, 20 injections, wrong times, halves and centroid | Engineering behavior only. No telescope inputs or scientific inference |
| 5 · Accounting | PASS | Resources af42ba0, integrator bfc5f18 | `.venv/bin/python -m unittest test_executor_resources test_executor`. Seven limits, zero-cost denial, late receipt, cancellation and 18 scoped Linux observations. Scoring has a separate timer | CPU and RSS are sampled. Logical byte counts exclude integrity and journal traffic. No hard kernel guarantee |
| 6 · Recovery | PASS | Recovery 631e3f3, integrator aec9e3c 05d3ff6 | `python3 -m unittest test_executor_recovery` plus 10 abrupt controller exits, 2 worker exits and 8 reopens across exports. Rejected altered receipts and rollback of both local journal copies | Lost claims remain reserved. Replacing all copies and anchors together requires independent protection |
| 7 · Clean exports | PASS | Integrator fafa615, three cross-reviewers finished | Both commands below exported identical Python trees. Four cycles, 72 slots, 1,248 distinct grants across the four runs, 8 independent replays. All six paired blocks retained per contrast in every cycle | Repeat after any source change |
| Research | BLOCKED | All agents finished | No live provider, network, download, server activity or push. Real use always blocked | See Remaining server work below |

Start 17:24:53 ART. Verification-only cutoff 18:42:53. Hard stop 18:54:53.
All offline checks finished early. Five native agents worked in two waves.
Mission reviewed provider and workspace, resources reviewed recovery, and
recovery reviewed mission and scoring. All three rechecked the fixes.
The final change records evidence only.

### Final verification

Both clean exports used `fafa6155cd69af7d6d7224191ed7fa417a1261f9`.
Their 132 committed Python files had the same inventory SHA-256
`1d1817a94e7f9119a12155ee8398d34fab8613ceb371246c42dfaa4c470d90d1`.
Python 3.9.6, Astropy 6.0.1 and NumPy 1.26.4 were already installed.

| Check | Standard interpreter | Local venv |
|---|---|---|
| Baseline 5cc5e28 | 385 discovered, 31 skipped, 99.275 s | 385 passed, 101.698 s |
| Direct final | 439 discovered, 42 skipped, 215.200 s | 439 passed, 235.212 s |
| Clean export 101 | 439 discovered, 42 skipped, 191.080 s | 439 passed, 183.133 s |
| Clean export 202 | 439 discovered, 42 skipped, 157.979 s | 439 passed, 196.951 s |

```sh
python3 -m unittest -v
.venv/bin/python -m unittest -v
python3 -m benchmark
tmp=$(mktemp -d)
python3 -m bd demo --report "$tmp/report.json"
python3 -m bd replay --report "$tmp/report.json"
python3 -B -S verify_offline.py --science --seed 101
python3 -B -S verify_offline.py --science --seed 202
git diff --check 5cc5e28 HEAD
git diff --check
```

Preview returned 18 assignments in six orders. Offline replay matched the
fresh 523-byte demo. Each normal cycle had 378 claims, 18 fixture passes
and no unresolved work. Each adverse cycle had 246 claims, 5 controller
restarts, 3 billed retries, 8 fixture passes, 7 pending claims, 1 abstention,
1 missing result and 1 missing replay. The CLI fault profile alone omits
the two additional lost claims caused by the export driver's process exits.
Each report was checked before resume, reopened twice, then checked again.
The audit disabled subprocesses and participant observations during those
four reads. Both seeds matched on all exported counters. Local observations
are lower bounds across lost intervals and incomplete totals remain unknown.

## First 30 minutes · 17:54:53 · 2026-12-16 ART · harness-abc c70ecf5

| Gate | Status | Agents and SHA | Commands and counts | Gap and next step |
|---|---|---|---|---|
| 1–6 | PASS | Integrator 05d3ff6, all five agents finished, three second reviews complete | `python3 -m unittest -v` discovered 439 in 215.200 s with 42 optional skips. `python3 -m benchmark` returned 18 slots in six orders. New `python3 -m bd demo` and `python3 -m bd replay` matched. Both `git diff --check` and the base comparison passed | Finish direct venv suite and repeat export checks |
| 7 | PARTIAL | Integrator 0531426 | `python3 -B -S verify_offline.py --science --seed 101` passed 437 checks in the venv, 378 normal and 246 adverse claims. Seed 202 passed both earlier suites | Both earlier exports predate two further tests. Use the final committed revision for both seeds |
| Server | BLOCKED | No active agents | No host or provider attestation | No research authorized |

Wall clock start 17:24:53. Verification only from 18:42:53. Absolute stop 18:54:53 ART.

## Review and publication milestone · 17:50 ART · harness-abc 05d3ff6

| Gate | Status | Agents and SHA | Commands and evidence | Next step |
|---|---|---|---|---|
| 1–4 | PASS | Integrator 05d3ff6, mission and recovery reviewers bfc5f18 | `.venv/bin/python -m unittest -v test_executor` passed 16 at aec9e3c. The additional `test_executor.ExecutorTests.test_replaceable_turns_and_rollback_through_controller` passed with 18 billed abstentions. Reviewers independently repeated all CLI phases for both seeds and the revised calibration and displacement cases | Confirm final clean exports |
| 5–6 | PASS | Resources reviewer bfc5f18, integrator aec9e3c | 21 focused checks plus 18 crash and exhaustion scenarios reopened twice. Guarded `verify_offline._integrated` at 0531426, seed 101, 378 and 246 distinct grants. Two reopens and two replays each. Five controller exits and one worker exit in the adverse cycle | Publication now distinguishes interrupted output from deleted evidence. Rerun with that commitment |
| 7 | PARTIAL | Integrator 0531426 and 05d3ff6 | `python3 -m benchmark`, `python3 -m bd demo`, `python3 -m bd replay`, `git diff --check 5cc5e28 HEAD` passed. 18 assignments, 6 orders, fresh 523-byte report. First exports predate the publication fix | Repeat both suites and both committed exports on the final Python revision |
| Real use | BLOCKED | All five component agents and three independent cross-reviews finished | Simulated or absent host proof cannot authorize a workload | Separate server work is listed below |

Start 17:24:53, verification only 18:42:53, hard stop 18:54:53 ART.

### Remaining server work

A separate, explicitly authorized project would still need all of the following.

1. Freeze the actual raw corpus, common brief, tasks, hidden labels, controls,
   scoring code, dependency and image digests, tool registry, repetitions,
   assignment seed and rerun policy with independent custody. Review statistical
   power separately. Generated deliveries and fixture thresholds have no role
   as research inputs.
2. Independently attest the resolved GPT-6.3 Astra snapshot, backend, CLI
   binary, effective settings, context, cache policy, service tier, absence
   of fallback and any internal retries. Bind billable usage to action IDs,
   sessions and an externally enforced tariff. There is no credential or live
   provider path in this executor.
3. Provision disjoint Linux identities, namespaces, mounts, fresh homes,
   caches and scratch space. Verify read-only inputs, image allowlists,
   network denial, process containment and absence of checkout, histories,
   operator state, other sessions and evaluator data. Audit the actual shared
   coding toolchain and B/C permissions in that environment.
4. Supply a trusted collector, independent clock and fresh attestations
   tied to each assignment. Prove cgroup v2 memory, CPU rate, swap, process
   and kill controls. Enforce cumulative CPU, wall, GPU allocation, bytes,
   tokens and cost externally. Account for startup, orchestration, failed
   calls, transfers and crash intervals across the whole process tree.
   Test cancellation, orphan cleanup and quota breaches under those controls.
5. Store the manifest pin, receipt anchors and final publication commitment
   under separate rollback-resistant custody. Reconcile uncertain work with
   the external broker before releasing holds. Independently reproduce the
   evaluator, calibrate controls on withheld tasks, audit paired denominators
   and missingness, and obtain authorization before any research activity.

## Integrated executor milestone · 17:42 ART · harness-abc 5d3a500

| Gate | Status | Agents and SHA | Command and evidence | Next step |
|---|---|---|---|---|
| 1–4 | PARTIAL | Integrator f5678d8, 93ab9ab, 600e240, 5d3a500 | `.venv/bin/python -m unittest -v test_executor test_executor_provider` passed 18 tests, including one complete A/B/C block with three charged transient replies and 15 cancellations | Repeat clean and interrupted cycles after fixes |
| 5–6 | PARTIAL | Independent reviews by mission, resources and recovery | `.venv/bin/python -m unittest test_executor test_executor_workspace` passed 18 at 93ab9ab. Fixed rejection and exhaustion loops, lost edits, interrupted setup, incomplete source freeze, calibration and misplaced detections | Recheck durable proofs and accounting under the full executor |
| 7 | PARTIAL | Integrator b586a4c | Direct guarded `verify_offline._integrated` development run at seed 101 before review fixes. 378 normal claims, 249 adverse claims, 5 abrupt exits, 7 pending. Two reopens and two replays per cycle | New retry semantics remove one synthetic control call per retry. Export both seeds from the updated committed tree |

Deadline 18:54:53 ART, verification only from 18:42:53. No server work.

## Executor milestone · 17:35 ART · harness-abc af42ba0

| Gate | Status | Agents and SHA | Reproduction and evidence | Next step |
|---|---|---|---|---|
| 2–4 | PARTIAL | provider 2791145, workspace dcedfc2, mission 952f903 | `.venv/bin/python -m unittest -v test_executor_provider test_executor_workspace test_executor_mission` groups passed 4, 10 and 7 checks separately. Direct prepare and drive smoke on seed 101 used 3 assigned slots, 21 actions each, with receipt-only reopens | Verify all orders and blind scoring |
| 5–6 | PARTIAL | resources af42ba0, recovery 631e3f3 | `python3 -m unittest -v test_executor_resources test_executor_recovery` groups passed 7 and 9 separately, also under the venv. Includes 20 publication interruptions | Exercise integrated process loss and replay |
| 1, 7 | PARTIAL | Integrator, working tree after af42ba0 | Three distinct sessions, C runtime digest only on C, no external calls | Complete CLI, faulted exports and independent review |

Start 17:24:53, verification window 18:42:53–18:54:53 ART. Both agent waves finished their initial modules.

# Offline executor sprint · 2026-12-16 ART

Wall clock start 17:24:53 ART. Verification and handoff only from 18:42:53.
Absolute stop 18:54:53. Local harness-abc at 5cc5e28. Older dates below
are historical. Three concurrent agent slots, two waves. No external access.

| Gate | Status | ART and revision | Owner and command | Evidence and next step |
|---|---|---|---|---|
| Baseline | PASS | 17:27, 5cc5e28 | Integrator, `python3 -m unittest -v`, `.venv/bin/python -m unittest -v` | 385 discovered in 99.275 s, 31 optional skips. All 385 passed in 101.698 s in the venv |
| 1, 7 | PARTIAL | 17:27, 5cc5e28 | Integrator, `git branch --show-current`, `git rev-parse HEAD` | Base confirmed. Build frozen controller and two clean exports |
| 2, 3, 4 | PARTIAL | 17:27, 5cc5e28 | Provider, workspace and mission agents | Interfaces agreed. Implement and cross-check via controller |
| 5, 6 | BLOCKED | 17:27, 5cc5e28 | Resources and recovery queued | Second wave needs free agent slots |

# Offline engineering sprint · 2026-12-16 Buenos Aires (UTC−03:00)

Start 16:13:43. Reserve 17:33:43–17:43:43 for final verification and handoff.
Hard stop 17:43:43. Clean local harness-abc base 808f0fc. All older deadlines
and readiness assessments below are historical. No live path is authorized.

| Gate | Status | Revision | Reproduce | Evidence | Residual risk and next step |
|---|---|---|---|---|---|
| 1 · Scoring | PASS | 9ef6812 9e7d633 db3b8cc | `python3 -m unittest test_evaluator test_classification test_simulation test_offline_replay` | 30 checks including 24 classification, control and replay combinations, temporal ordering and all missing slots | Retain earliest valid times, all submitted alarms, paired denominators and censoring in new domains |
| 2 · Time and budgets | PASS | 2cf2683 7a149de 50f2f09 3300398 7aa2427 9369489 | `python3 -m unittest test_trial_clock test_spending test_agent_limits test_channel_review test_dispatch_ledger test_durable_review` | 36 checks including identical participant charges at 0 and 121 s verification, seven limits and process cleanup | Closing counters now agree across receipt failures. Verify Linux host limits separately before any future use |
| 3 · Freeze and provider | PASS | f4e53f0 d846802 baf29cc 5a98e0d 749916b e2b65f2 4e35afb | `python3 -m unittest test_campaign test_snapshot test_preflight test_codex_runtime test_codex_transport test_transport_receipts test_transport_abort test_freeze_review test_claude_transport` | 69 checks including identity, settings, context, registry, cross-trial reuse and timeouts | Only synthetic evidence, invented dated revision and fake executables. Keep both adapters disabled |
| 4 · Common agent and recovery | PASS | 5a17260 539cf10 20aa460 906115d 90eeaf2 229f094 c5b2976 | `python3 -m unittest test_agent_session test_agent_isolation_review test_agent_recovery_review test_coding_review test_offline_campaign test_rollback test_durable_integration` | 41 checks in this group. Reproduced and fixed five coordinated pre-seal changes. C follows either sign of the evidence | Keep durable heads and pins under independent custody. Coordinated replacement is outside the trust model |
| 5 · Synthetic mission | PASS | 90a7427 b9099a5 ca7eac3 9c1d1e8 8f5eef3 c4a422b | `.venv/bin/python -m unittest test_archives test_archive_contract test_acquisition test_mission_tools test_mission_check test_mission_review` | 25 checks including 84 spatial controls, reversal, both four-day shifts, halves, centroid, exclusions, empty scenes and 20 pre-background injections | Generated ephemerides and FITS only. Any new product format needs separate validation |
| 6 · Review and exports | PASS | 56136c4 | `python3 -B -S verify_offline.py --science --seed 101` and repeat with `--seed 202` | Two matching committed exports. Each passed 385 tests in the guarded environment. Four coding cycles verified twice. Three independent reviewers completed | Re-export after any source change. No live readiness claim |

## Verification and handoff

The last tested Python tree is `56136c4a298e48f86e8d41e1693f71a61f0b7304`.
The closing change to this file records results only. Both temporary exports
contained 116 committed regular Python sources, with the same SHA-256
`18c95f4b8bb2a36e70b83c5e04e5a8ceb99d6c85a86e1451c4067f755c01beaa`.
They used Python 3.9.6, Astropy 6.0.1 and NumPy 1.26.4, an empty temporary
home, Python network audit hooks and disabled Astropy downloads.

| Run | Standard Python | Local environment |
|---|---|---|
| Before edits at 808f0fc | 239 discovered, 10 optional skips, 47.606 s | 239 passed, 52.889 s |
| Direct after integration | 385 discovered, 31 optional skips, 137.989 s | 385 passed, 117.185 s |
| Clean export 101 | 385 discovered, 31 optional skips, 104.817 s | 385 passed, 122.401 s |
| Clean export 202 | 385 discovered, 31 optional skips, 112.268 s | 385 passed, 144.265 s |

```sh
python3 -m unittest -v
.venv/bin/python -m unittest -v
python3 -m benchmark
tmp=$(mktemp -d)
python3 -m bd demo --report "$tmp/offline.json"
python3 -m bd replay --report "$tmp/offline.json"
python3 -B -S verify_offline.py --science --seed 101
python3 -B -S verify_offline.py --science --seed 202
git diff --check 808f0fc HEAD
git diff --check
```

The direct preview validated 18 assignments. The 523-byte demo report was
created in a new temporary directory and replay matched. Both committed
exports also repeated the preview and demo replay. The older fixed checks
covered 18 arithmetic and 18 sky checks per seed, with zero credited
trials because primary provider limits remained unmeasured.

The integrated coding exercise ran a clean cycle and a faulted cycle per
seed, 72 slots in all. Every cycle persisted the 18 assignments before the
first grant and covered all six orders. C used measured probes 0, +2, −2
and then followed +4 for 101 or −4 for 202. Each snapshot verified twice.
Clean cycles had 324 distinct action IDs, 216 synthetic price units and no
unresolved actions each. Each adverse cycle had 240 distinct action IDs,
three recovered sessions, two charged retries, seven unresolved actions,
one omitted result and one missing replay. Nine slots met the fixture rules.
The 136 units for completed scripts exclude other confirmed expenses.
Controller totals retain known costs for missing scores and stay undefined
when unresolved work prevents reconciliation. These counts test software
behavior only.

The integrated double edits and tests bounded arithmetic expressions.
The FITS challenge and fake planner transport are separate offline checks.
The host uses one OS user. Worker memory is sampled at message boundaries
and exit. Data accounting covers raw inputs and pipe traffic. GPU usage
is zero by construction. Tokens and prices are invented. Future work needs
independent custody of pins and ledgers, host isolation and hard Linux limits,
real identity and usage attestations, and separate authorization. Neither
adapter is enabled. No live experiment or scientific result is implied.

## Engineering journal

- 17:15:42 ART · The second clean export finished. The six offline gates have
  evidence. Both exported manifests match. The final handoff changes this
  development record only. All work remains local on harness-abc.

- 17:02 ART · Both interruption matrices passed at c5b2976. Run
  `python3 -B -S -c 'from stress_recovery import matrix; print(matrix(101), flush=True); print(matrix(202), flush=True)'`.
  Each seed tested 80 worker interruptions across 16 operations, with
  1,024 distinct dispatches and 2,336 receipt redeliveries. A prepared
  operation ran once. Claimed or lost work remained pending. A recorded
  result or settled charge recovered without redispatch. Every known
  receipt was submitted twice more across ledger reopenings. No extra
  charge or grant was accepted.

- 17:01 ART · The accounting reviewer reran all seven recovery review tests and
  six C receipt interruptions on both sides of publication. Measured CPU and
  input and pipe bytes matched the totals through exit. The science reviewer
  reran eleven tests including coordinated transcript edits. Four valid
  sessions kept 12 synthetic price units each. Eight altered closing charges
  failed. The freeze reviewer independently exercised 18 empty-scene sessions
  with seed 301, two replays, no pending work and zero validated detections.
  Earlier cross-reviews covered the evaluator and clock, campaign and provider,
  acquisition and mission tools, private workspaces and recovery.

- 16:59 ART · Review of recovery and accounting found missing CPU and traffic
  when publication of a receipt failed before the independent head changed.
  Also reproduced inconsistent costs on a changed closing record. Seven
  failing subcases now pass at 9369489. A concurrent test run also exposed
  a one-second fake CLI timing race. 4e35afb separates expiration before
  output from the full one-second wait after both pipes close. Both suites
  then passed 384 tests each with 31 optional skips only on standard Python.
  The independent reviewer also found that a simultaneous context and
  checkpoint change could pass isolated pre-seal assessment. The final
  snapshot pin was unaffected. Reproduced five variants, then verified
  c5b2976 with 21 passing tests across test_coding_review,
  test_offline_campaign and test_agent_recovery_review. Rechecking with
  the original reviewers and the two-seed interruption matrix.

- 16:43 ART · The initial seed 101 export at 234f9e1 passed 347 tests per
  interpreter with 31 optional standard skips. It predates the next fixes.
  Independent adversarial integration reviews reproduced stale input,
  changed retry, mutable descriptor, mixed C histories, invented reductions,
  checkpoint readback and interrupted projection failures. Fixed at 6a516ff,
  1ef66e4 and 95d815a. The 30-test integrated group passed, followed by all
  eleven isolation checks after adding two explicit drift regressions.
  906115d deducts the editor and retry calls before C's first private plan.
  Confirmed the 56 versus 52 token discrepancy first, then 27 checks passed.
  Additional interruption testing and both final exports remain open.

- 16:35 ART · Three native reviewers reproduced timing, aliased replay,
  changed executable, excess context, rollback, resource rounding and mutable
  input failures. Rechecked the fixes. Three independent reviews of the
  integrated path are underway. A preliminary committed export is running.
  `python3 -m unittest -v test_offline_campaign` passed four tests. The
  standalone exercises also replayed both adverse seeds and 18 empty-scene
  abstentions. A and B have the same editor and arithmetic operations as C.
  The provider is a deterministic offline double. Its editing language is
  bounded arithmetic, with no shell, model text or general Python execution.
  Worker RSS, thread and worker CPU, input and channel bytes, fake tokens and
  fake price units have separate counters. Host enforcement remains untested.

- 16:18 ART · Baseline completed before edits. Three parallel engineering
  lanes cover evaluation and synthetic science, provider and freeze, and
  recovery and accounting. Integrator owns controller, common agent and Git.
  The initial false timeout and binary scoring regressions were reproduced
  before correction. This section tracks software checks on invented inputs.

---

# Offline acceptance · 2026-12-16 ART

Base `83e7ee2` with `7fed475` criteria. Local work only. Final integration from 13:35:25 and hard stop at 13:45:25. On resume check the clock, branch, changes and log before continuing. Historical instructions below do not apply.

| Gate | Status | ART | Commit | Reproduce | Evidence | Risk and next action |
|---|---|---|---|---|---|---|
| 0 | PASS | 12:50:30 | 893673a 92b379d | test_offline_replay test_evaluator test_simulation | 22 pass and 320 mixed missing-result patterns across five seeds | Unsigned records. Use the stress check below to reproduce |
| 1 | PASS | 12:51:05 | 631871f 8a49b11 47a1e06 fd9190e | test_binding_faults test_domain test_runtime test_recovery | 27 tests covering protected arguments, domain drift and handler signatures | Freeze closures, dependencies and trusted instrumentation before reuse |
| 2 | PASS | 12:54:54 | edf95a4 fca915c 2cb6e05 6988566 e51a8b5 c2e1c1a | test_transport_abort test_transport_receipts test_codex_transport test_codex_runtime | 27 pass including pre-spawn cancellation, stdout EOF and stderr overflow | Fake planner only. Keep disabled until revision, settings and hard limits can be verified |
| 3 | PASS | 12:51:42 | 170f648 649a8b7 fd9190e b938d5c | test_runtime test_planning test_adaptive test_dispatch_faults test_domain test_recovery | 36 pass plus 48 trials, 212 actions restarted and reconciled twice | Unknown outcomes require the original receipt. See restart stress check |
| 4 | PASS | 12:51:05 | 863b74e 065b8ea aab94e2 3ad4044 8c738c1 2e9d060 | test_sky_worker test_sky_pipeline test_synthetic_sky test_synthetic_fits | 29 guarded checks including control-positive and noisy scenes | Toy noise model. Validate additional geometry independently before extending |
| 5 | PASS | 12:51:05 | 9c810c1 b68bf6f 3a21e46 5164066 fd9190e dae524d 26f5005 fc5eeda 3f4b91e | test_measured_faults test_measured_replay test_measured_sky test_controller test_controller_faults test_controller_boundary | 31 pass including cross-slot mutations, partial output and rehashed C state | Shared OS user. Require external isolation and hard caps before any future campaign |
| 6 | PASS | 12:54:54 | 3f4b91e | python3 -B -S verify_offline.py --science --seed 101 and repeat with --seed 202 | Two identical 72-source manifests. Each ran 230 tests twice, 10 standard skips and zero guarded skips. Three independent reviewers completed | Offline acceptance only. Repeat both exports after Python changes. No launch authorized |

## Follow-up · optional Claude Code planner

After the seven gates above, `46d91a6` extracted the shared CLI boundary
and `a38b644` added the [Claude planner](ARCHITECTURE.md#planner-adapters).
The 27 original Codex boundary tests and nine new Claude tests passed.
The latter include a claimed C action, a synthetic tool and replay, plus a
restart with missing cache counts and the full reservation still pending.

Repeated both guarded exports below at `a38b644`. Each discovered 239 tests,
skipped ten optional checks in the standard pass and passed all 239 with
the scientific dependencies. Preview, demo replay and both synthetic process
checks passed for seeds 101 and 202. Both 75-source manifests had SHA-256
`2fbe25778b7e7ac61912e03f22b6b93d24c94bd9cb67776600de3c873a03d169`.
Only fake planners received prompts. Live Claude authentication, actual
receipts, isolation and spending limits remain unverified. The original
A/B/C configuration and its server launch restrictions are unchanged.

## Reproduce this block

The table's module lists are arguments to `python3 -B -S -m unittest -v`.
Use the guarded commands below for full coverage including FITS and geometry.
The script requires a local POSIX checkout, Git and Python 3.9 or later.
The optional pass uses the existing `.venv/bin/python` with NumPy and Astropy.
No dependency installation, credentials or network access are needed.

```sh
git branch --show-current
git rev-parse HEAD
git diff --check 7fed475 HEAD
python3 -B -S verify_offline.py --science --seed 101
python3 -B -S verify_offline.py --science --seed 202
```

Each invocation reads regular Python blobs from the committed root and
`harness/` only. It verifies its own bytes, prints a reproducible source manifest
hash and runs in a new temporary directory without repository history. A
documentation-only commit changes the revision but not the Python manifest.
The standard pass disables site packages. The optional pass disables Astropy
internet access and automatic IERS downloads before discovery. A Python audit
hook rejects network operations in the verification interpreter. This is a
regression guard, not an operating-system sandbox. All child executables are
trusted local fixtures. Omit `--science` if no local dependencies exist.
Use `-v` to see individual tests.

The script also checks the canonical benchmark preview against the requested
seed, runs the offline demo and replay at a new temporary report path, verifies
the arithmetic simulation, and verifies two measured cycles. The extra image
cycle uses an injection on odd seeds and an empty field on even seeds. Both
conditions also run inside the suite. No reports survive cleanup. Times and
session IDs are deliberately different between exports.

## What the checks establish

- **Replay.** `offline_replay.verify_cycle` drops only missing placeholders before
  reaggregation, compares the entire summary and checks capabilities against
  the scripted schedule. The result denominator is always 18. A missing arm
  or cycle cannot turn into an observed zero-cost attempt.
- **Contract and dispatch.** C accepts trusted, named Python implementations.
  Domain, method, handler, input, policy and protocol identities bind a
  checkpoint. Freeze imported dependencies, closure configuration and any
  execution instrumentation separately. Old bindings are incompatible.
  A prepared action is claimable once. After a claim, a lost acknowledgment
  requires the original action and receipt. A crash after claiming but before
  external execution cannot be distinguished from a lost result. There is no
  blind retry, cost reset, or authenticated rollback protection.
- **Planner.** `codex_transport.py` is an opt-in single-turn structured planner.
  It is separate from a coding agent. Only local help was inspected for CLI
  options. Tests use disposable executables with invented JSONL and empty
  homes. No local workflow enables this transport. The separate legacy demo's
  optional OpenAI path is never selected by these checks. Actual authentication,
  supported configuration keys, resolved revision, observed settings and
  usage remain unverified. Missing identity blocks a proposal. Unknown cost
  stays reserved. The token check is post hoc and cannot enforce a live cap.
- **Adaptive fixture.** `sky_task.drive` uses an invented deterministic policy.
  A failed nominal prediction leads to two neighboring measurements and a
  choice based on their signal-to-noise ratios. Incomplete coverage, lost
  context or insufficient evidence can lead to abstention. This exercise is
  separate from the fixed two-measurement process check.
- **Image operations.** `project.v1`, `mask.v1`, `background.v1` and `stack.v1`
  run on generated pixels with supplied directions and times. Tests compare
  the tangent projection to local Astropy WCS, preserve pixel types through
  temporary FITS files, and check masked median/MAD subtraction, integer
  shifts and 3×3 aperture sums. Flux and uncertainty are in ADU. Their ratio
  is dimensionless. The noise estimate excludes photon statistics and
  covariance from the fitted background. Thresholds are fixture constants.
- **External controller.** `measured_cycle` and `measured_sky_cycle` launch
  trusted serial workers under isolated Python interpreters, distinct homes,
  caches and workspaces, minimal environments and per-arm code allowlists.
  Each receives the same raw task input through an unlinked read-only file
  descriptor. A performs direct calculations. B and C use identical tools.
  C additionally records its own validated decisions and costs. The image
  oracle recomputes flux and uncertainty from the generator's fixed pixel
  centers. It holds the injection label separately. Both sample positions
  are mandatory even if the control is positive.
- **Accounting.** The controller reports monotonic elapsed seconds, its own
  thread CPU and per-child user plus system CPU from `wait4`. Shared setup is
  separate. The observer counts one launched process attempt per assignment,
  including failed workers. The image script makes two internal mock calls
  (four simulated tokens), the arithmetic script one (two simulated tokens).
  No real provider consumption is inferred. C requires one additional token
  of reservation headroom for a zero-use local tool. Wall time is bounded at
  collection and rechecked after cleanup. CPU overruns are checked afterward.
  Memory, GPU, data volume, actual token totals and monetary costs stay unknown.
  A valid fixture report therefore cannot count as verified completion.
- **Trust.** Measured replay rebuilds blinded scoring, event summaries and
  paired denominators without invoking a worker or provider. It checks the
  original C state commitment, not the deleted private checkpoint itself.
  Hashes detect inconsistencies, not coordinated rewrites. Processes share an
  OS user. Host filesystem and network isolation, enforceable resource caps,
  a pinned live environment and external authorization remain prerequisites
  for any future campaign. None of these checks authorizes a live run.

## Additional missing-result stress check

This optional check removes 0, 1, 3 or 6 results independently per arm.
Each selection is a prefix of that arm's block order.

```sh
python3 -B -S - <<'PY'
import itertools, json
from benchmark import preview
from simulation import simulate
from evaluator import aggregate
from offline_replay import verify_cycle
count = 0
for seed in (0, 7, 101, 202, 2**32-1):
    jobs = preview(seed)["assignments"]
    valid = simulate(seed)
    for a, b, c in itertools.product((0,1,3,6), repeat=3):
        lost = set()
        for arm, n in zip("ABC",(a,b,c)):
            lost.update(j["workspace"] for j in jobs if j["arm"] == arm and j["block"] < n)
        scores = {r["workspace"]:{k:v for k,v in r.items() if k not in ("workspace","arm","block")}
                  for r in valid["summary"]["trials"] if r["workspace"] not in lost}
        saved = dict(valid, summary=aggregate(jobs,scores))
        verify_cycle(json.loads(json.dumps(saved)), seed)
        trials = saved["summary"]["trials"]
        assert len(trials) == 18
        assert {r["workspace"] for r in trials if r["success"] is False} == lost
        count += 1
print(count, "verified mixed omissions")
PY
```

## Restart stress check

This optional matrix rebuilds each trial after preparing, claiming and
performing work. It delivers every receipt twice, then compares the full
record sequence and final state with an uninterrupted reference.

```sh
python3 -B -S - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from harness.planning import Policy
from harness.runtime import Runtime
from ledger import digest
from sky_task import OffsetPlanner, SkyDomain, drive
from synthetic_sky import make_scene, sky_tools

def snapshot(r):
    return (r.status, r.steps, r.remaining, r.stop_reason, r.context, r.result, r.records)

actions = 0
for seed in (0, 7, 17, 2**32 - 1):
    for dx in (None, -4, 4, 0):
        tools = sky_tools(make_scene(seed, flux=55., injected=dx is not None, dx=dx or 0))
        planner = OffsetPlanner(tools.input_sha256)
        for bound in (1, 512, 4096):
            with TemporaryDirectory() as tmp:
                def load(name='restart', resume=True):
                    return Runtime(Path(tmp)/name, 'test', digest('policy'), tools, 32,
                                   Policy(5, bound, 3), domain=SkyDomain(), resume=resume)
                reference = load('direct', False)
                drive(reference, planner)
                r = load(resume=False)
                while r.status == 'ready':
                    assert r.prepare_next()
                    r = load()
                    request = r.claim_prepared()
                    r = load()
                    assert r.status == 'pending' and r.claim_prepared() is None
                    p = request.payload
                    if request.kind == 'plan':
                        answer, cost = planner.propose(p['context'], request.tokens, completed=r.steps)
                        call, args = 'submit', (request.action, cost, answer)
                    else:
                        answer = tools.execute(p['name'], p['arguments'])
                        call, args = 'reconcile', (request.action, 0, {'result': answer})
                    assert getattr(load(), call)(*args)
                    assert not getattr(load(), call)(*args)
                    actions += 1
                    r = load()
                assert snapshot(reference) == snapshot(r)
print(48, 'restored trials', actions, 'individual actions')
PY
```

## Independent engineering review

Replay owned the missing-result fix and the process controller. Astro owned
synthetic images and the worker. Transport owned the opt-in planner. The
integrator owned domain contracts, C scheduling, the external image oracle,
measured replay, verification and local commits. Cross-checks included Astro
on replay integrity, process isolation, interrupted claims and CLI failures,
Transport on implementation binding, cross-cycle contamination and measured
images, and Replay on domain drift, synthetic metadata, CLI receipts, measured
replay and the clean exporter. The journal records failures and retests.

## Block 2 journal

- 12:54:54 · Clean check 2 at 3f4b91e matched the first 72-source manifest (139cb8e045b9f7ac136914712774b3679f60977d6fd5624688ace4abd1056978). Seed 202 arithmetic and empty-image checks had 18 workers each and zero verified outcomes. Image totals in seconds were 2.133 wall, 1.937 worker CPU and 0.166 controller CPU. The guarded and standard suites, preview, demo, replay and full diff check passed again. All gate reviews closed. No pending actions or active agents. Development ends here. Any future research requires separate direction from Fran.

- 12:53:08 · Clean check 1 at 3f4b91e exported 72 sources, SHA-256 139cb8e045b9f7ac136914712774b3679f60977d6fd5624688ace4abd1056978. Python 3.9.6, Astropy 6.0.1 and NumPy 1.26.4. Both suites passed, demo replay matched. Seed 101 arithmetic and injected image checks had 18 workers each. Image totals in seconds were 2.172 wall, 1.964 worker CPU and 0.169 controller CPU. Zero verified outcomes as required.

- 12:51:42 · Repeated 48 trials covering four seeds, four injection conditions and three byte bounds. Recreated state at each action boundary and redelivered all 212 receipts. Final records, balances and outputs matched uninterrupted references. All three independent agents completed their final reviews.

- 12:51:05 · Replay reviewed the guide and demonstrated that duplicate state was rejected after rehashing the individual receipt as well. Strengthened the regression to assert the specific duplicate-state error. All four measured fault tests passed. Repeating both full clean verifications with that test included.

- 12:50:30 · Replayed 320 combinations of mixed losses across seeds 0, 7, 101, 202 and 4294967295. Every missing assignment remained a failure. Transport rechecked the original three receipt swaps, Astro reran 29 cancellation and controller checks and rejected additional swaps across all three arms.

- 12:49:39 · Added current, self-contained reproduction commands and a trust-boundary guide above the historical notes. Seed 101 is running against fc5eeda. Independent rechecks of the final receipt and cancellation fixes are in progress.

- 12:49:24 · Transport demonstrated three cross-slot permutations that survived recomputation of the global checksum. Sessions now derive from a cycle nonce and unique slot. The controller records a separate per-slot hash of the accepted packet. The verifier rejects all three permutations. Reran 31 tests.

- 12:49:10 · Astro reproduced five remaining CLI failure cases. Rechecked cancellation before process creation, preserved unambiguous completed usage across diagnostic overflow, and corrected the disposition on late invalid schema. All 27 planner checks passed. Earlier clean export 8069f3a passed 226 checks but preceded these final changes.

- 12:46:05 · Verification now exercises measured arithmetic replay plus an injected scene on odd seeds or a control on even seeds. Started the first integrated export and checked the complete tracked change set for whitespace errors.

- 12:45:51 · Integrated the same measured controller with generated scenes. A uses raw arrays and a direction-vector calculation. B and C use identical versioned tools. The controller replays the known pixel centers independently. Thirteen boundary and integration tests passed after the last metadata corrections.

- 12:45:36 · Astro reproduced a control-positive early stop and nine cases of inconsistent validation before fixing them. Six worker tests passed. All nine issued synthetic process checks completed, including the control-positive scene. The maximum cross-implementation difference was below 1e-7.

- 12:44:37 · Replay placed the injected signal on the control track and found C stopped before its nominal measurement. Added the explicit continue rule. It resolves the prediction and allows the next mandatory step within the same policy limits. Running measured image parity and recovery regressions.

- 12:42:10 · Replay found a valid post-receipt crash that could not replay and six inconsistent snapshots that passed. Preserved the receipt and charges on cleanup failure, bound shared preparation, rejected reused C states and checked timing constraints against status.

- 12:41:34 · Transport reproduced eight failed assertions across mutable requests, validation replacement, keyword mismatch and forged C histories. Detached payload views, pinned active validation and verified exact scripted charges and tool arguments. Rerun of 57 checks had only the optional FITS skip. Extending the matched controller to generated images with Astro and Transport.

- 12:39:57 · Replay found late cancellation and timeout races. Reproduced four failures, enforced a final pre-return deadline check and retained valid measurements after stdout EOF. Transport independently challenged C payloads, signatures and the exact worker script. Eight new assertions failed before fixes.

- 12:38:55 · Astro added six replay regressions with checksums recomputed after mutations. Measured replay rechecks each assignment, request hash, telemetry and blinded score. Further audit challenged individual C charges and cancellation races. Final verification remains pending.

- 12:36:35 · Replay demonstrated an unintended pass with preview seed 42 and requested seed 13. Confirmed rejection after fixing seed validation. Added a source manifest, verifier self-check and process-local DNS/socket audit guard. Development-only measured-cycle replay is under test.

- 12:36:00 · Transport reproduced four further controller failures. Added per-cycle randomness, mode and byte checks, and C pre-admission accounting for the one-token refundable tool hold. Replayed 18 prior receipts against a new cycle and rejected all of them.

- 12:35:43 · Replay independently verified the 23 image checks with all downloads disabled and reproduced three lost CLI receipts. Moved turn validation after process exit handling to retain completed usage and avoid a zombie cleanup race. All 22 fake CLI checks passed.

- 12:34:09 · Astro reproduced signed seed aliasing and loss of mixed pixel types in FITS. Persisted a type mask and verified the whole scene hash. Guarded suite now covers 23 sky tests. Transport found additional process boundary cases.

- 12:32:50 · Transport integrated two fake JSONL turns, real C claims, semantic rejection, missing usage and replay. Replay identified completed-turn telemetry loss and two image representation edge cases. Reopened these gates pending regression checks.

- 12:32:05 · Astro rechecked the earlier fixes and exposed four more issues. Reproduced five assertion failures and three exceptions. Bound the session digest to the unique slot, checked file link counts, distinguished creation failures from unknown CPU after launch and rejected invalid timing.

- 12:31:54 · Replay reproduced ambiguous same-line lambdas and an inert Registry.validate allowing stale input. Added regressions, rejected both and bound registry dispatch code. Changed class-level simulation fault injection to named implementations to exercise the charged tool phase under stricter admission.

- 12:29:39 · Replay delivered the serial controller. Astro found malformed reports, swapped C state and missing attempt counts. Owner reproduced seven assertions and corrected them. Child wait4 and controller thread CPU are separate from scripted tokens. Unmeasured caps remain unknown.

- 12:29:30 · Transport independently tested B/C tools on four generated scenes as arrays and local FITS. Switching only the two reported signals reverses the selected direction. A fresh isolated interpreter replayed the checkpoint with provider and tools disabled.

- 12:29:21 · Astro challenged dispatch and found eight malformed-ID errors and one stranded planning reservation. Reproduced failures, enforced ownership and pre-dispatch cost checks, then reran successfully. Additional review probed 144 synthetic combinations.

- 12:26:50 · Independent domain review reproduced inherited implementation pin and foreign references. Fixed concrete method and operation binding. Adaptive audit found insufficient planner allowance and invalid receipt identity handling. Awaiting regression cases.

- 12:26:10 · Prepared work can be claimed once. A claimed action with unknown outcome still requires the original receipt. Early exit on missing context prevents repeating attempts.

- 12:26:02 · Transport reviewer found invalid projections and overflow. Fixed and reran with networking disabled. Astro reviewer identified missing process receipt checks for the controller.

- 12:24:30 · Astro reviewer caught blank IDs, zero usage and stderr conflicts. Transport reviewer found domain implementation, reference scoping, partial context, and numeric corner cases. Regression fixes in progress.

- 12:23:13 · Independent reviewer tested each single loss, all arms absent separately and 132 malformed placeholders. Reproduced forged traces for all three arms, corrected and retested.

- 12:22:40 · Local help only. No real provider. Replay reviewer reproduced a capability event swap on A. Correct before acceptance.

- 12:22:01 · Transport owner now reviews domain drift and sky inputs. The generic runtime stores validated predictions via deterministic JSON. Hidden generation labels are never sent to the planner.

- 12:21:45 · Astro fixed repeated rounded positions and nonpositive noise. Guarded environment sets data.conf.allow_internet and iers.conf.auto_download to False before test imports. Astro reviewer now challenging replay and fake transport.

- 12:19:10 · Runtime v4 moves integer prediction and result checks to the paired fixture. Runtime rejects old bindings. Concrete adapters pin source digests, while trusted generic registry callers must supply the implementation digest.

- 12:17:47 · Regenerated missing scores via aggregate and compared entire saved summary. Missing rows preserve denominators. Reproduced baseline failure first.

- 12:17:07 · All test module names in the table use python3 -S -m unittest -v unless otherwise noted. Three independent native agent slots active. No real workloads.

---

# Offline engineering log

All times ART (UTC−03). Synthetic software checks only. Never launch a trial
from this log. Keep research artifacts outside this workflow. Resume by checking
the clock, branch, local changes and latest commit, then rerun the recorded tests.
The latest handoff supersedes the earlier milestone notes below.

## 2026-12-16 00:13 ART · Local handoff

Engineering stopped early after integration. The three agents finished their
disjoint implementation and review tasks. All commits are local. The last code
commit is `ff926fa` on `harness-abc`, based on `29fba37`. Use the current
branch tip for this log. No trial or server work is pending in the background.

- Standard Python discovered 111 tests. 109 passed and two optional tests skipped.
- The project environment passed 111 tests. The existing Astropy cache warning
  also appeared at baseline. No settings were changed.
- The preview produced 18 assignments. The temporary demo replay matched.
  Synthetic cycle verification and the Git whitespace check passed.
- The next engineering step is to review the domain-specific receipt schema
  and independent trust anchors before any future server handoff. Keep the
  real investigation deferred. The present fixtures establish no A/B/C result.

## Reproducing the offline checks

Use Python 3.9 or newer on a local POSIX filesystem from the repository root.
The core suite uses only the standard library. The optional existing environment
also runs the two legacy geometry tests. No account or network is required.

```sh
python3 -m unittest -v
.venv/bin/python -m unittest -v
python3 -m benchmark
python3 -m unittest -v test_checkpoint test_runtime test_recovery
python3 -m unittest -v test_preflight test_simulation test_offline_replay
```

The preview only prints assignments. The following smoke check uses a temporary
directory for the original synthetic demo and round-trips a separate, invented
cycle through JSON in memory. It does not access any research directory.

```sh
python3 - <<'PY'
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from offline_replay import verify_cycle
from simulation import simulate

with TemporaryDirectory() as directory:
    report = Path(directory) / "demo.json"
    for command in ("demo", "replay"):
        subprocess.run([sys.executable, "bd.py", command, "--report", report], check=True)
snapshot = json.loads(json.dumps(simulate(seed=42), allow_nan=False))
verify_cycle(snapshot, seed=42)
print("Synthetic cycle verified.")
PY
```

### Trial state and recovery

- Use `Runtime(path, trial_id, protocol_sha256, registry, token_limit, policy)`
  for fresh C state and the same arguments with `resume=True` to reopen.
  A new file cannot overwrite an old one. The controller owns the private
  parent directory and must supply the same frozen inputs and implementation.
- Only a fresh `reserve_next()` request authorizes one invocation. Keep its
  complete action ID with the worker. A pending checkpoint returns no new
  request. Recover the original receipt instead of invoking another worker.
  Unknown or excessive usage blocks progress until reconciled.
- For planning, call `submit(action, used, proposal)`. A proposal specifies
  a registered name and arguments, a prediction, local evidence references,
  a positive token reservation and either `match` or `always` as its stop rule.
  Invalid proposals with known usage are charged. For tool work use
  `reconcile(action, used, {"result": {"value": 7, "control": 0}})` or
  `{"failed": True}` for known failures. Those numbers illustrate the toy
  schema. See `test_recovery.py` for the full two-step example.
- The runtime rebuilds hypotheses, outcomes, trial-local references and
  bounded JSON lines from committed records. The context bound is in UTF-8
  bytes, excluding the controller's brief. Prioritize unresolved hypotheses,
  their sources and failures. `complete` only means the stop rule was met.
  The independent evaluator still checks the result and negative control.
- Atomic replacement and directory locking protect cooperating POSIX writers.
  Reopen after an ambiguous write or a stale-writer error. Checksums cannot
  detect an adversary replacing a file with an earlier intact checkpoint.
  Worker receipts need authenticated provenance outside these tests.

### Protocol and trust boundaries

`benchmark.preview` compiles one seeded cycle of six matched blocks. The
controller in `simulation.py` uses a new allocation, scripted provider and
external meter for each slot. Only A computes the toy answer directly.
B and C both receive the same registered operation. Only C gets private
planning state. The observer and scorer never receive C's state.
The scripted prompt and labels are invented. A tick, token split, peak
memory and unit cost here are test values. They cannot estimate model ability
or the cost of a real workload. Temporary directories exercise capability
wiring within one interpreter. They cannot confine untrusted code.

`ToolRegistry` accepts trusted Python handlers at construction. Its digest
covers versioned names and integer argument bounds. Each operation needs an
explicit input digest. The current runtime and scoring adapter use integer
predictions, one integer result and one integer control. A new domain needs
a reviewed result contract and handlers before its data can be used.

The neutral meter checks cumulative declared costs against every ceiling
before calling a trusted fixture. Missing measurements remain unknown.
Cached and reasoning tokens are subsets. Memory is a peak. Failed attempts
retain their costs. Blinded scoring uses one submission at finish and a
separate arithmetic check against the original input. Only aggregation joins
arm IDs. The JSON verifier recomputes totals and paired summaries from
trusted records. Neither replay check authenticates an external source.

### Deferred server handoff

`preflight.validate_freeze(spec, expected_sha256)` requires a separately
recorded commitment. See `test_preflight.fixture()` for the exact invented
declaration. Its date-based model identifier is a schema example. The
checker supports one pilot cycle with illustrative preview ceilings only.
It checks the model and settings, artifact and policy commitments, isolated
paths, session identities and per-assignment attestations. It never launches
work. A later operator must independently verify model availability, inputs,
implementation hashes, enforceable limits, exclusive filesystem and process
boundaries, receipt provenance and evaluator custody. There is no server
runner in this increment. Research requires separate authorization from Fran.

## Milestone history

### 2026-12-15 23:58

- Base `29fba37` on `harness-abc`. Standard Python passed 21 tests with two
  optional skips. Local virtual environment passed all 23 with a cache warning.
- Parallel owners are durable (action store), memory (typed evidence and context)
  and assessment (observer and evaluator). The integrator alone commits, owns
  the offline preflight, synthetic registry, planning, integration and docs.
- Next verify durability before connecting C. Keep unknown usage pending.
  Exercise synthetic isolation and request cross-review before final signoff.
  No server isolation or model revision has been verified.

### 2026-12-16 00:00

Integrator committed `bc7755a`. Three registry tests passed. The only tool is a
stateless sum of invented integer pairs. A must receive no registry. Durable state
and assessment are under development. Memory is ready for review and its owner is
moving to declarative preflight. Next bind proposals to exact inputs and local
evidence.

### 2026-12-16 00:01

Memory committed as `752dfb7` with seven passing tests including retries, scoped
references, malformed artifacts and byte limits. Durable owner will cross-review
memory and tools. Next integrate the store and consolidate JSON checks.

### 2026-12-16 00:01

Durable store `db14a5f` passed 14 checkpoint and budget tests. Pending actions block
further work until reconciled. Local POSIX locks require cooperating writers.
Checksums alone cannot detect restoration of an older intact file. Next verify the
proposal boundary and recovery of planning work.

### 2026-12-16 00:02

Proposal validation `3508701` passed three tests. Durable reviewed memory and
synthetic tools and now owns offline workspace allocation. The integrator will share
strict JSON validation and derive memory only from reconciled receipts. Assessment
is in review.

### 2026-12-16 00:02

Integrator consolidated strict JSON validation in `2dd1dae` (18 related tests
passed). Memory owner delivered `4b08be8` (seven preflight tests passed) and is
reviewing checkpoint integrity. Dated revision strings are invented examples.
Declarations cannot verify isolation, files or model availability. Next integrate
neutral accounting and C replay.

### 2026-12-16 00:03

Assessment delivered external observer `31d2eaa` and blinded evaluator `1ad6bfa`.
Eleven tests passed. Only one final submission is scored per synthetic trial.
Assessment is reviewing preflight and allocation. Memory review reproduced a deeply
nested payload that can prevent closing a reservation and is adding a depth bound
and regression test. Next verify replay without a provider.

### 2026-12-16 00:05

Cross-review led to depth and pin checks `9695686`, strict plan and unobservable
fields `d756d9c`, and workspace allocation `9954038`. Forty related tests passed.
Only the controller sees allocation paths. OS isolation remains untested. Durable is
hardening assessment, memory is building a scripted provider and assessment is
reviewing the integrated runtime. Next simulate a full cycle with separate temporary
directories.

### 2026-12-16 00:06

`dafb3d8` prevents credit for missing attempts, aliased replay or edited outcome
flags. `35bd1d1` adds the scripted provider. `7485748` binds planning and operation
receipts to C state. All 25 related tests passed. Assessment found input drift and
submission retry issues, fixed before commit. Worker receipts are trusted during
recovery and independently checked at evaluation. Next integrate the neutral
synthetic cost gate (assessment), adversarial recovery (memory) and a complete
fixture cycle (integrator).

### 2026-12-16 00:08

Memory added two adversarial recovery tests in `e9541cc`. Assessment added a
synthetic meter in `02e7e8c`. The integrator wired a fixed arithmetic cycle in
`735482d`. Ten focused tests passed including 12 interruption boundaries, stale
projections, failures and independent arithmetic checks. No benchmark was run.
Simulated deltas are invented. Next review the integration, verify external replay
and document reproducible commands.

### 2026-12-16 00:09

Assessment reproduced a cross-protocol receipt collision for a reused trial name.
The integrator fixed this in `40d37b0` with history-bound request IDs and accounted
for malformed non-JSON replies. Twenty-one tests passed. Runtime v2 fails closed on
earlier development bindings. Durable is addressing malformed worker responses and
common provider usage checks. Memory owns external replay validation.

### 2026-12-16 00:10

Memory implemented external replay in `2df5201`. Four tests passed, checking stored
observations, outcome flags, paired summaries, assignments and limits without
dispatch. Integrity checks cannot establish who created a consistent record.
Assessment is extracting the shared typed registry. Next pin its schema in C and
audit final simulation behavior.

### 2026-12-16 00:11

Durable corrected response validation and attempt retention in `3409513`. The
combined simulation, replay, metering, runtime and recovery checks passed 28 tests
locally. All three arms reject unverified simulated provider usage, retaining cost
and null token totals. Next verify schema pinning and finish the clean engineering
handoff.

### 2026-12-16 00:12

Assessment extracted the shared registry `18294fe` and the integrator pinned it in
`d03e330`. Thirty-two related tests passed. Runtime v3 binds the operation schema in
addition to protocol, trial, policy, tokens and inputs. Handler code must be pinned
separately. Memory is cross-checking the final integration. Next run both full
suites, preview, synthetic demo and replay.

### 2026-12-16 00:12

Final cross-review by memory found C left known usage pending after malformed
provider content. Integrator fixed this in `ff926fa` and verified 11 simulation and
replay tests. Confirmed all three agents finished. Unknown consumption stays
reserved. Final checks follow.
