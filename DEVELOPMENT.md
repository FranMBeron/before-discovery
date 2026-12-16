# Offline acceptance · 2026-12-16 ART

Base `83e7ee2` with `7fed475` criteria. Local work only. Final integration from 13:35:25 and hard stop at 13:45:25. On resume check the clock, branch, changes and log before continuing. Historical instructions below do not apply.

| Gate | Status | ART | Commit | Reproduce | Evidence | Risk and next action |
|---|---|---|---|---|---|---|
| 0 | PASS | 12:23:13 | 893673a 92b379d | test_offline_replay test_evaluator test_simulation | 22 pass incl. forged arm traces | Unsigned records, repeat in clean copies |
| 1 | PASS | 12:41:34 | 631871f 8a49b11 47a1e06 fd9190e | test_binding_faults test_domain test_runtime test_recovery | Protected action arguments, typed domain and application methods, validated handler signatures | Trusted execution instrumentation, closure and dependency pins remain external |
| 2 | PASS | 12:39:57 | edf95a4 fca915c 2cb6e05 6988566 e51a8b5 | test_transport_receipts test_codex_transport test_codex_runtime | 24 fake checks including cancellation during schema validation and closed stdout | Default disabled. Unknown usage needs reconciliation. No live verification |
| 3 | PASS | 12:29:21 | 170f648 649a8b7 | test_dispatch_faults test_adaptive test_recovery test_runtime test_checkpoint test_harness | 38 pass including atomic replace failures and competing claims | Claimed work with no receipt must stay pending |
| 4 | PASS | 12:35:43 | 863b74e 065b8ea aab94e2 3ad4044 8c738c1 | test_sky_pipeline test_synthetic_sky test_synthetic_fits | 23 guarded passes independently repeated from clean 8c738c1 | Toy noise, integer shifts. Check final integrated export |
| 5 | PASS | 12:42:10 | 9c810c1 b68bf6f 3a21e46 5164066 fd9190e dae524d | test_measured_faults test_measured_replay test_controller_boundary test_controller_faults test_controller | 25 pass, including post-receipt cleanup failure, duplicate C state and rebuilt false metrics | Arithmetic checked. Extend to identical generated scene inputs. No OS isolation |
| 6 | PARTIAL | 12:38:55 | d5fab4f | python3 -B -S verify_offline.py --science --seed 13 | 198 tests, 10 standard skips, zero guarded skips, 18 workers, demo replay | Verifier tested. Repeat twice after recovery and transport corrections |

## Block 2 journal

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
