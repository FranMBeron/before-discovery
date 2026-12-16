"""Reject implicit type conversions before hashing JSON evidence."""
from math import isfinite


def check_json(value):
    # json.dumps silently coerces tuple values and non-string keys on round trip.
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise ValueError("expected string keys")
            key.encode("utf-8")
            check_json(item)
    elif type(value) is list:
        for item in value:
            check_json(item)
    elif type(value) is str:
        value.encode("utf-8")
    elif type(value) is float and not isfinite(value):
        raise ValueError("expected a finite number")
    elif value is not None and type(value) not in (bool, int, float):
        raise ValueError("expected a JSON value")
