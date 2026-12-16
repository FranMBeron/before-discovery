# Before Discovery · T3 Code development instructions

Build a reusable research harness and the A/B/C comparison protocol. Read
[ARCHITECTURE.md](ARCHITECTURE.md) and [PROTOCOL.md](PROTOCOL.md) before editing.
These instructions supersede the Mission 001 handoff and the historical next
steps in runs/CHECKPOINT.md. MISSION.md is a deferred server case study.

## Work permitted in this checkout

- Develop and test offline with invented fixtures, stubbed providers and temporary directories.
  Treat all existing local observations, prompts, logs and exploratory runs as quarantined.
  Do not inspect, reuse, modify or promote them into fixtures or benchmark inputs.
- Do not contact archives, SSH to the server, acquire or process telescope data,
  run a scientific search, start a live benchmark, call a nested model, rent hardware,
  publish or push. The user will initiate research separately on the server.
- T3 uses GPT-6.3 Astra for engineering. A development conversation is never a trial.
  Preserve the replaceable provider interface. Keep the Codex and Claude Code
  planner adapters disabled and test them only with disposable fake CLIs.
  Never substitute Claude for GPT-6.3 Astra in this A/B/C protocol, even on
  failure. Tests must work without an account, GPU or network.
- Keep changes local on the harness branch. Preserve earlier science primitives,
  the synthetic demo and its offline replay. Do not change system settings.
  Use English in the repository. Report to Fran in Spanish.

## Implementation order

1. Validate the offline experiment plan and its counterbalanced A/B/C assignments.
   Keep the external observer and evaluator independent of the C runtime.
2. Implement C-only typed hypotheses, bounded planning, action validation, evidence
   references, context selection, cost reservation and idempotent checkpoint/resume.
   Accept only registered actions with validated parameters. Never execute model text.
3. Build a common observer, mock provider and instrumented synthetic tools. Test
   isolation, equal limits, failures, missing metrics, interrupted runs and replay.
   Make the optional astronomy tool API identical for B and C. Give A neither.
4. Prepare the later server preflight and independent evaluator as offline contracts.
   Block unpinned models, missing limits, shared state, incomplete isolation, and
   unfrozen inputs. Stop at software readiness. Never automatically start research.

Run python3 -m unittest -v before and after changes, and .venv/bin/python -m
unittest -v when available. Check python3 -m benchmark and exercise demo and replay
using a fresh temporary report path. Keep local commits small. Record engineering
progress separately from research. Report what works, what remains and which tests
ran. No scientific claims from synthetic tests.
