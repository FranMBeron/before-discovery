# Before Discovery · Offline acceptance review

Scope for the second engineering block, starting from `83e7ee2` on
`harness-abc`. This block replaces the previous handoff's time window and
stopping rules. Use the deadline in the T3 thread. Finish integration and
report remaining failures before that deadline. Never convert this into a
research run, even if all checks pass.

## Working agreement

- Use parallel native Codex engineering agents for independent work. Assign
  disjoint modules and tests with agreed interfaces. One integrator reviews
  changes and owns Git. Use separate reviewers for cross-checks. Never launch
  model calls from the project, test code or shell.
- Follow AGENTS.md, ARCHITECTURE.md and PROTOCOL.md. Use temporary directories
  and invented inputs. No reads of runs/ or prior data. No archives, network
  research, real model sessions for experiments, server, SSH, GPU, fees,
  publishing, dependency installation, global configuration or push.
- Run only offline tests. Do not trigger Astropy data downloads, including
  IERS. Skip tests if offline behavior cannot be guaranteed and report them.
  Retain the existing standard-library suite and demo/replay.
- Keep a current gate table at the top of DEVELOPMENT.md. Use PASS, PARTIAL,
  BLOCKED or OPEN per gate with commit, reproducible command, evidence,
  residual risk and next action. Preserve historical notes. Record progress
  after integration milestones and at least every 30 minutes.
- A plan, a mock in isolation or a green test count cannot close a gate.
  Exercise the real internal code path with controlled external boundaries.
  Reproduce failures first. Do not weaken assertions, change the protocol to
  fit a result or count synthetic scores as scientific performance.

## Acceptance gates

0. **Replay regression.** Remove a result from an otherwise valid matched
   cycle. Aggregation must retain the assignment as a failure and the saved
   summary must verify. Cover one missing, an entire arm missing and all
   missing. Require canonical missing records and reject forged successes,
   altered labels, duplicates, bad limits and inconsistent summaries.
1. **Reusable core.** Replace hardcoded integer predictions and value/control
   fields in generic C logic with versioned, validated domain contracts. Keep
   the arithmetic fixture working. Demonstrate another task with structured
   results, finite floats, units, uncertainty and evidence references. Bind
   contract, implementation, inputs and policy to recovery. Reject incompatible
   resumes. No target-specific imports or scoring rules in the generic runtime.
2. **Codex adapter.** Implement an explicit opt-in OpenAI Codex transport
   compatible with the installed CLI, using its existing user authentication.
   Inspect local help only. Test the actual invocation boundary with a fake
   executable and realistic structured event streams, without calling a model.
   Pin gpt-6.3-astra and requested settings, forbid silent fallback, handle
   unavailable identity and usage honestly, bounded output, cancellation,
   timeouts, malformed replies and safe argument passing. No reading or logging
   credentials. Keep the real transport disabled in local workflows. Mark live
   verification deferred. Distinguish coding agent capabilities from a planner.
3. **Autonomous loop.** An integrated offline task must require several steps.
   Demonstrate a failed prediction, evidence-informed revision, validated tool
   execution and a justified stop or abstention. Respect context and resource
   limits. Inject interruption before and after dispatch. Resume without duplicate
   work or cost. Verify replay without invoking a provider. Reject stale receipts.
4. **Synthetic astronomy.** Build stateless versioned operations for B and C
   with generated images, local FITS and coordinate tests where dependencies
   allow, supplied synthetic ephemerides, projection, masking, background
   subtraction and shift-and-stack. Verify injected and empty scenes, wrong
   tracks, edges and invalid inputs. Keep hidden truth solely in the evaluator.
   No network calls or existing observations. State which operations actually run.
5. **Controller.** Run an offline matched A/B/C integration with the same raw
   synthetic inputs, base interface, budgets and independent scoring. Enforce
   capabilities at dispatch, fresh workspaces and process boundaries where
   feasible. Meter actual local elapsed time and CPU separately from simulated
   provider usage. Preserve unknowns and all assigned failures. Test timeouts,
   cross-trial isolation, partial output and contamination. Never assert OS
   isolation on the strength of directory names or self-reported flags. Fail
   closed for real runs. No live launch command in this block.
6. **Independent review.** Have reviewers who did not implement the relevant
   module challenge replay integrity, malformed evidence, interruption windows,
   budget accounting, isolation and fairness. Reproduce, fix and retest findings.
   Validate from a clean temporary copy of tracked code without private data,
   check diffs and document exact offline commands, coverage and remaining gaps.

Keep iterating while time permits. After first integration, use the remaining
window to exercise different deterministic seeds, larger or noisy synthetic
scenes, fault injection and cross-module regressions. Before considering an
early finish, require evidence for all offline criteria, independent review
and a second clean verification. If blocked, work on other gates and record
the exact missing prerequisite. Never idle simply to fill the window.
