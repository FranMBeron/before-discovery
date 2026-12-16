# Before Discovery

**Can we recover a distant world in telescope images taken seven years before its discovery?**

Before Discovery is an open-source research harness for searching astronomical archives. Our first experiment targets **2026 ED138** in TESS Sector 12, observed in 2019. [Han et al.](https://arxiv.org/abs/2610.40106) have already measured the signal. We want an independent, reproducible recovery that anyone can inspect and run on their own hardware.

**Development status** · Synthetic prototype. No telescope data processed yet. No discovery claimed.

## Try a controlled experiment

Python 3.9+ and the standard library are enough. Run from the repository root.

```sh
python3 -m unittest -v
python3 bd.py demo
python3 bd.py replay
```

The demo creates two versions of a noisy 21-frame sequence with identical background stars and noise. One contains a moving point. We subtract the temporal background, sample each frame along a supplied path, and compare the aligned average with 28 offset tracks and a time reversal. Inspect both results in `runs/demo.json`. The score is a diagnostic in units of the control scatter. It has no calibrated false-alarm probability.

Replay uses the saved plan, checks the engine digest and Python version, and compares the recomputed report. Use a new `--report` path to preserve prior runs. No GPU, network or model is needed.

## Optional OpenAI planner

With a current [Codex CLI](https://developers.openai.com/codex/cli/) signed in to your own account, you can ask the model to choose a background estimator for the same synthetic test. This uses your configured authentication and may consume plan allowance or API credit. The adapter is experimental and tested with a simulated CLI response.

```sh
python3 bd.py demo --provider openai --report runs/proposed.json
python3 bd.py replay --report runs/proposed.json
```

Only the fixed synthetic brief is supplied in the prompt. The model can propose a mean or median and explain its choice. The local engine computes every score. The planner API is independent of the provider. OpenAI is the only live adapter in this prototype.

## What we will ship first

1. [Mission 001](MISSION.md) — recover 2026 ED138 in real TESS observations, with controls and a second-sector check.
2. Report the fixed pipeline and model-assisted results side by side, including unsuccessful trials, wall time, resource use and inference usage.
3. Publish a replayable evidence bundle, a short visual walkthrough and clear instructions for independent replication.

Later campaigns will test blind recovery of withheld objects, then search for unreported signals. A future community registry could coordinate coverage and independent checks while keeping accounts and computation local.

## Contributing

Start with [the engineering handoff](AGENTS.md) and [the comparison with AstroScout](ASTROSCOUT.md). The most helpful first contributions are small reproducible cases for FITS timing, observer geometry, image calibration and false positives. Keep raw survey files, credentials and unpublished candidate coordinates out of Git. Report a negative result with its coverage and detection limits.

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
