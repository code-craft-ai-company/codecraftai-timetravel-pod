"""
    Provides convenience decorators and factory functions for time travel tracing.

    This module contains the :func:`trace_portal` decorator for wrapping
    functions in a :class:`TimeTravelPortal` context, and the :func:`create_gateway`
    factory for easily creating :class:`TimeTravelGateway` instances.
"""

import functools
import inspect

from typing import Optional

from ccai.timetravel.pod.portal import TimeTravelPortal
from ccai.timetravel.pod.gateway import TimeTravelGateway
from ccai.timetravel.pod.traceconfiguration import TraceConfiguration


def _create_predicate_namespace(func, signature: inspect.Signature, args: tuple, kwargs: dict):
    """
        Create the predicate namespace callable for one call of a decorated function.

        A portal predicate on a decorated function is evaluated against the function's
        globals and its bound arguments (defaults applied), not against the frame of
        the decorator's wrapper.  Binding happens only when a predicate is evaluated.

        :param func: The decorated function.
        :param signature: The signature of the decorated function.
        :param args: The positional arguments of the call.
        :param kwargs: The keyword arguments of the call.

        :returns: A callable returning (globals, locals) for predicate evaluation.
    """
    def predicate_namespace():
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        rtnval = (func.__globals__, dict(bound.arguments))
        return rtnval

    return predicate_namespace


def trace_portal(name: str):
    """
        Decorator that wraps a function body in a TimeTravelPortal.

        Supports both sync and async functions.  A predicate set on the portal is
        evaluated against the decorated function's arguments and globals.

        :param name: The portal name.

        :returns: A decorator function.
    """

    def decorator(func):
        signature = inspect.signature(func)

        if inspect.iscoroutinefunction(func):
            @functools.wraps(func)
            async def async_wrapper(*args, **kwargs):
                portal = TimeTravelPortal(
                    name,
                    predicate_namespace=_create_predicate_namespace(func, signature, args, kwargs),
                )
                with portal:
                    rtnval = await func(*args, **kwargs)
                return rtnval
            return async_wrapper
        else:
            @functools.wraps(func)
            def sync_wrapper(*args, **kwargs):
                portal = TimeTravelPortal(
                    name,
                    predicate_namespace=_create_predicate_namespace(func, signature, args, kwargs),
                )
                with portal:
                    rtnval = func(*args, **kwargs)
                return rtnval
            return sync_wrapper

    return decorator


def create_gateway(
    trace_calls: bool = True,
    trace_lines: bool = False,
    trace_variables: bool = False,
    record_inner_portals: bool = False,
    backend_uri: Optional[str] = None,
) -> TimeTravelGateway:
    """
        Create a TimeTravelGateway with common defaults.

        Flattens the most common configuration parameters into keyword
        arguments, avoiding the need to construct TraceConfiguration manually.

        :param trace_calls: Whether to trace call/return events.
        :param trace_lines: Whether to trace line events.
        :param trace_variables: Whether to trace variable snapshots.
        :param record_inner_portals: Whether to record inner portal events.
        :param backend_uri: Optional URI for the stream backend.

        :returns: A configured TimeTravelGateway.
    """
    configuration = TraceConfiguration(
        trace_calls=trace_calls,
        trace_lines=trace_lines,
        trace_variables=trace_variables,
        record_inner_portals=record_inner_portals,
    )
    rtnval = TimeTravelGateway(
        configuration=configuration,
        backend_uri=backend_uri,
    )
    return rtnval
