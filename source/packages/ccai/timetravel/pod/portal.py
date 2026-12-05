"""
    Provides the named portal context manager for scoped time travel tracing.

    This module contains the :class:`TimeTravelPortal` class which manages
    per-thread (and per-task) tracing activation, nested portal depth tracking,
    trace hook installation and the capture recorder used by a portal pass.
"""

import os
import threading
import sys

from typing import Callable, Optional, Tuple

from ccai.timetravel.pod.tracingstate import TracingState
from ccai.timetravel.pod.tracingstate import get_tracing_state
from ccai.timetravel.pod.tracingstate import peek_tracing_state
from ccai.timetravel.pod.tracingstate import set_tracing_state
from ccai.timetravel.pod.tracingstate import is_gateway_active
from ccai.timetravel.pod.portalregistry import get_portal_registry
from ccai.timetravel.pod.gateway import get_active_gateway
from ccai.timetravel.pod.tracehookmanager import TraceHookManager
from ccai.timetravel.pod.traceevents import PortalEnterEvent
from ccai.timetravel.pod.traceevents import PortalExitEvent
from ccai.timetravel.pod.traceclock import get_trace_clock
from ccai.timetravel.pod.backends.registry import create_default_registry
from ccai.timetravel.pod.backends.filebackend import FileStreamBackend
from ccai.timetravel.pod.bufferedwriter import BufferedTraceWriter
from ccai.timetravel.pod.capturesessions import get_capture_session_store
from ccai.timetravel.pod.traceserializer import TraceSerializer
from ccai.timetravel.pod.tracerecorder import TraceRecorder
from ccai.timetravel.pod.safeexpression import evaluate_predicate


PORTAL_WRITER_BUFFER_SIZE = 65536


class PortalTraceRecorder(TraceRecorder):
    """
        A trace recorder that serializes events into a buffered stream backend.

        One recorder can be shared by several threads that trace into the same capture
        destination, so record, flush and close are serialized with a lock.
    """

    def __init__(self, backend) -> None:
        """
            Create a PortalTraceRecorder.

            :param backend: The stream backend (write/close) the events are written to.
        """
        self._lock = threading.Lock()
        self._serializer = TraceSerializer()
        self._writer = BufferedTraceWriter(backend, max_buffer_size=PORTAL_WRITER_BUFFER_SIZE)
        return

    def record(self, event) -> None:
        """
            Serialize and buffer a trace event.

            :param event: The trace event.
        """
        data = self._serializer.serialize(event)
        with self._lock:
            self._writer.write(data)
        return

    def flush(self) -> None:
        """
            Write the buffered events to the stream backend.
        """
        with self._lock:
            self._writer.flush()
        return

    def close(self) -> None:
        """
            Flush the buffered events and close the stream backend.
        """
        with self._lock:
            self._writer.close()
        return


class TimeTravelPortal:
    """
        Named portal context manager for scoped time travel tracing.

        When entered, checks if the gateway is active and if this portal
        is activated. If so, installs a trace hook on the current thread.
        Nested portals increment a depth counter without installing
        additional hooks.
    """

    __slots__ = (
        "_name", "_activated_tracing", "_hook_manager", "_deactivate_on_exit",
        "_predicate_namespace", "_previous_state", "_shared_recorder", "_gateway",
    )

    def __init__(self, name: str, *,
                 predicate_namespace: Optional[Callable[[], Tuple[dict, dict]]] = None) -> None:
        """
            Create a TimeTravelPortal.

            :param name: The name of this portal.
            :param predicate_namespace: Optional callable returning the (globals, locals)
                                        namespaces a portal predicate is evaluated against.
                                        When omitted, the predicate sees the namespaces of
                                        the frame that enters the portal.  The callable is
                                        only invoked when an activated portal has a
                                        predicate.
        """
        self._name = name
        self._activated_tracing = False
        self._hook_manager: Optional[TraceHookManager] = None
        self._deactivate_on_exit = False
        self._predicate_namespace = predicate_namespace
        self._previous_state: Optional[TracingState] = None
        self._shared_recorder = None
        self._gateway = None
        return

    @property
    def name(self) -> str:
        """
            The name of this portal.
        """
        rtnval = self._name
        return rtnval

    def __enter__(self):
        """
            Enter the portal.

            If the gateway is not active or the portal is not activated,
            this is a no-op. If already tracing (nested portal), increments
            depth. Otherwise, activates tracing on this thread.

            :returns: This portal instance.
        """
        # Fast path: if gateway is not active, do nothing
        if not is_gateway_active():
            rtnval = self
            return rtnval

        state = get_tracing_state()

        if state.is_tracing:
            # Already inside an active portal — this is a nested portal
            state.portal_depth += 1
            gateway = get_active_gateway()
            if gateway is not None and gateway.configuration.record_inner_portals:
                clock = get_trace_clock()
                event = PortalEnterEvent(
                    timestamp_ns=clock.timestamp(),
                    thread_id=threading.get_ident(),
                    portal_name=self._name,
                )
                state.recorder.record(event)
            rtnval = self
            return rtnval

        # Check if this portal is activated
        registry = get_portal_registry()
        if not registry.is_portal_active(self._name):
            rtnval = self
            return rtnval

        portal_info = registry.get_portal_info(self._name)
        expression = portal_info.get("expression")
        once = portal_info.get("once", False)

        if expression is not None:
            try:
                if self._predicate_namespace is not None:
                    global_ns, local_ns = self._predicate_namespace()
                else:
                    frame = sys._getframe(1)
                    global_ns = frame.f_globals
                    local_ns = frame.f_locals
                result = evaluate_predicate(
                    expression=expression,
                    global_ns=global_ns,
                    local_ns=local_ns,
                )
                if not result:
                    rtnval = self
                    return rtnval
            except Exception:
                # A predicate that is unsafe, malformed, or raises at runtime
                # fails closed: do not activate tracing.
                rtnval = self
                return rtnval

        # Activate tracing on this thread
        gateway = get_active_gateway()
        if gateway is None:
            rtnval = self
            return rtnval

        recorder = self._open_recorder(gateway, portal_info)
        if recorder is None:
            # The capture session of this portal is gone (closed or expired).
            rtnval = self
            return rtnval

        if once:
            self._deactivate_on_exit = True

        # Create hook manager and install
        hook_manager = TraceHookManager(
            configuration=gateway.configuration,
            record_callback=recorder.record,
        )

        self._hook_manager = hook_manager
        self._activated_tracing = True
        self._gateway = gateway

        # Each activating portal pass gets its own state object, so tasks created from
        # the same context never share it.
        self._previous_state = peek_tracing_state()
        active_state = TracingState()
        active_state.is_tracing = True
        active_state.portal_depth = 1
        active_state.active_portal_name = self._name
        active_state.recorder = recorder
        set_tracing_state(active_state)

        hook_manager.install()

        rtnval = self
        return rtnval

    def __exit__(self, exc_type, exc_val, exc_tb):
        """
            Exit the portal.

            If this portal was not the outermost activating portal, decrements
            depth. Otherwise, tears down tracing on this thread, flushes the
            capture and releases its recorder.

            :returns: False to propagate exceptions.
        """
        if not self._activated_tracing:
            # This portal did not activate tracing
            state = get_tracing_state()
            if state.is_tracing and state.portal_depth > 1:
                # Nested portal exit
                state.portal_depth -= 1
                gateway = get_active_gateway()
                if gateway is not None and gateway.configuration.record_inner_portals:
                    clock = get_trace_clock()
                    event = PortalExitEvent(
                        timestamp_ns=clock.timestamp(),
                        thread_id=threading.get_ident(),
                        portal_name=self._name,
                    )
                    state.recorder.record(event)
            rtnval = False
            return rtnval

        # This portal activated tracing — tear down
        try:
            if self._hook_manager is not None:
                self._hook_manager.uninstall()

            state = get_tracing_state()
            state.reset()
            set_tracing_state(self._previous_state)

            if self._shared_recorder is not None and self._gateway is not None:
                self._gateway.release_recorder(recorder=self._shared_recorder)
        finally:
            self._activated_tracing = False
            self._hook_manager = None
            self._previous_state = None
            self._shared_recorder = None
            self._gateway = None
            if self._deactivate_on_exit:
                get_portal_registry().deactivate_portal(self._name)
                self._deactivate_on_exit = False

        rtnval = False
        return rtnval

    def _open_recorder(self, gateway, portal_info: dict):
        """
            Return the recorder that a portal pass records into.

            The capture destination is chosen by pod code only, never from a caller
            supplied path or URI:

            * with a ``session_id``, the capture file ``<capture_id>.bin`` in the private
              directory of that capture session (opened for append, mode 0600);
            * otherwise the gateway's operator-configured ``backend_uri``, to which the
              opaque ``capture_id`` is handed for resolution;
            * with neither, an in-memory list recorder.

            :param gateway: The active gateway.
            :param portal_info: The portal's registry entry.

            :returns: The recorder, or None when the portal's capture session is unknown.
        """
        capture_id = portal_info.get("capture_id")
        session_id = portal_info.get("session_id")

        if session_id is not None:
            capture_path = get_capture_session_store().resolve_capture_path(
                session_id=session_id, capture_id=capture_id
            )
            if capture_path is None:
                rtnval = None
                return rtnval

            def create_session_recorder():
                backend = FileStreamBackend(file_path=capture_path, append=True)
                session_recorder = PortalTraceRecorder(backend)
                return session_recorder

            recorder = gateway.acquire_recorder(
                destination="session:" + os.path.normcase(capture_path),
                factory=create_session_recorder,
                transient=True,
            )
            self._shared_recorder = recorder

        elif gateway.backend_uri:
            backend_uri = gateway.backend_uri

            def create_backend_recorder():
                backend_registry = create_default_registry()
                backend = backend_registry.create_backend(backend_uri, capture_id=capture_id)
                backend_recorder = PortalTraceRecorder(backend)
                return backend_recorder

            if capture_id is not None:
                destination = "backend:{}#{}".format(backend_uri, capture_id)
            else:
                destination = "backend:{}".format(backend_uri)

            recorder = gateway.acquire_recorder(
                destination=destination,
                factory=create_backend_recorder,
                transient=False,
            )
            self._shared_recorder = recorder

        else:
            # Fallback for when no backend is configured
            recorder = _ListRecorder([])

        rtnval = recorder
        return rtnval


class _ListRecorder:
    """
        A minimal recorder that collects events into a list for testing
        and initial integration purposes.
    """

    def __init__(self, events_list: list) -> None:
        self._events = events_list
        return

    def record(self, event) -> None:
        """
            Record an event into the list.

            :param event: The trace event.
        """
        self._events.append(event)
        return

    def flush(self) -> None:
        """
            No-op flush.
        """
        return

    def close(self) -> None:
        """
            No-op close.
        """
        return
