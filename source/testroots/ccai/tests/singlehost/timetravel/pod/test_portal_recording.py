"""
    Tests for portal recording: capture lifecycle, data-only values, predicate
    namespaces of decorated functions and per-task tracing state (MYT-134,
    MYT-135, MYT-520, MYT-880).

    Capture files are written to private temporary directories.
"""

import asyncio
import os
import pathlib
import shutil
import sys
import tempfile
import threading

from ccai.timetravel.pod.decorators import trace_portal
from ccai.timetravel.pod.gateway import TimeTravelGateway
from ccai.timetravel.pod.portal import TimeTravelPortal
from ccai.timetravel.pod.portalregistry import get_portal_registry
from ccai.timetravel.pod.reader import TraceFileReader
from ccai.timetravel.pod.traceconfiguration import TraceConfiguration
from ccai.timetravel.pod.traceevents import CallEvent
from ccai.timetravel.pod.traceevents import ReturnEvent
from ccai.timetravel.pod.tracingstate import get_tracing_state


def _cleanup() -> None:
    get_portal_registry().deactivate_all()
    get_tracing_state().reset()
    return


def _work(n: int) -> int:
    total = 0
    for i in range(n):
        total += i
    return total


def _file_uri(path: str) -> str:
    rtnval = pathlib.Path(path).as_uri()
    return rtnval


def test_capture_is_flushed_at_portal_exit_and_recorders_do_not_accumulate() -> None:
    """
        MYT-134: after a portal pass the capture must hold the events, and
        repeated passes must neither truncate the capture nor leak one
        recorder/file handle each.
    """
    workdir = tempfile.mkdtemp(prefix="myt134_")
    capture = os.path.join(workdir, "capture.bin")
    registry = get_portal_registry()
    try:
        registry.activate_portal("myt134")
        gateway = TimeTravelGateway(
            configuration=TraceConfiguration(trace_calls=True), backend_uri=_file_uri(capture)
        )
        with gateway:
            with TimeTravelPortal("myt134"):
                _work(5)
            size_after_one = os.path.getsize(capture)
            for _ in range(20):
                with TimeTravelPortal("myt134"):
                    _work(5)
            size_after_many = os.path.getsize(capture)
            recorders_held = len(gateway._active_recorders)

        assert size_after_one > 0, "capture file is empty after the portal exited"
        assert size_after_many > size_after_one, "later portal passes truncated the capture"
        assert recorders_held <= 1, (
            "gateway holds %d recorders after 21 portal passes" % recorders_held
        )

        with TraceFileReader(capture) as reader:
            events = list(reader.read_events())
        work_calls = [e for e in events if isinstance(e, CallEvent) and e.function_name == "_work"]
        assert len(work_calls) == 21
    finally:
        _cleanup()
        shutil.rmtree(workdir, ignore_errors=True)

    return


def test_capture_id_resolves_next_to_the_configured_file() -> None:
    """
        MYT-016: with a file backend an opaque capture id is resolved by the
        backend to '<capture_id>.bin' next to the configured file.
    """
    workdir = tempfile.mkdtemp(prefix="myt016_file_")
    configured = os.path.join(workdir, "trace.bin")
    registry = get_portal_registry()
    try:
        registry.activate_portal("myt016_file", capture_id="cap7")
        with TimeTravelGateway(backend_uri=_file_uri(configured)):
            with TimeTravelPortal("myt016_file"):
                _work(2)

        assert os.path.getsize(os.path.join(workdir, "cap7.bin")) > 0
        assert not os.path.exists(configured)
    finally:
        _cleanup()
        shutil.rmtree(workdir, ignore_errors=True)

    return


def _make_lock():
    return threading.Lock()


def test_unpicklable_return_value_does_not_break_traced_code() -> None:
    """
        MYT-135: a traced function returning an unpicklable object must still
        return normally to the application, and the value is recorded as a
        repr record.
    """
    workdir = tempfile.mkdtemp(prefix="myt135_")
    capture = os.path.join(workdir, "capture.bin")
    registry = get_portal_registry()
    try:
        registry.activate_portal("myt135")
        config = TraceConfiguration(trace_calls=True, trace_lines=True, trace_variables=True)
        with TimeTravelGateway(configuration=config, backend_uri=_file_uri(capture)):
            try:
                with TimeTravelPortal("myt135"):
                    lock = _make_lock()
            except Exception as xcpt:
                raise AssertionError(
                    f"tracing injected an exception into application code: {xcpt!r}"
                )
        assert lock is not None

        with TraceFileReader(capture) as reader:
            events = list(reader.read_events())
        returns = [e for e in events if isinstance(e, ReturnEvent) and e.function_name == "_make_lock"]
        assert len(returns) == 1
        assert returns[0].return_value["$type"] == "_thread.lock"

        pod_frames = [e for e in events if "ccai" + os.sep + "timetravel" + os.sep + "pod" in getattr(e, "filename", "")]
        assert pod_frames == [], "the pod's own frames were traced"
    finally:
        _cleanup()
        shutil.rmtree(workdir, ignore_errors=True)

    return


@trace_portal("myt520")
def _decorated(user_id, scale=2):
    rtnval = get_tracing_state().is_tracing
    return rtnval


def test_decorated_portal_predicate_sees_function_arguments() -> None:
    """
        MYT-520: a predicate naming a parameter of a @trace_portal function
        must be evaluated against that call's arguments (defaults included).
    """
    registry = get_portal_registry()
    try:
        registry.activate_portal("myt520", expression="user_id == 7 and scale == 2")
        with TimeTravelGateway():
            traced_for_7 = _decorated(7)
            traced_for_8 = _decorated(8)
            traced_for_7_scale_3 = _decorated(user_id=7, scale=3)
        assert traced_for_7, "predicate 'user_id == 7' did not match _decorated(7)"
        assert not traced_for_8
        assert not traced_for_7_scale_3
    finally:
        _cleanup()

    return


def test_async_portals_on_one_loop_do_not_share_tracing_state() -> None:
    """
        MYT-880: two concurrent coroutines with their own @trace_portal must
        each run inside their own portal, not inside the other's, and each
        portal records only its own coroutine.
    """
    registry = get_portal_registry()
    seen = {}
    recorders = {}

    @trace_portal("myt880_a")
    async def handler_a():
        recorders["a"] = get_tracing_state().recorder
        await asyncio.sleep(0.05)
        seen["a_after"] = get_tracing_state().active_portal_name
        _work(1)
        return

    @trace_portal("myt880_b")
    async def handler_b():
        await asyncio.sleep(0)
        recorders["b"] = get_tracing_state().recorder
        seen["b_inside"] = get_tracing_state().active_portal_name
        await asyncio.sleep(0.1)
        seen["b_after_a_exit"] = get_tracing_state().is_tracing
        _work(2)
        return

    async def main():
        await asyncio.gather(handler_a(), handler_b())

    try:
        registry.activate_portal("myt880_a")
        registry.activate_portal("myt880_b")
        with TimeTravelGateway(configuration=TraceConfiguration(trace_calls=True)):
            asyncio.run(main())
        assert seen.get("b_inside") == "myt880_b", (
            "task B ran inside portal %r" % seen.get("b_inside")
        )
        assert seen.get("a_after") == "myt880_a"
        assert seen.get("b_after_a_exit") is True, (
            "task B lost its tracing state when task A's portal exited"
        )

        a_functions = {e.function_name for e in recorders["a"]._events if isinstance(e, CallEvent)}
        b_functions = {e.function_name for e in recorders["b"]._events if isinstance(e, CallEvent)}
        assert "handler_b" not in a_functions
        assert "handler_a" not in b_functions
        assert "_work" in a_functions
        assert "_work" in b_functions, "task B's tracing stopped when task A's portal exited"
    finally:
        _cleanup()

    return


def _previous_tracer(frame, event, arg):
    return None


def test_portal_restores_the_previous_trace_function() -> None:
    """
        MYT-880: a portal must restore a trace function (debugger, coverage)
        that was installed before it, not clear it.
    """
    registry = get_portal_registry()
    original = sys.gettrace()
    try:
        registry.activate_portal("myt880_restore")
        sys.settrace(_previous_tracer)
        with TimeTravelGateway():
            with TimeTravelPortal("myt880_restore"):
                _work(1)
            restored = sys.gettrace()
        sys.settrace(original)
        assert restored is _previous_tracer
    finally:
        sys.settrace(original)
        _cleanup()

    return
