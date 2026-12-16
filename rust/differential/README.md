# Offline differential checks

Use Python 3.9 or later in isolated mode from the repository root. The
driver never launches a model. It has no external task, binary, output,
provider or workspace selection argument. The only child implementations
are the pinned Python exercise and the local debug build of the Rust CLI.
The Python inventory has 151 files at `083892690dab25c1fe2c32a46386229089912890`.
The adapter copies these files into an empty directory and checks their
aggregate SHA-256 before every child import. It excludes all other content.

```sh
python3 -ISB rust/differential/checks.py -v
python3 -ISB rust/differential/compare.py --python-only
cargo test --offline
cargo build --offline
python3 -ISB rust/differential/compare.py
```

Use `--seed 101` or `--seed 202` for one seed. A complete comparison
requires running the final command without that filter. No native binary
means the final command exits with a blocked diagnostic. Python-only
success leaves equivalence blocked.

## What runs

The driver starts fresh implementations in disjoint directories. Seed 101
uses survey and 202 uses partition. Each has 18 ordinary and 18 faulted
assignments. A faulted cycle requires exit code 77 from five consecutive
controller processes, at the following boundaries, before final resume.

| Stage | Slot (zero-based) | Grant |
|---|---:|---|
| prepared | 0 | retry |
| recorded | 1 | coding |
| settled | 2 | tool |
| claimed | 10 | provider |
| returned | 11 | coding |

The Python audit reconciles exclusive dispatch files and forbids provider,
tool, project and subprocess dispatch while reopening. Both implementations
must pass two independent verifications and two sealed resumes. Native
reopens require `--deny-dispatch` and the two `verify --trace` results must
be identical under canonical JSON, including their host readings. Invalid
seed, pin, premature verification and duplicate run must fail with code 2.
Wall time in the summary includes dispatch and crash recovery, excluding
prepare, replay and comparison. It is a local fixture timing only.

## Comparison rules

The driver compares freshly reconstructed Python and Rust traces. The
checked-in Python reference files serve only as regression checks on the
fresh oracle. Each JSONL file has one header with the frozen inventory,
limits and aggregate report, then 18 rows of assignment, grant and trial
evidence. These files never enter the Rust binary, the fixture CLI or a
participant context.

* Require 18 distinct sessions per cycle and unique claims. Check session,
  action, receipt, prior retry and outstanding hold bindings before replacing
  random identifiers by assignment and grant position. Omit nonce-dependent
  plan, evidence and request pins and implementation-specific CLI and policy
  hashes after validating their shape. Each implementation independently
  verifies its own persisted content before export.
* Compare assignment order, tool permissions, scenarios, input and key
  hashes, every action and proposal, statuses, context hashes, provider
  settings, usage, logical charges and holds, project and tool result hashes,
  final C states including full hypotheses, verdicts, unknown totals,
  failures, all report rows, arm summaries and paired statistics.
* Hash whole participant views and non-planner receipts using SHA-256 of
  sorted compact ASCII JSON. Hashes, integer values, booleans, nulls, strings,
  array order and object membership are exact. For an oracle float outside a
  hashed object allow finite numeric equality with absolute and relative
  tolerances of 1e-12 each. Reject duplicate keys and non-finite JSON.
* Require all seven counters and test readings against holds and caps.
  Reconcile logical costs, tokens, GPU and bytes exactly. Host CPU, wall and
  peak RSS vary between processes. Compare availability and budget compliance
  for those three after validating the readings. The observed peak must
  cover every receipt. Cumulative wall and CPU must cover all settled
  intervals with at most one nanosecond of rounding slack. Check event and censor
  timestamps against observer times, then compare presence.
* Nine intentional changes per cycle must be detected, including changes to
  a hypothesis, a hold, a decision, a failure, a replay verdict and C−B.
  Twenty additional raw trace corruptions across both seeds exercise
  placeholder commitments, underreported observer counters and invalid
  retry contexts and predecessors before normalization.

Any unexplained difference fails the command. These checks support software
verification only and cannot establish experimental readiness.

## Clean local export

Run after committing the source and reference files locally. This command
exports HEAD into a temporary directory, prints a content inventory, runs
the comparison checks and isolated science bridge tests, and checks both
seeds. Append `--seed 101` or `--seed 202` to narrow the diagnostic run.

```sh
python3 -ISB rust/differential/export.py --python-only
```

For a full check on a machine with an existing trusted local Rust toolchain,
replace the example directory below with its canonical absolute bin path.
Use the real cargo, rustc and rustdoc binaries. The driver rejects symlinks
and known rustup proxies, clears inherited settings and supplies an empty
Cargo home. It runs locked offline tests and build before both comparisons.

```sh
python3 -ISB rust/differential/export.py --toolchain /absolute/toolchain/bin
```
