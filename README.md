# Before Discovery

**An open-source Agentic Research Environment (ARE) for astronomy.**

*Put your tokens to work. Help humanity understand the universe.*

Before Discovery helps researchers follow how an AI agent investigates a
question. In the desktop preview, trace a hypothesis back to its evidence
and inspect the token cost of each step in a simulated investigation.
The research harness tracks budgets and saves checkpoints so an agent can
resume an interrupted experiment.

**Current phase** · The preview uses synthetic data. The real investigation
and A/B/C benchmark are deferred to a separate server campaign.
A preliminary archive access check produced no detection measurement and
counts toward no arm.

## Desktop app

Local preview · [macOS](apps/desktop/DOWNLOADS.md#macos) ·
[Linux](apps/desktop/DOWNLOADS.md#linux) ·
[Windows](apps/desktop/DOWNLOADS.md#windows)

These links lead to native build instructions. Public downloads are pending.
[Paper review](apps/desktop/PAPERS.md) prepares local worksheets for AAS
Journals, Astronomy & Astrophysics, OpenReview and arXiv. The optional
read-only lookup sends individual queries to arXiv or OpenReview after
confirmation. The app cannot submit manuscripts or post reviews.

## What we are building

| Condition | Configuration |
| --- | --- |
| A | GPT-6.3 Astra with ordinary coding tools |
| B | A plus the astronomy tools |
| C | B plus the Before Discovery harness |

The [architecture](ARCHITECTURE.md) separates measurement from assistance.
The [A/B/C protocol](PROTOCOL.md) defines fair comparisons, isolation and costs.
Preview the assignment plan with `python3 -m benchmark`. This is an offline
configuration check. It runs no models or scientific workloads.

The harness has optional [Codex and Claude Code planners](ARCHITECTURE.md#planner-adapters).
Both are disabled by default. Test their integration offline with
`python3 -B -S -m unittest test_codex_runtime test_claude_transport`.

## Try the synthetic example

Python 3.9+ and the standard library are enough. Run from the repository root.

```sh
python3 -m unittest -v
python3 bd.py demo
python3 bd.py replay
```

The demo creates two versions of a noisy 21-frame sequence with identical background stars and noise. One contains a moving point. We subtract the temporal background, sample each frame along a supplied path, and compare the aligned average with 28 offset tracks and a time reversal. Inspect both results in `runs/demo.json`. The score is a diagnostic in units of the control scatter. It has no calibrated false-alarm probability.

Replay uses the saved plan, checks the engine digest and Python version, and compares the recomputed report. Use a new `--report` path to preserve prior runs. No GPU, network or model is needed.

## Roadmap

1. Implement the shared controller and the C-only runtime with deterministic test doubles.
2. Verify isolation, interruption recovery, accounting and replay on synthetic tasks.
3. Freeze the protocol for a separate server campaign. [Mission 001](MISSION.md)
   describes the proposed first case, a directed recovery of 2026 ED138.

The optional OpenAI demo adapter in `providers.py` can only propose a background
estimator. It sits outside the A/B/C protocol. Keep development tests offline.

## Contributing

Read [AGENTS.md](AGENTS.md) and the [AstroScout comparison](ASTROSCOUT.md).
Keep credentials, raw survey data, machine-specific paths and private runs out of Git.

[MIT license](LICENSE) for this code. Survey data and third-party software retain their own terms.

## Local scientific environment

The optional geometry checks use a project-local environment; the synthetic
experiment remains standard-library only. On Python 3.9, install the pinned
versions and run the full scientific suite with:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-science.txt
.venv/bin/python -m unittest -v
```

`ledger.py` provides a preliminary content-addressed manifest and atomic local
trial ledger. It is not yet a complete scientific provenance schema or a
concurrent scheduler. `archives.py` validates narrow response formats; it is
not yet a full archive download client. `geometry.py` supplies time conversion
and WCS projection primitives, not a validated recovery pipeline. Keep raw
archive files and unpublished runs in the ignored `runs/` directory.
