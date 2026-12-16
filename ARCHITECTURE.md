# Before Discovery architecture

The product is a reusable harness that helps a model decide what to test next,
use evidence from prior steps, stay within budget and recover after interruption.
A separate benchmark measures the value of those capabilities. An astronomy
task is one possible workload. Core modules must work with invented tasks.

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
both methods would dispatch twice.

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

## Engineering checkpoint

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
