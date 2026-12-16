"""One bounded request to the frozen synthetic field primitives, in isolated mode."""
import hashlib
import json
import math
from pathlib import Path
import sys


def finite_number(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("invalid number")
    return value


def unique(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("duplicate key")
    return value


def handle(fields, message):
    if type(message) is not dict or message.keys() != {"seed", "block", "method", "args"}:
        raise ValueError("invalid bridge request")
    raw, truth = fields.generate(message["seed"], message["block"])
    method, args = message["method"], message["args"]
    if method == "generate" and args is None:
        return dict(raw=raw.hex(), truth=truth, field=fields.public(raw), python=sys.version)
    if method == "score" and type(args) is dict and args.keys() == {"measurements", "submission"}:
        return fields.score(raw, truth, args["measurements"], args["submission"])
    fields.validate(args)
    if args["op"] not in ("raw", "stack"):
        raise ValueError("measurement required")
    if method == "observe":
        return (fields.windows if args["op"] == "raw" else fields.observe)(raw, args)
    if method == "replay":
        evidence = fields.replay(raw, args)
        return dict(evidence=evidence, result=fields.replay_windows(raw, args)
                    if args["op"] == "raw" else evidence)
    raise ValueError("unregistered method")


def main():
    base, expected_fields, expected_ledger = sys.argv[1:]
    for name, pin in (("synthetic_fields.py", expected_fields), ("ledger.py", expected_ledger)):
        if hashlib.sha256((Path(base) / name).read_bytes()).hexdigest() != pin:
            raise ValueError("science source drift")
    sys.path.append(base)
    import synthetic_fields
    import ledger
    for source in (synthetic_fields, ledger):
        expected = Path(base) / (source.__name__ + ".py")
        if Path(source.__file__).resolve() != expected.resolve():
            raise ValueError("unexpected module resolution")
    wire = sys.stdin.buffer.read(262145)
    if len(wire) > 262144:
        raise ValueError("request too large")
    answer = handle(synthetic_fields, json.loads(wire.decode("utf-8"), object_pairs_hook=unique,
                                                 parse_float=finite_number, parse_constant=finite_number))
    print(json.dumps(answer, allow_nan=False, sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    main()
