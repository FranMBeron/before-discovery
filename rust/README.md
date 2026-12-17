# Offline Rust investigation

The Rust 2021 workspace contains the `discovery` library and `bd-rust` CLI.
This is an engineering port of the generated-field investigation at Python
revision `083892690dab25c1fe2c32a46386229089912890`. Rust execution and
cross-language parity require a local toolchain. See the current evidence in
[DEVELOPMENT.md](../DEVELOPMENT.md). No mode launches research or a model.

## Reproduction

Use the repository root on a 64-bit macOS or Linux host. The crate uses only
the standard library and POSIX process accounting. Rust 1.89 or later provides
the file locks. The fixed bridge requires `/usr/bin/python3` 3.9 or later and
the original build tree. Keep the build tree and its two pinned Python source
files in place while using a campaign. No science packages are needed for this
bridge. The historical Python export additionally requires the existing venv.

Run the following without Rust to verify the committed Python inventory, the
bridge, the four fresh Python traces, replay, and the negative checks.

```sh
python3 -ISB rust/differential/export.py --python-only
```

For a complete clean export, set `BIN` to an existing, canonical, absolute
toolchain bin directory containing real executables. The export rejects known
rustup proxies and symlinks. It uses a temporary Cargo home, tests and builds
with `--locked --offline`, and runs both seeds against the native executable.

```sh
BIN=/absolute/path/to/installed/toolchain/bin
python3 -ISB rust/differential/export.py --toolchain "$BIN"
```

For local diagnostics with the same trusted direct binaries, keep the temporary
paths until finished. Each prepare requires an absent root. Save its pin
separately. Use another absent root and `--seed 202 --strategy partition
--faulted` to exercise the second strategy with faults. The standalone fault
profile uses five simulated fixture failures. The differential driver adds
two lost claims by terminating the controller during its interruption sequence.

```sh
set -eu
tmp=$(mktemp -d)
export PATH="$BIN:$PATH" CARGO_NET_OFFLINE=true
export CARGO_HOME="$tmp/cargo" CARGO_TARGET_DIR="$tmp/target"
export RUSTC="$BIN/rustc" RUSTDOC="$BIN/rustdoc"
export RUSTUP_AUTO_INSTALL=0 RUSTUP_NO_UPDATE_CHECK=1
"$BIN/cargo" test --locked --offline
"$BIN/cargo" build --locked --offline
"$BIN/cargo" test --locked --offline --release
"$BIN/cargo" build --locked --offline --release
cli="$CARGO_TARGET_DIR/debug/bd-rust"
root="$tmp/generated"
pin=$("$cli" prepare "$root" --seed 101 --strategy survey)
"$cli" run "$root" --pin "$pin" > "$tmp/run.json"
for i in 1 2; do
  "$cli" resume "$root" --pin "$pin" --deny-dispatch > "$tmp/resume-$i.json"
  "$cli" verify "$root" --pin "$pin" --deny-dispatch > "$tmp/verify-$i.json"
  cmp "$tmp/run.json" "$tmp/resume-$i.json"
  cmp "$tmp/run.json" "$tmp/verify-$i.json"
done
```

Use the clean export command above for the differential. It builds its own
debug binary inside the disposable tree. On macOS, if the toolchain's
rust-objcopy cannot find its bundled libLLVM, prefix the release commands
with `DYLD_FALLBACK_LIBRARY_PATH="$BIN/../lib"` for those processes only.

Use plain `resume` after a crash. A claim without a trustworthy receipt stays
pending. A recorded receipt may settle exactly once without a second dispatch.
Verification requires the publication commitment. A sealed resume and verify
recompute the report, including independent science reconstruction. Only
`verify --trace` includes assignments, full records and C state. The CLI exits
2 on errors and 77 at an explicitly selected test interruption. See the
[comparison contract](differential/README.md) for the five supported points,
normalization and numerical tolerances.

## Boundaries

| Source | Responsibility |
|---|---|
| `src/controller.rs`, `src/slot.rs` | Freeze the external plan, grant one request at a time, recheck sealed journals, and score through a separate observer |
| `src/policy.rs`, `src/policy/` | Typed action registry, two replaceable fake policies, participant-side raw reductions and the common project interface |
| `src/memory.rs` | Private C projection, evidence citations, predictions, revision, abandonment, terminal decisions and bounded views |
| `src/workspace.rs`, `src/journal.rs` | Private copies and revision stamps, directory locks, atomic journal transitions, independent local anchors and report commitment |
| `src/budget.rs`, `src/worker.rs` | Seven reservations, linked retries, metering, cancellation, bounded pipes and child lifetime |
| `src/transport.rs` | Fixed disposable child, invented Astra settings, scoped receipts and a trusted Rust test interface |
| `src/science.rs`, `science.py` | Generate one synthetic block, observe, reconstruct and blindly score via isolated Python |
| `src/experiment.rs` | Six orders, missingness, cost reconciliation, paired C−B primary and secondary contrasts |
| `src/json.rs`, `src/json/hash.rs` | Bounded parsing, canonical ASCII encoding, SHA-256 |
| `differential/` | Independent driver and normalized Python reference outputs. The native engine never reads these files |

The library exports `prepare`, `prepare_with`, `execute`, `Mode` and `Controls`.
The CLI selects the disposable child built into its own executable. A trusted
library test can instead supply a `Transport` through `Controls::with_fixture`
and use the same controls in `prepare_with` and `execute`. The implementation
type and caller-supplied source hash bind that channel. All grants and replies
use the same frozen synthetic identity. The host is responsible for the accuracy
of its source assertion and for interrupting a blocking custom callback. See
[the external crate tests](tests/investigation.rs).

The bridge reads at most 262,144 request bytes and Rust accepts at most 600,000
response bytes. Each fixed child has a five-second maximum and dispatch is
bounded by the remaining wall allowance. Python receives generated field
coordinates and typed operation data only. The score receives canonical
measurements and the submission with no arm, workspace, strategy or fault
fields. The command line has no external input or adapter selector.

Local directories share a user. These checks assume trusted local executables,
source files and filesystem custody. Replacing every journal copy and anchor
together requires external protection. Metering samples elapsed and process
CPU time including reaped children, and uses conservative RSS peaks. A crash
can lose time since the previous sample. CPU and memory sampling cannot impose
kernel quotas. Unknown usage retains its reservation and makes totals unknown.
The fixtures use no GPU. Model revision, settings, usage units and tariffs are
invented. Both live adapters remain disabled. Server isolation, model performance
and scientific validity are outside this exercise.
