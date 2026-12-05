"""
    Provides per-thread (and per-task) tracing state management for the time travel pod.

    This module contains the :class:`TracingState` class which tracks whether
    a thread is currently tracing, the active recorder, portal depth, and the
    active portal name. It also provides the gateway-active flag which is a
    process-wide (not thread-local) state.

    The state is held in a :class:`contextvars.ContextVar`.  Every thread starts with
    its own context, so the state is thread-local; in addition every asyncio task runs
    in its own copy of the context, so coroutines that run interleaved on one event
    loop thread each see their own tracing state.
"""

import contextvars

from typing import Optional


class TracingState:
    """
        Per-thread tracing state container.

        Stores the tracing status, active recorder reference, portal nesting
        depth, and the name of the outermost active portal for a single thread.
    """

    def __init__(self) -> None:
        self.is_tracing: bool = False
        self.recorder = None
        self.portal_depth: int = 0
        self.active_portal_name: Optional[str] = None
        return

    def reset(self) -> None:
        """
            Reset the tracing state to defaults.
        """
        self.is_tracing = False
        self.recorder = None
        self.portal_depth = 0
        self.active_portal_name = None
        return


_tracing_state_var: contextvars.ContextVar = contextvars.ContextVar(
    "ccai_timetravel_tracing_state", default=None
)


def get_tracing_state() -> TracingState:
    """
        Return the TracingState for the current thread (or asyncio task), creating it if
        needed.

        :returns: The current TracingState instance.
    """
    state = _tracing_state_var.get()
    if state is None:
        state = TracingState()
        _tracing_state_var.set(state)
    rtnval = state
    return rtnval


def set_tracing_state(state: Optional[TracingState]) -> None:
    """
        Make a TracingState the current state of this thread (or asyncio task).

        A portal that activates tracing installs a fresh state with this function and
        restores the previous one when it exits, so the state of a task is never shared
        with another task that was created from the same context.

        :param state: The state to make current, or None to clear it.
    """
    _tracing_state_var.set(state)
    return


def peek_tracing_state() -> Optional[TracingState]:
    """
        Return the current TracingState without creating one.

        :returns: The current TracingState, or None when none was created yet.
    """
    rtnval = _tracing_state_var.get()
    return rtnval


_gateway_active: bool = False


def is_gateway_active() -> bool:
    """
        Return whether the gateway is currently active.

        :returns: True if the gateway has been entered, False otherwise.
    """
    rtnval = _gateway_active
    return rtnval


def set_gateway_active(active: bool) -> None:
    """
        Set the gateway-active flag.

        :param active: True if the gateway is being entered, False if exiting.
    """
    global _gateway_active
    _gateway_active = active
    return
