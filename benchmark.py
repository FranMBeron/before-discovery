"""Preview the A/B/C protocol offline. There is deliberately no execution backend."""
import argparse
import json
from itertools import permutations

from ledger import digest


def preview(seed=42):
    """Compile one balanced cycle. Limits are examples for software tests only."""
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise ValueError("expected an unsigned 32-bit seed")
    shared = {
        "task": "synthetic-fixture-v1",
        "model": "gpt-6.3-astra",
        "effort": "high",
        "tier": "standard",
        "limits": {
            "tokens": 10000, "wall_seconds": 120, "cpu_seconds": 120,
            "gpu_seconds": 0, "memory_bytes": 2**30, "data_bytes": 2**20,
        },
    }
    shared_hash = digest(shared)
    # Hash sorting avoids dependence on a particular Python shuffle implementation.
    orders = sorted(permutations("ABC"), key=lambda order: digest([seed, order]))
    assignments = []
    for block, order in enumerate(orders):
        for arm in order:
            assignments.append({
                "block": block,
                "arm": arm,
                "workspace": f"preview-{seed}-{block}-{arm}",
                "shared_sha256": shared_hash,
                "tools": arm in ("B", "C"),
                "harness": arm == "C",
            })
    return {"schema": 1, "mode": "offline-preview", "seed": seed,
            "shared": shared, "shared_sha256": shared_hash, "assignments": assignments}


def validate_preview(plan):
    """Compare the entire JSON representation, including types and extra fields."""
    if type(plan) is not dict:
        raise ValueError("expected a plan object")
    # JSON serialization would silently turn a Python tuple into an array.
    if type(plan.get("assignments")) is not list:
        raise ValueError("expected an assignment list")
    expected = preview(plan.get("seed"))
    if digest(plan) != digest(expected):
        raise ValueError("plan differs from the canonical offline preview")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    try:
        plan = preview(args.seed)
        validate_preview(plan)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(plan, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
