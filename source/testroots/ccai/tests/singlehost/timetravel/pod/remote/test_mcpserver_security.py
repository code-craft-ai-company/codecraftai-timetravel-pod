"""
    Security and lifecycle tests for the MCP server (MYT-015, MYT-016, MYT-017,
    MYT-252, MYT-521, MYT-652).

    All listeners bind 127.0.0.1 only.  Capture files are written to private
    temporary directories.
"""

import asyncio
import json
import os
import shutil
import socket
import stat
import tempfile
import time

import mcp.types as types

from ccai.timetravel.pod.remote.mcpserver import McpServer
from ccai.timetravel.pod.portalregistry import get_portal_registry
from ccai.timetravel.pod.gateway import TimeTravelGateway
from ccai.timetravel.pod.portal import TimeTravelPortal
from ccai.timetravel.pod.traceconfiguration import TraceConfiguration
from ccai.timetravel.pod.traceserializer import TraceSerializer
from ccai.timetravel.pod.traceevents import VariableSnapshotEvent
from ccai.timetravel.pod.tracingstate import get_tracing_state


MARKER_VALUE = "MYTHOS-PLANTED-MARKER"


def _call_tool(server: McpServer, name: str, arguments: dict, with_token: bool = True) -> tuple:
    """
        Invoke an MCP tool through the server's registered request handler.

        :param server: The server.
        :param name: The tool name.
        :param arguments: The tool arguments.
        :param with_token: If True the server's auth token is added to the arguments.

        :returns: A tuple of (is_error, text).
    """
    arguments = dict(arguments)
    if with_token:
        arguments["auth_token"] = server.auth_token

    async def _run():
        handler = server._server.request_handlers[types.CallToolRequest]
        req = types.CallToolRequest(
            method="tools/call",
            params={"name": name, "arguments": arguments},
        )
        res = await handler(req)
        if hasattr(res, "root"):
            res = res.root
        first = res.content[0]
        text = first.text if hasattr(first, "text") else first["text"]
        rtnval = (bool(getattr(res, "isError", False)), text)
        return rtnval

    rtnval = asyncio.run(_run())
    return rtnval


def _write_marker_capture(path: str, value=MARKER_VALUE) -> None:
    """
        Write a data-only trace capture holding one VariableSnapshotEvent
        whose 'marker' local is ``value``.
    """
    event = VariableSnapshotEvent(
        timestamp_ns=1, thread_id=1, filename="planted.py", lineno=7,
        local_variables={"marker": value},
    )
    with open(path, "wb") as f:
        f.write(TraceSerializer().serialize(event))
    return


def _free_loopback_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    rtnval = port
    return rtnval


def _wait_for_listener(port: int, timeout: float = 5.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.05)
    raise AssertionError(f"listener on 127.0.0.1:{port} never came up")


def _read_json_line(sock_file) -> dict:
    line = sock_file.readline()
    if not line:
        raise AssertionError("the MCP server closed the connection")
    rtnval = json.loads(line.decode("utf-8"))
    return rtnval


def _tcp_tool_call(port: int, tool_arguments: dict) -> dict:
    """
        Run an MCP session over the TCP transport: initialize, then call
        activate_portal with the given arguments.

        :returns: The JSON-RPC response to the tool call.
    """
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock_file = sock.makefile("rwb")
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-06-18", "capabilities": {},
                "clientInfo": {"name": "test", "version": "1"}}},
        ]
        sock_file.write((json.dumps(messages[0]) + "\n").encode("utf-8"))
        sock_file.flush()
        _read_json_line(sock_file)

        notification = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "activate_portal", "arguments": tool_arguments}}
        sock_file.write((json.dumps(notification) + "\n").encode("utf-8"))
        sock_file.write((json.dumps(call) + "\n").encode("utf-8"))
        sock_file.flush()

        response = _read_json_line(sock_file)
        while response.get("id") != 2:
            response = _read_json_line(sock_file)
    rtnval = response
    return rtnval


def test_query_capture_rejects_path_outside_any_registered_session() -> None:
    """
        MYT-015: query_capture with an unknown session_id and an absolute
        capture_id must not open a file outside the session directory.
    """
    workdir = tempfile.mkdtemp(prefix="myt015_")
    try:
        planted = os.path.join(workdir, "planted.bin")
        _write_marker_capture(planted)

        server = McpServer()
        is_error, text = _call_tool(server, "query_capture", {
            "session_id": "never-created",
            "capture_id": planted,
        })
        assert MARKER_VALUE not in text, (
            "query_capture read a file outside the session dir: " + text
        )
        assert is_error, "query_capture accepted an unregistered session_id"
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    return


def test_query_capture_rejects_dotdot_escape_from_registered_session() -> None:
    """
        MYT-015: a registered session plus a '../' capture_id must not reach a
        file outside that session's directory.
    """
    server = McpServer()
    is_error, text = _call_tool(server, "create_session", {})
    session = json.loads(text)
    outside_dir = tempfile.mkdtemp(prefix="myt015_outside_")
    try:
        planted = os.path.join(outside_dir, "planted.bin")
        _write_marker_capture(planted)
        rel = os.path.relpath(planted, session["session_dir"])
        assert rel.startswith("..")

        is_error, text = _call_tool(server, "query_capture", {
            "session_id": session["session_id"],
            "capture_id": rel,
        })
        assert MARKER_VALUE not in text, (
            "query_capture followed '../' out of the session dir: " + text
        )
        assert is_error
    finally:
        _call_tool(server, "close_session", {"session_id": session["session_id"]})
        shutil.rmtree(outside_dir, ignore_errors=True)

    return


def test_list_captures_rejects_unregistered_session() -> None:
    """
        MYT-015 (list_captures part): an unknown / '../' session_id must not
        produce a directory listing.
    """
    outside_dir = tempfile.mkdtemp(prefix="myt015_list_")
    try:
        _write_marker_capture(os.path.join(outside_dir, "someone_elses.bin"))
        traversal_id = "x/../" + os.path.relpath(outside_dir, tempfile.gettempdir())

        server = McpServer()
        is_error, text = _call_tool(server, "list_captures", {"session_id": traversal_id})
        assert "someone_elses.bin" not in text, (
            "list_captures listed a directory outside any session: " + text
        )
        assert is_error
    finally:
        shutil.rmtree(outside_dir, ignore_errors=True)

    return


def test_activate_portal_rejects_uri_capture_id_and_does_not_overwrite_file() -> None:
    """
        MYT-016: a caller-supplied capture_id must never be used as a backend
        URI.  'file:///<victim>' must be rejected and the victim left intact.
    """
    workdir = tempfile.mkdtemp(prefix="myt016_")
    registry = get_portal_registry()
    try:
        victim = os.path.join(workdir, "victim.txt")
        with open(victim, "w") as f:
            f.write("important operator data")

        server = McpServer()
        is_error, text = _call_tool(server, "activate_portal", {
            "name": "myt016_portal",
            "capture_id": "file://" + victim,
        })

        if not is_error:
            # Drive one portal pass the way the application would.
            with TimeTravelGateway():
                with TimeTravelPortal("myt016_portal"):
                    sum(range(3))

        with open(victim, "rb") as f:
            content = f.read()
        assert content == b"important operator data", (
            "activate_portal capture_id overwrote an arbitrary file: %r" % content[:40]
        )
        assert is_error, "activate_portal accepted a URI as capture_id"
    finally:
        registry.deactivate_all()
        get_tracing_state().reset()
        shutil.rmtree(workdir, ignore_errors=True)

    return


def test_activate_portal_rejects_unregistered_session_and_traversal() -> None:
    """
        MYT-016: session_id must be a registered session and capture_id a
        plain name; neither may move the capture outside the session dir.
    """
    registry = get_portal_registry()
    try:
        server = McpServer()
        is_error, text = _call_tool(server, "activate_portal", {
            "name": "myt016_portal_b",
            "session_id": "never-created",
            "capture_id": "../../escaped",
        })
        assert is_error
        assert not registry.is_portal_active("myt016_portal_b")

        is_error, text = _call_tool(server, "activate_portal", {
            "name": "myt016_portal_b",
            "session_id": "never-created",
        })
        assert is_error
        assert not registry.is_portal_active("myt016_portal_b")
    finally:
        registry.deactivate_all()

    return


def test_tool_call_without_auth_token_is_rejected() -> None:
    """
        MYT-017: every tool call must carry the server's auth token, which is
        generated when none is configured.
    """
    registry = get_portal_registry()
    try:
        server = McpServer()
        assert isinstance(server.auth_token, str) and len(server.auth_token) >= 32

        is_error, text = _call_tool(server, "activate_portal", {"name": "myt017_no_token"},
                                    with_token=False)
        assert is_error
        assert not registry.is_portal_active("myt017_no_token")

        is_error, text = _call_tool(server, "activate_portal",
                                    {"name": "myt017_no_token", "auth_token": "wrong"},
                                    with_token=False)
        assert is_error
        assert not registry.is_portal_active("myt017_no_token")
    finally:
        registry.deactivate_all()

    return


def test_loopback_tcp_transport_rejects_http_cross_protocol_request() -> None:
    """
        MYT-017: an HTTP POST (as a browser would send it) carrying JSON-RPC
        lines in its body must not be able to run MCP tools on the loopback TCP
        transport.
    """
    registry = get_portal_registry()
    registry.deactivate_all()
    port = _free_loopback_port()
    server = McpServer()
    server.start_background_tcp("127.0.0.1", port)
    try:
        _wait_for_listener(port)
        body_lines = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-06-18", "capabilities": {},
                "clientInfo": {"name": "page", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
                "name": "activate_portal",
                "arguments": {"name": "myt017_csrf_probe"}}},
        ]
        body = "".join(json.dumps(m) + "\n" for m in body_lines).encode()
        head = (
            "POST / HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\n"
            "Origin: http://evil.example\r\n"
            "Content-Type: text/plain;charset=UTF-8\r\n"
            f"Content-Length: {len(body)}\r\n"
            "\r\n"
        ).encode()
        with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
            sock.sendall(head + body)
            received = b""
            deadline = time.time() + 3
            while time.time() < deadline:
                try:
                    chunk = sock.recv(65536)
                except socket.timeout:
                    break
                if not chunk:
                    break
                received += chunk
        assert received == b"", "the server answered an HTTP request: %r" % received[:200]
        assert not registry.is_portal_active("myt017_csrf_probe"), (
            "HTTP cross-protocol POST ran activate_portal on the MCP TCP transport"
        )
    finally:
        server.stop()
        registry.deactivate_all()

    return


def test_tcp_transport_serves_authenticated_tool_calls() -> None:
    """
        MYT-017: the TCP transport still serves an MCP client that presents the
        token, and refuses a tool call without it.
    """
    registry = get_portal_registry()
    registry.deactivate_all()
    port = _free_loopback_port()
    server = McpServer()
    server.start_background_tcp("127.0.0.1", port)
    try:
        _wait_for_listener(port)

        response = _tcp_tool_call(port, {"name": "myt017_tcp_no_token"})
        assert response["result"]["isError"] is True
        assert not registry.is_portal_active("myt017_tcp_no_token")

        response = _tcp_tool_call(port, {"name": "myt017_tcp_token", "auth_token": server.auth_token})
        assert response["result"].get("isError") is not True
        assert registry.is_portal_active("myt017_tcp_token")
    finally:
        server.stop()
        registry.deactivate_all()

    return


def test_session_dir_is_private() -> None:
    """
        MYT-252: session directories must not be group/world accessible.
    """
    server = McpServer()
    is_error, text = _call_tool(server, "create_session", {})
    session = json.loads(text)
    try:
        if os.name == "posix":
            mode = stat.S_IMODE(os.stat(session["session_dir"]).st_mode)
            assert mode & 0o077 == 0, "session dir mode is %o" % mode
    finally:
        _call_tool(server, "close_session", {"session_id": session["session_id"]})

    return


def _traced_work(user_name: str) -> str:
    tags = {"a set", "of strings"}
    greeting = "hello " + user_name
    return greeting + str(len(tags))


def test_session_capture_is_written_privately_and_queryable() -> None:
    """
        MYT-016 / MYT-252 / MYT-652 / MYT-134: a portal activated into a session
        writes a private capture that is complete when the portal exits and can
        be queried even though its locals hold non-JSON values.
    """
    registry = get_portal_registry()
    server = McpServer()
    is_error, text = _call_tool(server, "create_session", {})
    session = json.loads(text)
    try:
        is_error, text = _call_tool(server, "activate_portal", {
            "name": "session_portal",
            "session_id": session["session_id"],
            "capture_id": "cap1",
        })
        assert not is_error, text

        config = TraceConfiguration(trace_calls=True, trace_lines=True, trace_variables=True)
        with TimeTravelGateway(configuration=config):
            with TimeTravelPortal("session_portal"):
                _traced_work("alice")

            is_error, text = _call_tool(server, "list_captures", {"session_id": session["session_id"]})
            assert not is_error, text
            assert json.loads(text)["captures"] == ["cap1.bin"]

            capture_path = os.path.join(session["session_dir"], "cap1.bin")
            if os.name == "posix":
                mode = stat.S_IMODE(os.stat(capture_path).st_mode)
                assert mode & 0o077 == 0, "capture file mode is %o" % mode

            is_error, text = _call_tool(server, "query_capture", {
                "session_id": session["session_id"],
                "capture_id": "cap1",
                "variable_name": "tags",
            })
        assert not is_error, "query_capture failed: " + text
        results = json.loads(text)["results"]
        assert len(results) > 0
        assert results[-1]["value"]["$type"] == "builtins.set"
    finally:
        registry.deactivate_all()
        get_tracing_state().reset()
        _call_tool(server, "close_session", {"session_id": session["session_id"]})

    return


def test_stop_closes_tcp_listener() -> None:
    """
        MYT-521: after stop() the TCP transport must no longer accept
        connections.
    """
    port = _free_loopback_port()
    server = McpServer()
    server.start_background_tcp("127.0.0.1", port)
    _wait_for_listener(port)
    server.stop()

    still_accepting = False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            still_accepting = True
    except OSError:
        still_accepting = False
    assert not still_accepting, "McpServer.stop() left the TCP listener accepting"

    return


def test_query_capture_returns_non_json_locals() -> None:
    """
        MYT-652: a capture whose locals hold non-JSON values (set, bytes, an
        object) must still be returned by query_capture.
    """
    server = McpServer()
    is_error, text = _call_tool(server, "create_session", {})
    session = json.loads(text)
    try:
        path = os.path.join(session["session_dir"], "cap1.bin")
        _write_marker_capture(path, value={"a set", "of strings"})
        is_error, text = _call_tool(server, "query_capture", {
            "session_id": session["session_id"],
            "capture_id": "cap1",
        })
        assert not is_error, "query_capture failed on non-JSON locals: " + text
    finally:
        _call_tool(server, "close_session", {"session_id": session["session_id"]})

    return
