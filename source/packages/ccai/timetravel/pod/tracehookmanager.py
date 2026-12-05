"""
    Provides the trace hook manager for sys.settrace integration.

    This module contains the :class:`TraceHookManager` class which installs
    a trace function on the current thread and dispatches trace events to
    a callback.

    One dispatching trace function is installed per thread while at least one hook
    manager is installed on it.  The dispatcher hands each new frame to the hook
    manager of the *current context* (see :mod:`contextvars`), so asyncio tasks that
    run interleaved on one event loop thread are traced only by their own portal.
    The trace function that was installed before the first hook manager (a debugger
    or coverage tracer) is restored when the last hook manager is uninstalled.
"""

import contextvars
import os
import sys
import threading

from ccai.timetravel.pod.traceclock import get_trace_clock
from ccai.timetravel.pod.traceconfiguration import TraceConfiguration
from ccai.timetravel.pod.traceevents import CallEvent
from ccai.timetravel.pod.traceevents import ReturnEvent
from ccai.timetravel.pod.traceevents import LineEvent
from ccai.timetravel.pod.traceevents import VariableSnapshotEvent
from ccai.timetravel.pod.traceevents import ExceptionEvent


# Frames of the pod's own modules (portal, gateway, recorders, backends) are never
# traced: a capture describes the application, and the pod's objects must not be
# snapshotted into it.
POD_SOURCE_PREFIX = os.path.dirname(__file__) + os.sep

_active_hook_manager: contextvars.ContextVar = contextvars.ContextVar(
    "ccai_timetravel_hook_manager", default=None
)

_thread_trace = threading.local()


def _dispatch_trace(frame, event, arg):
    """
        The global trace function installed on a thread while hook managers are active.

        :param frame: The new stack frame.
        :param event: The trace event type string (always "call" for a global trace function).
        :param arg: The event-specific argument.

        :returns: The local trace function for the frame, or None to leave it untraced.
    """
    hook_manager = _active_hook_manager.get()
    if hook_manager is None:
        rtnval = None
    else:
        rtnval = hook_manager._trace_function(frame, event, arg)
    return rtnval


class TraceHookManager:
    """
        Manages sys.settrace installation and event dispatch for a single thread.

        Caches configuration booleans as instance attributes to avoid dictionary
        lookups on every trace callback invocation.
    """

    __slots__ = (
        "_record_callback", "_trace_calls", "_trace_lines",
        "_trace_variables", "_clock", "_thread_id", "_previous_manager",
    )

    def __init__(self, configuration: TraceConfiguration, record_callback) -> None:
        """
            Create a TraceHookManager.

            :param configuration: The trace configuration controlling granularity.
            :param record_callback: A callable that accepts a TraceEvent.
        """
        self._record_callback = record_callback
        self._trace_calls = configuration.trace_calls
        self._trace_lines = configuration.trace_lines
        self._trace_variables = configuration.trace_variables
        self._clock = get_trace_clock()
        self._thread_id = threading.get_ident()
        self._previous_manager = None
        return

    def install(self) -> None:
        """
            Install the trace function on the current thread.

            The hook manager becomes the active hook manager of the current context.  The
            first hook manager installed on a thread saves the thread's current trace
            function (``sys.gettrace()``) so that :meth:`uninstall` can restore it.
        """
        self._previous_manager = _active_hook_manager.get()
        _active_hook_manager.set(self)

        install_count = getattr(_thread_trace, "install_count", 0)
        if install_count == 0:
            _thread_trace.previous_trace = sys.gettrace()
            sys.settrace(_dispatch_trace)
        _thread_trace.install_count = install_count + 1
        return

    def uninstall(self) -> None:
        """
            Remove the trace function from the current thread.

            The previously active hook manager of the current context becomes active
            again.  When the last hook manager of the thread is uninstalled, the trace
            function that was installed before the first one is restored.
        """
        _active_hook_manager.set(self._previous_manager)
        self._previous_manager = None

        install_count = getattr(_thread_trace, "install_count", 0)
        if install_count <= 1:
            previous_trace = getattr(_thread_trace, "previous_trace", None)
            _thread_trace.install_count = 0
            _thread_trace.previous_trace = None
            sys.settrace(previous_trace)
        else:
            _thread_trace.install_count = install_count - 1
        return

    def _trace_function(self, frame, event, arg):
        """
            The trace function installed via sys.settrace.

            :param frame: The current stack frame.
            :param event: The trace event type string.
            :param arg: The event-specific argument.

            :returns: This trace function (to remain installed for sub-calls).
        """
        if event == "call" and frame.f_code.co_filename.startswith(POD_SOURCE_PREFIX):
            rtnval = None
            return rtnval

        timestamp_ns = self._clock.timestamp()
        record = self._record_callback

        if event == "call":
            if self._trace_calls:
                call_event = CallEvent(
                    timestamp_ns=timestamp_ns,
                    thread_id=self._thread_id,
                    filename=frame.f_code.co_filename,
                    lineno=frame.f_lineno,
                    function_name=frame.f_code.co_name,
                )
                record(call_event)
            rtnval = self._trace_function
            return rtnval

        elif event == "return":
            if self._trace_calls:
                return_event = ReturnEvent(
                    timestamp_ns=timestamp_ns,
                    thread_id=self._thread_id,
                    filename=frame.f_code.co_filename,
                    lineno=frame.f_lineno,
                    function_name=frame.f_code.co_name,
                    return_value=arg,
                )
                record(return_event)

        elif event == "line":
            if self._trace_lines:
                line_event = LineEvent(
                    timestamp_ns=timestamp_ns,
                    thread_id=self._thread_id,
                    filename=frame.f_code.co_filename,
                    lineno=frame.f_lineno,
                )
                record(line_event)
            if self._trace_variables:
                var_event = VariableSnapshotEvent(
                    timestamp_ns=timestamp_ns,
                    thread_id=self._thread_id,
                    filename=frame.f_code.co_filename,
                    lineno=frame.f_lineno,
                    local_variables=dict(frame.f_locals),
                )
                record(var_event)

        elif event == "exception":
            exc_type, exc_value, exc_tb = arg
            exc_type_name = exc_type.__name__ if exc_type is not None else ""
            exc_value_str = str(exc_value) if exc_value is not None else ""
            exception_event = ExceptionEvent(
                timestamp_ns=timestamp_ns,
                thread_id=self._thread_id,
                filename=frame.f_code.co_filename,
                lineno=frame.f_lineno,
                function_name=frame.f_code.co_name,
                exception_type=exc_type_name,
                exception_value=exc_value_str,
                traceback_str="",
            )
            record(exception_event)

        rtnval = self._trace_function
        return rtnval
