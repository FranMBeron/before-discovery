# Before Discovery architecture

Before Discovery is an Agentic Research Environment (ARE) for astronomy.
The desktop app gives researchers a workspace for inspecting evidence and
costs. Its reusable research harness helps an agent decide what to test next,
use prior evidence, stay within budget and recover after interruption.
A separate benchmark measures the value of those capabilities. Core modules
must also work with invented tasks outside astronomy.

## Boundaries

| Component | Responsibility | Visibility |
| --- | --- | --- |
| Experiment controller | Validate a frozen protocol, allocate independent workspaces, assign run order and enforce identical hard limits | External to all arms |
| Observer | Capture events, measured costs, timestamps, retries and operator interventions without suggesting actions | External to all arms |
| Evaluator | Validate evidence, apply frozen scoring and controls, retain failures, compare paired runs | Hidden from participants |
| Base agent | Same model revision, ordinary coding interface and raw input access | A, B, C |
| Domain tools | Stateless, versioned science operations accepting explicit input references and parameters | B, C |
| Before Discovery runtime | Hypotheses, evidence memory, next action selection, context and resource scheduling, restart | C only |

The experiment controller supplies the same brief and read-only raw inputs in
fresh environments. It exposes only the assigned capabilities. It never feeds
metrics, hidden labels, examples from other runs or tailored advice back to
the model. Give each agent a separate home, scratch directory, conversation
and cache. Do not mount this checkout or its history into an experimental arm.
A capability list in a plan expresses intent. A later server runner must enforce
it through process and filesystem isolation before accepting real workloads.

## C runtime

1. Accept a task, a verified input manifest and a private budget. Start or
   resume a state belonging to one run and one protocol revision.
2. Select relevant observations, unresolved hypotheses and prior failures under
   a context limit. Keep full artifacts outside the prompt and cite their hashes.
3. Request a structured proposal with a prediction, action name, typed arguments,
   evidence references, expected cost and a stopping criterion.
4. Validate against the tool registry and reserve resources before dispatch.
   Reject arbitrary commands, invalid references, stale inputs and overspending.
5. Persist a unique action ID and reservation before invoking a worker. Reconcile
   the receipt once, including failures. An interrupted action with unknown
   outcome needs reconciliation before retry. Never assume it cost zero.
6. Update evidence, remaining budget and hypotheses atomically. Continue, report
   insufficient evidence, or finish with a replayable result. Replaying stored
   proposals and receipts never requires model access.

The common controller enforces the same external ceilings on A, B and C.
Only C can use an internal scheduler to allocate its allowance across steps.

## Planner adapters

`mock_provider.Provider` defines the planner interface. A caller supplies
one provider to propose a structured action from a claimed planning request.
`ScriptedProvider` serves invented replies. `CodexTransport` and
`ClaudeTransport` implement the same interface over separate local CLIs.
Both default to disabled. No planner automatically starts another provider.
The A/B/C controller still specifies GPT-6.3 Astra for all arms. A Claude
comparison would require a separate protocol freeze across all three arms.

`planner_transport.py` validates a closed JSON schema before dispatch, sends
context over stdin in a disposable directory, bounds combined output and
runtime, and terminates the process group on cancellation. Each adapter owns
its command and receipt parser. The domain and runtime retain authority over
tool execution. See `test_claude_transport.py` for a complete synthetic example.

For example, this builds a disabled adapter without touching a CLI or account.

```python
from claude_transport import ClaudeTransport

def build_planner(trusted_absolute_path, closed_action_schema, model_id):
    return ClaudeTransport(trusted_absolute_path, closed_action_schema,
                           model=model_id, enabled=False)
```

A future authorized caller would explicitly opt in with `enabled=True`, bind
the provider, resolved revision, CLI version, settings and schema into the
protocol digest, then call `provider.propose(json.dumps(request.payload), request.tokens)`
once per claimed plan. Submit the proposal and measured tokens under the
original action ID. On failure, reconcile only a verified, in-budget receipt.
Keep unknown or excessive usage pending and block redispatch. The lower-level
`request` method returns a detailed receipt instead of the pair. Calling
both methods is invalid. A Codex instance consumes its single claim on the
first attempt. Cross-instance deduplication belongs to the controller ledger.

The [Claude Code CLI](https://code.claude.com/docs/en/cli-reference) adapter
passes only HOME and PATH, leaving login to the CLI. It requests safe mode,
no built-in tools, no MCP servers and no session persistence. The schema
travels in argv and must contain no secrets. The adapter requires one JSON
result with a matching model in `modelUsage` and a locally validated
[`structured_output`](https://code.claude.com/docs/en/agent-sdk/structured-outputs).
Free text never supplies an action. The input total includes uncached tokens,
[cache writes and cache reads](https://platform.claude.com/docs/en/build-with-claude/prompt-caching).
Reported thinking tokens are already included in output. Missing provider
metadata stays unknown. A matching model string alone cannot prove a frozen
revision, backend, or absence of internal retries.

The adapters check token totals after the call. CLI flags and a result
envelope cannot enforce isolation or a hard spending limit. Require external
controls and independent verification of actual authentication, any managed
settings, model identity, tool isolation and usage before future live use.

## Code map and delivery gates

- **Protocol** · `benchmark.py` compiles and checks offline plan previews.
  The preview contains no execution backend. See [PROTOCOL.md](PROTOCOL.md).
- **Harness** · `harness/` owns C state and policies. Use standard-library
  interfaces and test doubles first. Keep provider, scheduler and storage replaceable.
- **Storage** · `ledger.py` provides hashing and atomic JSON helpers. The existing
  trial log is a single-writer prototype. Validate ownership, content and version
  before reuse. Add concurrency control before multiple writers.
- **Examples** · `bd.py` and `providers.py` demonstrate a synthetic stack and a
  narrow, optional model proposal. These are outside the comparison. The old
  planner cannot stand in for the C runtime or guarantee a pinned model.
- **Domain** · `archives.py` and `geometry.py` are optional astronomy primitives.
  Keep target-specific logic outside both the controller and C policy.

## Open investigation path

`investigation.py` is the current offline entry point. It uses the same serial
allocation, single-flight journals, external meter and publication check as
`executor.py`. The two protocols have distinct manifest schemas and policies.
Use Python 3.9 or newer on a supported POSIX host. The new generated FITS
subset uses the standard library. The full export also checks interoperability
with the existing local Astropy installation.

```sh
tmp=$(mktemp -d)
root="$tmp/investigation"
pin=$(python3 -B -m investigation prepare "$root" --seed 101)
python3 -B -m investigation run "$root" --pin "$pin"
python3 -B -m investigation resume "$root" --pin "$pin"
python3 -B -m investigation verify "$root" --pin "$pin"
```

Keep the returned pin separately. Use another absent root and add
`--faulted` to prepare for simulated faults. No command accepts an external
input, executable, model, credential, server or launch option. The preview
command remains `python3 -m benchmark`.

### What the controller can decide

It freezes the order, equal ceilings, 16-action limit, interfaces, task
generator, keys, implementation sources, participant settings and statistical
plan before the first grant. It validates the actual dependency classes and
files on reopen. It grants only registered actions under the arm's permissions.
Neither the controller nor its replay path supplies a solution, a probe
sequence, a decision callback or a target list to the planner.

The trusted Python caller can inject
`investigation.Dependencies(provider=transport.Fixture("partition"))` into
both `prepare` and `execute`. The default double is `survey`. Use the same
dependencies for all operations on one root. Every arm in a cycle uses the
same fixture. The two policies are prewritten Python programs running in
disposable isolated-mode interpreters. One explores before editing and the
other checks the project first. Their branch conditions and numerical
thresholds are examples. The controller only enforces the action grammar,
evidence references and gates. These exercises establish software flexibility.
They cannot measure an actual model's autonomy.

### Evidence and recovery

1. The common view contains a brief, public field metadata, authorized
   operations, the current private project, recent whole observations,
   turn number and allowance. Only C sees the hypothesis projection.
   The request excludes seeds, hidden answers, other assignments and scores.
   The CLI receives no host paths to the campaign or checkout.
2. Each project can edit either or both of two typed JSON documents, inspect
   them, run a fixed diagnostic fixture or restore an immutable revision.
   A restore creates a new revision. Scoring checks for a passing test on
   the current digest. The prewritten child never executes participant text.
3. All arms can request bounded raw FITS windows. That route returns signed
   pixels, including masked and bad exposures. The participant computes
   flux and uncertainty locally. B and C can instead request the identical
   registered stack. Independent scalar reconstruction checks citations
   from both routes. The evaluator receives the same canonical evidence
   format with no route, arm, planner, project, fault or session metadata.
4. On C, a measurement carries a hypothesis, observable, aggregation,
   predicted interval, sample bound, citations, optional parent and stopping
   condition. The projection records support or contradiction and preserves
   prior assessments across revision and abandonment. Stop, abstain and
   a submission reporting absence are distinct outcomes. The complete
   journal remains authoritative even when the prompt drops older evidence.
5. An independently validated transient reply consumes its bill and permits
   one linked retry of the same context. Reopening a lost claim preserves its
   hold. A recorded receipt can be settled without executing again. Replay
   rebuilds the project and C projection in memory, checks files, charges
   and every measurement, then recomputes the blinded verdicts and report.
   Time lost between samples on abrupt process exit remains unobserved.
6. See [the statistical plan](PREREGISTRATION.md) and [the Linux rehearsal
   and recovery runbook](deploy/README.md). The local directories share an
   OS user. Image inventories, isolation evidence, external custody, model
   revision and price units are simulated. Real use remains blocked.

### Clean export checks

`python3 -B -S verify_offline.py --science --seed 101` and the same command
with seed 202 export committed Python sources, run both suites, check the
preview and replay a fresh demo. They exercise the historical scripts and
the open investigation independently. The external test driver uses the
survey fixture for odd seeds and partition for even seeds. It checks the
normal cycle and the adverse cycle with five forced process exits, exclusive
claim files, two resumptions of sealed reports and two independent verifications
with child dispatch disabled. Counts can differ between policies and fields.

## Earlier generated FITS executor

`executor.py` is an external, serial controller. Its command line accepts a
fresh output location, an unsigned seed and an optional fixture fault profile.
The local environment must already contain NumPy and Astropy. No argument
accepts a model, command, executable, credential, input path or server.

```sh
tmp=$(mktemp -d)
root="$tmp/cycle"
pin=$(.venv/bin/python -B -m executor prepare "$root" --seed 101)
.venv/bin/python -B -m executor run "$root" --pin "$pin"
.venv/bin/python -B -m executor resume "$root" --pin "$pin"
.venv/bin/python -B -m executor verify "$root" --pin "$pin"
```

Keep the returned digest separately. Use a different, absent root and add
`--faulted` to prepare to exercise malformed provider evidence, a worker
exit, transient replies, abstention and omissions. The clean export driver
additionally kills five controller processes during the adverse cycle.
`python3 -m benchmark` is still a preview.

- **Freeze and dispatch.** The controller derives six generated deliveries,
  commits to the hidden keys, sources, versions, interfaces, tariff, model,
  settings, brief and seven limits, then publishes all 18 journal bindings
  before granting work. Each campaign has a fresh nonce. Every open checks
  the caller's digest, regenerates the bytes and verifies the complete plan.
  Trusted Python tests can supply replacement provider, workspace and mission
  modules through `Dependencies`. Keep the same frozen offline transport
  identity. Files in a campaign cannot select these dependencies.
- **Plan and act.** Each session uses explicit turn contexts and disposable
  JSONL fixture processes. The Codex parser validates a dated synthetic
  revision, settings, action, usage and decision. A billed transient can
  consume one additional grant for the identical context. Only trusted
  prewritten Python executes. The editable file selects a calibration rule.
  The exercise deliberately fails a child test, revises the rule and retests.
  Verification checks the last tested revision and reconstructs receipts
  without calling a planner or starting participant code.
- **Compare.** All arms receive the raw interface. A's fixed array program
  uses public rectangular windows. B and C can also call the same registered
  stack. Only C constructs `harness.runtime.Runtime`, reserves proposals and
  resolves hypotheses from evidence. Its third measurement uses the two
  selected signed probe summaries. The evaluator independently reconstructs
  exposures, controls, empty cases and injections. It sees no arm or session.
  Assignment-level aggregation retains six pairs per contrast.
- **Recover.** A prepared operation may be claimed once. A lost claim or
  unknown reply stays pending. A recorded result can be settled after
  validating its scope and private files. Settled work is folded into
  participant state without dispatch. A private C projection is disposable.
  The durable input for reconstruction is the controller journal. A separate
  anchor pins both journal copies across interrupted renames. Coordinated
  replacement of all three remains outside the local trust model.
- **Account.** A serial reservation holds remaining time and peak memory
  plus bounded logical bytes, tokens, GPU and price units. Metering uses local
  monotonic time, process CPU plus reaped children and conservative RSS peaks.
  Logical bytes count fixture files, planner pipes and FITS payloads. Internal
  integrity checks and journal traffic are excluded from byte counts. Abrupt
  death can lose elapsed time since the last sample. Unknown costs remain
  outside observed subtotals and preclude complete totals. Scoring time is
  measured separately. The CPU-only scripts have zero GPU use. All provider
  counters and tariffs are invented.
- **Boundary.** Local directories share an OS user. An audit hook, clean
  environment and child limits protect the trusted exercise only. Inert
  namespace, mount and cgroup observations can be checked against each slot
  and compared for reuse. Even a structurally valid proof leaves real use
  blocked. See `DEVELOPMENT.md` for server prerequisites and export evidence.

## Earlier offline implementation and verification boundaries

The software checks have three entry points. `benchmark.preview` illustrates
the balanced design. `controller.measured_cycle` and `measured_sky_cycle`
exercise the original fixed checks and keep unmeasured provider limits null.
`offline_campaign.exercise` drives the common coding double and returns a
snapshot with separate controller commitments. All inputs are generated.
There is no provider switch or path argument to the integrated exercise.

1. **Freeze.** `campaign.py` checks the selected bytes, active registry,
   implementation closures, dated model settings, seven resource limits and
   all six block orders. The generated example uses an invented date and
   the SHA-256 of the harness source inventory as its version identifier.
   Production provenance, image verification and a real resolved model would
   require an independent authority. A snapshot and a pin stored together
   cannot attest each other.
2. **Allocate.** The controller records the full schedule and directory
   evidence before the first grant. Each interpreter receives an unlinked
   read-only descriptor and a small private source tree. The parent checks
   each staged file and the directory identities. All share the same OS user.
   These tests exercise trusted code only. They provide no hostile-code sandbox,
   kernel isolation, network policy enforcement or Linux cgroup evidence.
3. **Act.** The same deterministic provider in `agent_double.py` works through
   `AgentSession` in all arms. A bounded arithmetic language supports in-memory
   edits, reads, tests and rectangular array reductions. No proposed text runs
   as Python or shell commands. A supplies its own reduction. B and C use the
   identical registered stack implementation. C additionally binds predictions,
   references and a selected context to its checkpoint. Every proposal, coding
   operation and domain call needs a controller grant before execution.
4. **Account.** `dispatch_ledger.py` holds the whole serial action allowance
   before granting it once. The controller records wall time, its thread CPU,
   worker CPU and high-water RSS, input and pipe bytes, zero GPU use for the
   trusted CPU-only script, and invented token and monetary units. Cached and
   reasoning counts are subsets. No conversion to a vendor price is implied.
   Logical data volume excludes local source staging and checkpoint writes.
   CPU sampling occurs between calls and at child exit. A coarse child CPU
   limit complements the controller deadline. Peak memory is observed at
   boundaries. Neither sampling nor directory checks guarantee hard host caps.
5. **Recover.** Each controller ledger and each private checkpoint has a
   separately committed head and an atomic projection. A valid predecessor can
   be repaired after interruption. A claim with no known receipt stays pending.
   Reconstruct a restarted worker from the original controller receipts, never
   from a participant's request for a duplicate grant. Replacing both controller
   files is outside the local trust model. The controller requires independent
   custody and an external anchor for any later deployment.
6. **Score.** The controller checks source, checkpoint and transcript bindings
   before blinded scoring. `agent_audit.py` independently remeasures the
   generated apertures. `evaluator.py` sorts submissions by receipt time,
   handles binary and integer tasks, and unblinds only at aggregation.
   `mission_check.py` is a separate synthetic FITS challenge. Its hidden
   trajectories, artificial fluxes and labels stay outside worker images.

See [DEVELOPMENT.md](DEVELOPMENT.md) for commands and remaining limitations.

## Historical engineering checkpoint

The plan preview covers all six orders of A/B/C. The C-only module
`harness/budget.py` reserves and reconciles tokens for a single writer in memory.
Only a fresh reservation authorizes dispatch. Unknown usage stays reserved.
An overrun or invalid receipt must halt dispatch for reconciliation. This module
does not meter actual provider use or survive a restart.

The next increment is durable recovery. Bind the trial, protocol digest, input
digest and action parameters to the checkpoint. Test a crash after reservation,
a repeated receipt, changed inputs and a mismatched trial. A restart must never
authorize duplicate work or silently restore spent tokens.

Later gates are a tested C state machine, an instrumented offline integration test,
an isolation audit and a frozen server protocol. The server runner and scientific
evaluation remain deferred. Local development has no transition to a live run.
