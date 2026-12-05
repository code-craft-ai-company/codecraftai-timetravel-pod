"""
    Provides the conversion of captured Python values into data-only trace values.

    The trace format (F1.3) carries no pickled objects.  Every value the trace hook
    captures (arguments, return values and local variables) is converted by
    :func:`as_trace_value` into a JSON-compatible *trace value* before it is encoded:

    * ``None``, ``bool``, ``str`` (at most ``TRACE_VALUE_MAX_STRING`` characters),
      ``int`` (in the signed or unsigned 64-bit range) and finite ``float`` values are
      kept as they are.
    * ``list`` and ``tuple`` values become JSON arrays and ``dict`` values whose keys are
      all ``str`` become JSON objects, when they hold at most ``TRACE_VALUE_MAX_ITEMS``
      items and are nested no deeper than ``TRACE_VALUE_MAX_DEPTH``.  Their items are
      converted by the same rules.
    * Every other value (including subclasses of the types above) becomes a *repr record*,
      a JSON object with exactly two string members: ``"$type"``, the qualified type name,
      and ``"$repr"``, a bounded ``repr`` of the value.

    Converting a value never pickles or reconstructs an application object, so reading a
    trace can never execute code.
"""

import math
import reprlib

from typing import Any


TRACE_VALUE_MAX_DEPTH = 4
TRACE_VALUE_MAX_ITEMS = 100
TRACE_VALUE_MAX_STRING = 4096
TRACE_VALUE_MAX_REPR = 512

TRACE_VALUE_TYPE_KEY = "$type"
TRACE_VALUE_REPR_KEY = "$repr"

_REPR_RECORD_KEYS = frozenset({TRACE_VALUE_TYPE_KEY, TRACE_VALUE_REPR_KEY})

_INT_MIN = -(2 ** 63)
_INT_MAX = (2 ** 64) - 1

# Integers wider than this are not converted to decimal text at all; Python refuses to
# convert integers with more than 4300 digits and the conversion is quadratic.
_INT_REPR_MAX_BITS = 4096


class _BoundedRepr(reprlib.Repr):
    """
        A ``reprlib.Repr`` whose limits bound the text stored in a repr record.

        ``reprlib`` falls back to ``<Type instance at 0x...>`` when an object's own
        ``__repr__`` raises an ordinary exception, so representing a value cannot inject
        an exception into the traced application.
    """

    def __init__(self) -> None:
        super().__init__()
        self.maxlevel = 3
        self.maxstring = 256
        self.maxother = TRACE_VALUE_MAX_REPR
        self.maxlong = 256
        return


_BOUNDED_REPR = _BoundedRepr()


def qualified_type_name(value: Any) -> str:
    """
        Return the qualified type name used in a repr record.

        :param value: The value whose type is named.

        :returns: ``"<module>.<qualname>"`` of the value's type.
    """
    value_type = type(value)
    module_name = getattr(value_type, "__module__", None) or "builtins"
    type_name = getattr(value_type, "__qualname__", None) or value_type.__name__
    rtnval = "{}.{}".format(module_name, type_name)
    return rtnval


def as_repr_record(value: Any) -> dict:
    """
        Return the repr record for a value.

        :param value: The value to represent.

        :returns: A dict ``{"$type": <qualified type name>, "$repr": <bounded repr>}``.
    """
    if type(value) is int and value.bit_length() > _INT_REPR_MAX_BITS:
        repr_text = "<int of {} bits>".format(value.bit_length())
    else:
        repr_text = _BOUNDED_REPR.repr(value)

    if len(repr_text) > TRACE_VALUE_MAX_REPR:
        repr_text = repr_text[:TRACE_VALUE_MAX_REPR - 3] + "..."

    rtnval = {
        TRACE_VALUE_TYPE_KEY: qualified_type_name(value),
        TRACE_VALUE_REPR_KEY: repr_text,
    }
    return rtnval


def is_repr_record(value: Any) -> bool:
    """
        Return True when a value is a repr record.

        :param value: The value to check.

        :returns: True for a dict with exactly the ``"$type"`` and ``"$repr"`` string members.
    """
    rtnval = False
    if type(value) is dict and value.keys() == _REPR_RECORD_KEYS:
        type_text = value[TRACE_VALUE_TYPE_KEY]
        repr_text = value[TRACE_VALUE_REPR_KEY]
        rtnval = type(type_text) is str and type(repr_text) is str
    return rtnval


def as_trace_value(value: Any, depth: int = 0) -> Any:
    """
        Convert a captured value into a data-only trace value.

        The conversion is idempotent: converting a trace value again returns an equal value.

        :param value: The captured value.
        :param depth: The nesting depth of the value (0 for a top-level value).

        :returns: A JSON-compatible trace value.
    """
    value_type = type(value)

    if value is None or value_type is bool:
        rtnval = value
    elif value_type is int:
        if _INT_MIN <= value <= _INT_MAX:
            rtnval = value
        else:
            rtnval = as_repr_record(value)
    elif value_type is float:
        if math.isfinite(value):
            rtnval = value
        else:
            rtnval = as_repr_record(value)
    elif value_type is str:
        if len(value) <= TRACE_VALUE_MAX_STRING:
            rtnval = value
        else:
            rtnval = as_repr_record(value)
    elif value_type is list or value_type is tuple:
        if depth < TRACE_VALUE_MAX_DEPTH and len(value) <= TRACE_VALUE_MAX_ITEMS:
            rtnval = [as_trace_value(item, depth + 1) for item in value]
        else:
            rtnval = as_repr_record(value)
    elif value_type is dict:
        if is_repr_record(value):
            rtnval = dict(value)
        elif (depth < TRACE_VALUE_MAX_DEPTH and len(value) <= TRACE_VALUE_MAX_ITEMS
                and all(type(key) is str for key in value)):
            rtnval = {key: as_trace_value(item, depth + 1) for key, item in value.items()}
        else:
            rtnval = as_repr_record(value)
    else:
        rtnval = as_repr_record(value)

    return rtnval
