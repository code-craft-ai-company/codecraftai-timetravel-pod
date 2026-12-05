"""
    Tests for the data-only trace value conversion used by the F1.3 serialization format.
"""

import json
import threading

from ccai.timetravel.pod.tracevalues import TRACE_VALUE_MAX_DEPTH
from ccai.timetravel.pod.tracevalues import TRACE_VALUE_MAX_ITEMS
from ccai.timetravel.pod.tracevalues import TRACE_VALUE_MAX_REPR
from ccai.timetravel.pod.tracevalues import TRACE_VALUE_MAX_STRING
from ccai.timetravel.pod.tracevalues import as_trace_value
from ccai.timetravel.pod.tracevalues import is_repr_record


class _ReprRaises:
    """
        An application object whose __repr__ raises.
    """

    def __repr__(self) -> str:
        raise RuntimeError("repr is broken")


def test_json_scalars_are_kept() -> None:
    """
        Verify None, bool, int, float and str values are kept as they are.
    """
    for value in (None, True, False, 0, -7, 2 ** 63 - 1, 1.5, "text"):
        assert as_trace_value(value) == value
        assert type(as_trace_value(value)) is type(value)

    return


def test_containers_become_json_arrays_and_objects() -> None:
    """
        Verify lists, tuples and str-keyed dicts are converted item by item.
    """
    value = {"items": (1, 2, [3, "four"]), "flag": True}

    converted = as_trace_value(value)

    assert converted == {"items": [1, 2, [3, "four"]], "flag": True}

    return


def test_unpicklable_object_becomes_repr_record() -> None:
    """
        Verify an object JSON cannot represent (a lock) becomes a repr record.
    """
    converted = as_trace_value(threading.Lock())

    assert is_repr_record(converted)
    assert converted["$type"] == "_thread.lock"
    assert "lock" in converted["$repr"]
    json.dumps(converted)

    return


def test_non_json_builtins_become_repr_records() -> None:
    """
        Verify sets, bytes, non-finite floats, huge ints and non-str-keyed dicts
        become repr records.
    """
    for value in ({"a set"}, b"bytes", float("nan"), 2 ** 200, {1: "one"}):
        converted = as_trace_value(value)
        assert is_repr_record(converted), value
        json.dumps(converted, allow_nan=False)

    return


def test_repr_that_raises_does_not_escape() -> None:
    """
        Verify an object whose __repr__ raises is still represented.
    """
    converted = as_trace_value(_ReprRaises())

    assert is_repr_record(converted)
    assert converted["$type"].endswith("_ReprRaises")

    return


def test_bounds_are_applied() -> None:
    """
        Verify long strings, long containers and deep nesting become bounded
        repr records.
    """
    long_string = "x" * (TRACE_VALUE_MAX_STRING + 1)
    long_list = list(range(TRACE_VALUE_MAX_ITEMS + 1))
    deep = []
    for _ in range(TRACE_VALUE_MAX_DEPTH + 1):
        deep = [deep]

    assert is_repr_record(as_trace_value(long_string))
    assert len(as_trace_value(long_string)["$repr"]) <= TRACE_VALUE_MAX_REPR
    assert is_repr_record(as_trace_value(long_list))

    converted_deep = as_trace_value(deep)
    innermost = converted_deep
    for _ in range(TRACE_VALUE_MAX_DEPTH):
        innermost = innermost[0]
    assert is_repr_record(innermost)

    return


def test_conversion_is_idempotent() -> None:
    """
        Verify converting a converted value again yields an equal value.
    """
    value = {"lock": threading.Lock(), "values": ({"a"}, 1, "s")}

    once = as_trace_value(value)
    twice = as_trace_value(once)

    assert once == twice

    return
