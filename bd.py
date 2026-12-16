"""Synthetic, integer-pixel tracking experiment. All measurements are local."""
import argparse
import hashlib
import json
import random
import statistics
import sys
from dataclasses import asdict
from pathlib import Path

from providers import OpenAIPlanner, Plan, Planner

BRIEF = """Choose mean or median as the temporal background estimator for a
synthetic sequence of 21 frames with fixed stars, Gaussian noise, a single
bright impulse and a faint moving point that crosses each pixel once.
Return the estimator and a rationale under 800 characters. Use no tools."""
SIZE = 41
N = 21
TRACK = [(10 + t, 20) for t in range(N)]
OFFSETS = list(range(-16, -2)) + list(range(3, 17))


def propose(planner: Planner) -> Plan:
    return planner.propose(BRIEF)


def simulate(seed, inject):
    rng = random.Random(seed)
    sky = [rng.expovariate(0.1) for _ in range(SIZE * SIZE)]
    cube = [[v + rng.gauss(0, 1) for v in sky] for _ in range(N)]
    cube[2][12 * SIZE + 17] += 40
    if inject:
        for frame, (x, y) in zip(cube, TRACK):
            frame[y * SIZE + x] += 2.0
    return cube


def stack(cube, track):
    if len(cube) != len(track) or not cube:
        raise ValueError("one position required per exposure")
    if any(not (0 <= x < SIZE and 0 <= y < SIZE) for x, y in track):
        raise ValueError("track leaves detector")
    return statistics.fmean(f[y * SIZE + x] for f, (x, y) in zip(cube, track))


def measure(cube, plan):
    estimator = {"mean": statistics.fmean, "median": statistics.median}[plan.background]
    sky = [estimator(values) for values in zip(*cube)]
    residuals = [[v - b for v, b in zip(row, sky)] for row in cube]
    controls = [stack(residuals, [(x, y + d) for x, y in TRACK]) for d in OFFSETS]
    center, scale = statistics.fmean(controls), statistics.stdev(controls)
    if scale == 0:
        raise ValueError("no control dispersion")
    def score(track):
        return round((stack(residuals, track) - center) / scale, 6)
    return {"track_score": score(TRACK), "reversed_score": score(TRACK[::-1]),
            "control_count": len(controls), "control_std": round(scale, 8)}


def experiment(seed, plan):
    # The pair shares noise. Subtracting their results isolates injection response.
    return {
        "schema": 1, "kind": "synthetic-directed", "seed": seed,
        "python": sys.version.split()[0], "plan": asdict(plan),
        "engine_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "injected": measure(simulate(seed, True), plan),
        "empty": measure(simulate(seed, False), plan),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("demo", "replay"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--provider", choices=("offline", "openai"), default="offline")
    parser.add_argument("--report", type=Path, default=Path("runs/demo.json"))
    args = parser.parse_args()
    if args.command == "replay":
        if args.provider != "offline":
            parser.error("replay is offline")
        saved = json.loads(args.report.read_text(encoding="utf-8"))
        result = experiment(saved["seed"], Plan(**saved["plan"]))
        if result != saved:
            raise SystemExit("Replay mismatch. Check engine, Python version and evidence.")
        print("Offline replay matched.")
        return
    if args.report.exists():
        parser.error("report exists, use replay or choose another --report")
    plan = (propose(OpenAIPlanner()) if args.provider == "openai"
            else Plan("median", "Fixed baseline"))
    result = experiment(args.seed, plan)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.report.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2, allow_nan=False)
        file.write("\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
