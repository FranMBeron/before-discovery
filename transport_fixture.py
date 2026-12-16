"""Prewritten, isolated Python CLI for deterministic offline turn fixtures."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _offline(event, args):
    if event.startswith(("socket.", "subprocess.")) or event in ("os.system", "os.exec", "os.posix_spawn"):
        raise RuntimeError("offline fixture")


def main():
    sys.addaudithook(_offline)
    # Isolated mode ignores the checkout. Only the staged policy is imported.
    sys.path.append(os.getcwd())
    from autonomy_fixture import fixture

    options = json.loads(sys.argv[1])
    fault = options["fault"]
    prompt = sys.stdin.buffer.read(32769)
    if not 0 < len(prompt) <= 32768:
        raise ValueError("out of context")
    if fault == "crash":
        os._exit(73)
    if fault == "retry":
        answer = dict(status="transient", decision=None)
    elif fault == "abstain":
        answer = dict(status="ok", decision=dict(op="abstain", refs=[], reason="fixture"))
    else:
        # No grant IDs, faults, hidden labels, or proposed solution on this API.
        answer = dict(status="ok", decision=fixture(json.loads(prompt), options["strategy"]))

    size = len(_encode(answer))
    if size > 4096:
        raise ValueError("oversized fixture answer")
    usage = dict(input_tokens=(len(prompt) + 63) // 64, output_tokens=(size + 63) // 64,
                 cached_tokens=0, reasoning_tokens=0)
    tokens = usage["input_tokens"] + usage["output_tokens"]
    observed = dict(settings=options["settings"], request_sha256=options["request_sha256"],
                    strategy=options["strategy"], context_sha256=sha256(prompt).hexdigest(),
                    cli_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                    policy_sha256=sha256(Path("autonomy_fixture.py").read_bytes()).hexdigest())
    if fault == "alias":
        observed["settings"]["revision"] = "gpt-6.3-astra"
    elif fault == "fallback":
        observed["settings"]["fallback"] = True
    elif fault == "malformed":
        usage["reasoning_tokens"] = True
    elif fault == "unknown":
        usage = None
    sys.stdout.buffer.write(_encode(dict(answer, observed=observed, usage=usage, tokens=tokens,
                                         cost=1 + (tokens + 255) // 256)))


if __name__ == "__main__":
    main()
