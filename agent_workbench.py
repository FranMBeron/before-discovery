"""Shared offline coding double. Bounded arithmetic programs over in-memory arrays.

Names select registered arithmetic operations only. There is no Python source
evaluation, arbitrary file access, or access to a participant's environment.
"""
from copy import deepcopy
from math import fsum, sqrt
import operator
from statistics import median

from ledger import digest


_BINARY = {"+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv}
_UNARY = {"sqrt": sqrt, "abs": abs}
_REDUCE = {"sum": fsum, "mean": lambda xs: fsum(xs) / len(xs), "median": median}


def _scalar(x):
    if type(x) not in (float, int) or not -1e100 <= x <= 1e100:
        raise ValueError("numeric value out of bounds")
    return float(x)


def _map(fn, *args):
    lengths = {len(x) for x in args if isinstance(x, list)}
    if not lengths:
        return _scalar(fn(*args))
    if len(lengths) != 1:
        raise ValueError("inconsistent vector lengths")
    return [_scalar(fn(*(x[i] if isinstance(x, list) else x for x in args)))
            for i in range(lengths.pop())]


def _compute(program, env, *, validate=False):
    if type(program) is not list or not 1 <= len(program) <= 48:
        raise ValueError("expected a bounded list of instructions")
    stack = []
    try:
        for token in program:
            if type(token) in (int, float):
                stack.append(_scalar(token))
            elif type(token) is not str or len(token) > 16:
                raise ValueError("invalid operand")
            elif token in env:
                stack.append(env[token])
            elif token in _BINARY:
                right, left = stack.pop(), stack.pop()
                stack.append(1. if validate else _map(_BINARY[token], left, right))
            elif token in _UNARY:
                value = stack.pop()
                stack.append(1. if validate else _map(_UNARY[token], value))
            elif token in _REDUCE and not validate:
                stack.append(_scalar(_REDUCE[token](stack.pop())))
            else:
                raise ValueError("unregistered instruction")
        if len(stack) == 1:
            return _scalar(stack[0])
    except (ArithmeticError, IndexError, TypeError) as exc:
        raise ValueError("invalid arithmetic") from exc
    raise ValueError("expected one result")


class Workbench:
    def __init__(self, raw):
        self._frames = raw["frames"]
        self._program = None

    def restore(self, edit, confirmation):
        """Materialize an already charged edit when reconstructing private state."""
        if (edit.keys() != {"op", "program"} or edit["op"] != "write"
                or confirmation != {"program_sha256": digest(edit["program"])}):
            raise ValueError("inconsistent editor receipt")
        _compute(edit["program"], {"x": 1., "y": 1.}, validate=True)
        self._program = deepcopy(edit["program"])

    def run(self, request):
        if type(request) is not dict:
            raise ValueError("expected structured coding action")
        op = request.get("op")
        if op == "write" and request.keys() == {"op", "program"}:
            program = request["program"]
            _compute(program, {"x": 1., "y": 1.}, validate=True)
            self._program = deepcopy(program)
            return {"program_sha256": digest(program)}
        if self._program:
            if op == "read" and request.keys() == {"op"}:
                return {"op": "write", "program": deepcopy(self._program)}
            if op == "test" and request.keys() == {"op", "values"}:
                values = request["values"]
                if type(values) is list and len(values) == 2:
                    env = dict(zip(("x", "y"), map(_scalar, values)))
                    return {"value": _compute(self._program, env)}
        if op == "reduce" and request.keys() == {"op", "boxes", "outputs", "unit"}:
            return self._reduce(request)
        raise ValueError("unknown coding action or unavailable program")

    def _reduce(self, request):
        fields, unit, boxes = request["outputs"], request["unit"], request["boxes"]
        if (type(boxes) is not list or len(boxes) != len(self._frames)
                or type(fields) is not dict or not 1 <= len(fields) <= 4
                or any(type(k) is not str or not k.isidentifier() or len(k) > 16
                       or k == "unit" for k in fields)
                or type(unit) is not str or not 1 <= len(unit) <= 12):
            raise ValueError("invalid reduction specification")
        vectors = dict(total=[], count=[], median_all=[], mad_all=[])
        for frame, bounds in zip(self._frames, boxes):
            if (type(bounds) is not list or len(bounds) != 4
                    or any(type(x) is not int for x in bounds)):
                raise ValueError("invalid integer slice")
            x, y, w, h = bounds
            rows, flags = frame["pixels"], frame["mask"]
            if not (0 <= x < x+w <= len(rows[0]) and 0 <= y < y+h <= len(rows)):
                raise ValueError("slice outside array")
            whole = [a for row, mask in zip(rows, flags) for a, bad in zip(row, mask) if not bad]
            subset = [rows[j][i] for j in range(y, y+h) for i in range(x, x+w) if not flags[j][i]]
            if len(subset) != w*h:
                raise ValueError("incomplete slice")
            mid = median(whole)
            vectors["total"].append(fsum(subset))
            vectors["count"].append(w*h)
            vectors["median_all"].append(mid)
            vectors["mad_all"].append(median(abs(a - mid) for a in whole))
        return dict({k: _compute(v, vectors) for k, v in fields.items()}, unit=unit)
