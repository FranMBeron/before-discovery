"""Private offline process. One unlinked raw input and a bounded grant protocol."""
import fcntl
import json
import math
import os
from pathlib import Path
import resource
import sys


def _send(message):
    usage = resource.getrusage(resource.RUSAGE_SELF)
    # Darwin reports bytes. The optional Linux counters do not attest a sandbox.
    peak = usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    print(json.dumps(dict(message, cpu=usage.ru_utime + usage.ru_stime, peak=peak),
                     sort_keys=True, allow_nan=False, separators=(",", ":")), flush=True)


def main():
    code = Path(__file__).resolve().parent
    if not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode
            and code == Path.cwd() / "code"):
        raise ValueError("expected private staged worker")
    sys.path.insert(0, str(code))
    from agent_session import AgentSession
    from ledger import digest, file_digest

    with os.fdopen(int(sys.argv[1]), "rb") as original:
        flags = fcntl.fcntl(original.fileno(), fcntl.F_GETFL)
        if flags & os.O_ACCMODE != os.O_RDONLY or os.fstat(original.fileno()).st_nlink:
            raise ValueError("unexpected mutable input")
        encoded = original.read(131073)
    if len(encoded) > 131072:
        raise ValueError("input bound exceeded")
    request = json.loads(encoded)
    # Coarse process-local backstop only. The parent enforces aggregate usage.
    cap = max(1, math.ceil(request["limits"]["cpu_seconds"]))
    resource.setrlimit(resource.RLIMIT_CPU, (cap, cap))
    generation = int(sys.argv[2])
    state = Path("scratch") / f"state-{generation}.json"
    session = AgentSession(request, state)
    intent = session.start()
    _send(dict(intent=intent))
    seen = set()
    for _ in range(32):
        wire = sys.stdin.buffer.readline(16385)
        if not wire:
            return
        if len(wire) > 16384 or not wire.endswith(b"\n"):
            raise ValueError("invalid grant size")
        grant = json.loads(wire)
        if ("kind" not in intent or grant["intent"] != digest(intent) or grant["action"] in seen):
            raise ValueError("stale action")
        seen.add(grant["action"])
        mode = grant["mode"]
        if mode in ("partial", "stall"):
            # The operation ran, but no complete reply reaches the controller.
            session.execute()
            sys.stdout.buffer.write(b'{"action":')
            sys.stdout.buffer.flush()
            if mode == "stall":
                sys.stdin.buffer.read(1)
            return
        if mode == "restore":
            result = grant["result"]
        elif mode == "transient" and intent["kind"] == "provider":
            # A controlled service error with a known fake usage receipt.
            session.provider.fail_once = True
            result = session.execute()
            if result != {"failed": True}:
                raise ValueError("missing transient failure")
            intent = session.apply(result)
            _send(dict(action=grant["action"], result=result, intent=intent, status="failed"))
            continue
        elif mode == "perform":
            result = session.execute()
        else:
            raise ValueError("unknown grant")
        intent = session.apply(result)
        if "kind" not in intent:
            intent["state_sha256"] = file_digest(state) if session.runtime else None
        _send(dict(action=grant["action"], result=result, intent=intent, status="ok"))
        if "kind" not in intent:
            return
    raise ValueError("too many operations")


if __name__ == "__main__":
    main()
