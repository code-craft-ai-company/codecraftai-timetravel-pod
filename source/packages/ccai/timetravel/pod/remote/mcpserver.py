"""
    Provides an MCP (Model Context Protocol) server for time travel pod management.

    This module contains the :class:`McpServer` which runs an MCP server, exposing
    tools that allow an agent to live debug Python applications by activating
    and deactivating time travel portals.
"""

import asyncio
import hmac
import logging
import secrets
import threading

from typing import Any, Optional

import mcp.server.stdio
import mcp.types as types
from mcp.server import Server

import os
import json
import time

from ccai.timetravel.pod.capturesessions import get_capture_session_store
from ccai.timetravel.pod.capturesessions import normalize_capture_id
from ccai.timetravel.pod.portalregistry import get_portal_registry
from ccai.timetravel.pod.reader import TraceFileReader
from ccai.timetravel.pod.timeline import TimelineBuilder
from ccai.timetravel.pod.traceevents import VariableSnapshotEvent
from ccai.timetravel.pod.safeexpression import validate_expression


logger = logging.getLogger(__name__)

# Number of random bytes in a generated MCP auth token.
MCP_AUTH_TOKEN_BYTES = 32

# Seconds between scans for expired capture sessions.
SESSION_CLEANUP_INTERVAL = 60.0

# Mode of the Unix domain socket created by the pipe transport.
MCP_PIPE_SOCKET_MODE = 0o600

# Seconds stop() waits for the background server thread of the tcp/pipe transports.
MCP_STOP_JOIN_TIMEOUT = 5.0

_AUTH_TOKEN_PROPERTY = {
    "type": "string",
    "description": "The MCP auth token of this pod; required on every tool call."
}


class McpServer:
    """
        MCP Server for remote portal management via the Model Context Protocol.

        Exposes tools: create_session, renew_session, close_session, list_captures,
        query_capture, list_portals, activate_portal, deactivate_portal.

        Every tool call, on every transport (stdio, tcp and pipe), must carry the
        server's auth token in the ``auth_token`` argument.  The token is the one
        given to the constructor or, when none is given, a random token generated
        when the server is created (read it from :attr:`auth_token`).
    """

    def __init__(self, name: str = "timetravel-pod",
                 auth_token: Optional[str] = None) -> None:
        """
            Create an McpServer.

            :param name: The name of the MCP server.
            :param auth_token: Optional shared-secret token; when omitted a random
                               token is generated.  Every tool call must supply a
                               matching ``auth_token`` argument.
        """
        self._name = name
        if auth_token is None:
            auth_token = secrets.token_urlsafe(MCP_AUTH_TOKEN_BYTES)
        self._auth_token = auth_token
        self._server = Server(name)
        self._setup_tools()
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._serve_task: Optional[asyncio.Task] = None
        self._client_tasks: set = set()
        self._lifecycle_lock = threading.Lock()
        self._stop_join_timeout = 0.1
        self._running = False
        self._sessions: dict[str, dict[str, Any]] = {}
        self._session_lock = threading.Lock()
        self._stop_event = threading.Event()

        self._cleanup_thread = threading.Thread(target=self._cleanup_sessions_loop, daemon=True)
        self._cleanup_thread.start()
        return

    @property
    def auth_token(self) -> str:
        """
            The token every tool call must carry in its ``auth_token`` argument.
        """
        rtnval = self._auth_token
        return rtnval

    def _require_auth(self, *, arguments: dict) -> None:
        """
            Enforce the shared-secret token on a tool call.

            Every tool call must carry a matching ``auth_token`` argument; the
            comparison is constant-time.

            :param arguments: The tool-call arguments dict.

            :raises: ValueError
        """
        provided = arguments.get("auth_token")
        if not isinstance(provided, str):
            raise ValueError("Missing 'auth_token' argument")

        if not hmac.compare_digest(provided, self._auth_token):
            raise ValueError("Invalid 'auth_token'")
        return

    def _cleanup_sessions_loop(self) -> None:
        """
            Background loop to clean up expired sessions.
        """
        while not self._stop_event.wait(SESSION_CLEANUP_INTERVAL):
            now = time.time()
            expired_sessions = []

            with self._session_lock:
                for session_id, info in self._sessions.items():
                    if now > info["expires_at"]:
                        expired_sessions.append(session_id)

                dirs_to_clean = []
                for session_id in expired_sessions:
                    info = self._sessions.pop(session_id)
                    dirs_to_clean.append((session_id, info["dir"]))

            for session_id, session_dir in dirs_to_clean:
                try:
                    get_capture_session_store().close_session(session_id=session_id)
                    logger.info("Cleaned up expired session: %s", session_id)
                except Exception as e:
                    logger.error("Failed to clean up session directory %s: %s", session_dir, e)
        return

    def _get_session_dir(self, *, session_id: Any) -> str:
        """
            Return the directory of a session created by this server, renewing it.

            Only sessions created by ``create_session`` (and not yet closed or expired)
            are known; any other session id is rejected.

            :param session_id: The session id supplied by the caller.

            :returns: The session directory.

            :raises: ValueError
        """
        if not session_id or not isinstance(session_id, str):
            raise ValueError("Missing 'session_id' argument")

        with self._session_lock:
            info = self._sessions.get(session_id)
            if info is None:
                raise ValueError(f"Session not found or expired: {session_id}")
            # Implicitly renew for 30 minutes on use, or retain the existing longer expiration
            info["expires_at"] = max(info["expires_at"], time.time() + (30 * 60))
            rtnval = info["dir"]
        return rtnval

    def _setup_tools(self) -> None:
        """
            Setup the MCP tools exposed by this server.
        """
        @self._server.list_tools()
        async def handle_list_tools() -> list:
            return [
                types.Tool(
                    name="create_session",
                    description="Create a new time travel session. Returns a session ID and creates a temporary directory for captures.",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "auth_token": _AUTH_TOKEN_PROPERTY,
                            "timespan": {
                                "type": "integer",
                                "description": "Optional timespan in minutes to keep the session alive (max 1440, default 30)."
                            }
                        },
                        "required": ["auth_token"]
                    }
                ),
                types.Tool(
                    name="renew_session",
                    description="Renew an existing time travel session, extending its expiration time.",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "auth_token": _AUTH_TOKEN_PROPERTY,
                            "session_id": {
                                "type": "string",
                                "description": "The session ID."
                            },
                            "timespan": {
                                "type": "integer",
                                "description": "Optional timespan in minutes to extend the session (max 1440, default 30)."
                            }
                        },
                        "required": ["auth_token", "session_id"]
                    }
                ),
                types.Tool(
                    name="close_session",
                    description="Close a time travel session immediately, deleting all stored captures.",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "auth_token": _AUTH_TOKEN_PROPERTY,
                            "session_id": {
                                "type": "string",
                                "description": "The session ID to close."
                            }
                        },
                        "required": ["auth_token", "session_id"]
                    }
                ),
                types.Tool(
                    name="list_captures",
                    description="List all captures within a given session.",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "auth_token": _AUTH_TOKEN_PROPERTY,
                            "session_id": {
                                "type": "string",
                                "description": "The session ID."
                            }
                        },
                        "required": ["auth_token", "session_id"]
                    }
                ),
                types.Tool(
                    name="query_capture",
                    description="Query variables and states from a captured time travel trace.",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "auth_token": _AUTH_TOKEN_PROPERTY,
                            "session_id": {
                                "type": "string",
                                "description": "The session ID."
                            },
                            "capture_id": {
                                "type": "string",
                                "description": "The capture ID (a name as returned by list_captures, never a path)."
                            },
                            "line_number": {
                                "type": "integer",
                                "description": "Optional line number to query state at."
                            },
                            "variable_name": {
                                "type": "string",
                                "description": "Optional variable name to query."
                            }
                        },
                        "required": ["auth_token", "session_id", "capture_id"]
                    }
                ),
                types.Tool(
                    name="list_portals",
                    description="List all registered time travel portals and their activation state.",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "auth_token": _AUTH_TOKEN_PROPERTY
                        },
                        "required": ["auth_token"]
                    }
                ),
                types.Tool(
                    name="activate_portal",
                    description="Activate a time travel portal by name.",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "auth_token": _AUTH_TOKEN_PROPERTY,
                            "name": {
                                "type": "string",
                                "description": "The name of the portal to activate."
                            },
                            "expression": {
                                "type": "string",
                                "description": "Optional Python expression evaluated against the portal's locals to conditionally activate tracing."
                            },
                            "once": {
                                "type": "boolean",
                                "description": "If true, deactivate the portal immediately after a single trace activation."
                            },
                            "capture_id": {
                                "type": "string",
                                "description": "Optional opaque capture ID (1-64 letters, digits, '_' or '-'; never a path or URI). With a session_id a random ID is generated when omitted; without one the ID is resolved by the pod's configured stream backend."
                            },
                            "session_id": {
                                "type": "string",
                                "description": "Optional ID of a session created by create_session. If provided, the capture is stored in that session."
                            }
                        },
                        "required": ["auth_token", "name"]
                    }
                ),
                types.Tool(
                    name="deactivate_portal",
                    description="Deactivate a time travel portal by name.",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "auth_token": _AUTH_TOKEN_PROPERTY,
                            "name": {
                                "type": "string",
                                "description": "The name of the portal to deactivate."
                            }
                        },
                        "required": ["auth_token", "name"]
                    }
                )
            ]

        @self._server.call_tool()
        async def handle_call_tool(name: str, arguments: dict) -> list:
            self._require_auth(arguments=arguments)
            if name == "create_session":
                timespan = arguments.get("timespan", 30)
                try:
                    timespan = int(timespan)
                except ValueError:
                    raise ValueError("'timespan' must be an integer")
                if timespan <= 0 or timespan > 1440:
                    raise ValueError("'timespan' must be between 1 and 1440 minutes")

                # The session directory is created private (mode 0700) under an
                # unpredictable name; the session id is not part of the path.
                session_id, session_dir = get_capture_session_store().create_session()

                expires_at = time.time() + (timespan * 60)
                with self._session_lock:
                    self._sessions[session_id] = {
                        "dir": session_dir,
                        "expires_at": expires_at
                    }

                return [{"type": "text", "text": json.dumps({"session_id": session_id, "session_dir": session_dir, "expires_at": expires_at})}]
            elif name == "renew_session":
                session_id = arguments.get("session_id")
                if not session_id:
                    raise ValueError("Missing 'session_id' argument")

                timespan = arguments.get("timespan", 30)
                try:
                    timespan = int(timespan)
                except ValueError:
                    raise ValueError("'timespan' must be an integer")
                if timespan <= 0 or timespan > 1440:
                    raise ValueError("'timespan' must be between 1 and 1440 minutes")

                with self._session_lock:
                    if session_id not in self._sessions:
                        raise ValueError(f"Session not found or expired: {session_id}")

                    expires_at = time.time() + (timespan * 60)
                    self._sessions[session_id]["expires_at"] = expires_at

                return [{"type": "text", "text": json.dumps({"session_id": session_id, "expires_at": expires_at})}]
            elif name == "close_session":
                session_id = arguments.get("session_id")
                if not session_id:
                    raise ValueError("Missing 'session_id' argument")

                with self._session_lock:
                    if session_id not in self._sessions:
                        raise ValueError(f"Session not found or already closed: {session_id}")

                    info = self._sessions.pop(session_id)
                    session_dir = info["dir"]

                try:
                    get_capture_session_store().close_session(session_id=session_id)
                except Exception as e:
                    logger.error("Failed to clean up session directory %s: %s", session_dir, e)
                    raise ValueError(f"Session closed but failed to clean up directory: {e}")

                return [{"type": "text", "text": json.dumps({"session_id": session_id, "status": "closed"})}]
            elif name == "list_captures":
                session_id = arguments.get("session_id")
                self._get_session_dir(session_id=session_id)

                captures = get_capture_session_store().list_capture_files(session_id=session_id)
                if captures is None:
                    raise ValueError(f"Session not found or expired: {session_id}")
                return [{"type": "text", "text": json.dumps({"captures": captures})}]
            elif name == "query_capture":
                session_id = arguments.get("session_id")
                capture_id = arguments.get("capture_id")
                line_number = arguments.get("line_number")
                variable_name = arguments.get("variable_name")

                if not session_id or not capture_id:
                    raise ValueError("Missing 'session_id' or 'capture_id' argument")

                # Only a session created by this server, and only a capture name inside
                # its private directory, can be read; never a caller-supplied path.
                self._get_session_dir(session_id=session_id)
                capture_path = get_capture_session_store().resolve_capture_path(
                    session_id=session_id, capture_id=capture_id
                )
                if capture_path is None:
                    raise ValueError(f"Session not found or expired: {session_id}")

                if not os.path.exists(capture_path):
                    raise ValueError(f"Capture not found: {normalize_capture_id(capture_id=capture_id)}")

                builder = TimelineBuilder()
                with TraceFileReader(capture_path) as reader:
                    builder.add_events(reader.read_events())

                timeline = builder.build()
                results = []

                # Find VariableSnapshot events.  The trace format is data-only, so
                # every captured value is already JSON data or a repr record.
                for event in timeline:
                    if isinstance(event, VariableSnapshotEvent):
                        if line_number is not None and event.lineno != line_number:
                            continue

                        locals_dict = event.local_variables
                        if variable_name is not None:
                            if variable_name in locals_dict:
                                results.append({
                                    "timestamp_ns": event.timestamp_ns,
                                    "filename": event.filename,
                                    "lineno": event.lineno,
                                    "variable": variable_name,
                                    "value": locals_dict[variable_name]
                                })
                        else:
                            results.append({
                                "timestamp_ns": event.timestamp_ns,
                                "filename": event.filename,
                                "lineno": event.lineno,
                                "variables": locals_dict
                            })

                return [{"type": "text", "text": json.dumps({"results": results})}]
            elif name == "list_portals":
                registry = get_portal_registry()
                portals = registry.list_portals()
                return [{"type": "text", "text": str(portals)}]
            elif name == "activate_portal":
                portal_name = arguments.get("name")
                if not portal_name:
                    raise ValueError("Missing 'name' argument")
                expression = arguments.get("expression")
                if expression is not None:
                    # Reject an unsafe predicate at set-time so the caller gets
                    # a clear error rather than a silent fail-closed at the
                    # portal.  The portal also safe-evaluates as defense in
                    # depth.
                    validate_expression(expression=expression)
                once = arguments.get("once", False)
                capture_id = arguments.get("capture_id")
                session_id = arguments.get("session_id")

                # The capture id is an opaque name (never a path or URI) and a session
                # must be one created by this server; neither selects a destination by
                # itself.  The pod resolves the destination: the session's private
                # directory, or the operator-configured stream backend.
                if capture_id is not None:
                    capture_id = normalize_capture_id(capture_id=capture_id)
                if session_id is not None:
                    self._get_session_dir(session_id=session_id)

                registry = get_portal_registry()
                registry.activate_portal(
                    portal_name, expression=expression, once=once,
                    capture_id=capture_id, session_id=session_id,
                )
                capture_id = registry.get_portal_info(portal_name).get("capture_id")
                return [{"type": "text", "text": f"Activated portal: {portal_name} with capture_id: {capture_id}"}]
            elif name == "deactivate_portal":
                portal_name = arguments.get("name")
                if not portal_name:
                    raise ValueError("Missing 'name' argument")
                registry = get_portal_registry()
                registry.deactivate_portal(portal_name)
                return [{"type": "text", "text": f"Deactivated portal: {portal_name}"}]
            else:
                raise ValueError(f"Unknown tool: {name}")

        return

    def start_stdio(self) -> None:
        """
            Start the MCP server using standard I/O streams.
            This is a blocking call.
        """
        async def _run() -> None:
            async with mcp.server.stdio.stdio_server() as (read_stream, write_stream):
                await self._server.run(
                    read_stream,
                    write_stream,
                    self._server.create_initialization_options()
                )

        asyncio.run(_run())
        return

    def start_background_stdio(self) -> None:
        """
            Start the MCP server on a background thread using standard I/O streams.
        """
        self._start_background(self._run_server(), join_timeout=0.1, transport="stdio")
        return

    async def _run_server(self) -> None:
        """
            Internal coroutine to run the MCP stdio server.
        """
        import sys

        # Save standard streams to restore them later if needed
        original_stdout = sys.stdout
        original_stdin = sys.stdin

        # Provide dup file descriptors to avoid closing sys.stdin/stdout when TextIOWrapper is garbage collected
        import os
        from io import TextIOWrapper
        import anyio

        fd_in = os.dup(sys.stdin.fileno())
        fd_out = os.dup(sys.stdout.fileno())

        # The 'with' block closes the duplicated descriptors once the server has finished with them.
        with open(fd_in, 'rb', buffering=0) as raw_stdin, open(fd_out, 'wb', buffering=0) as raw_stdout:
            stdin_stream = anyio.wrap_file(TextIOWrapper(raw_stdin, encoding="utf-8"))
            stdout_stream = anyio.wrap_file(TextIOWrapper(raw_stdout, encoding="utf-8"))

            try:
                async with mcp.server.stdio.stdio_server(stdin_stream, stdout_stream) as (read_stream, write_stream):
                    # We would run this, but we need a way to stop it cleanly if requested
                    # Since stdio_server blocks and consumes stdin, it usually runs until EOF
                    await self._server.run(
                        read_stream,
                        write_stream,
                        self._server.create_initialization_options()
                    )
            finally:
                # Reassign original stdout/stdin, preventing it from remaining closed in the main thread
                sys.stdout = original_stdout
                sys.stdin = original_stdin

        return

    def start_background_tcp(self, host: str, port: int) -> None:
        """
            Start the MCP server on a background thread using a TCP socket.

            Every tool call must carry the server's auth token; a connection is closed
            on the first line that is not a valid JSON-RPC message.
        """
        self._start_background(
            self._run_tcp_server(host, port), join_timeout=MCP_STOP_JOIN_TIMEOUT, transport="TCP"
        )
        return

    async def _run_tcp_server(self, host: str, port: int) -> None:
        """
            Internal coroutine to run the MCP server over a TCP socket.
        """
        server = await asyncio.start_server(self._on_stream_client, host, port)
        await self._serve_until_cancelled(server)
        return

    def start_background_pipe(self, pipe_name: str) -> None:
        """
            Start the MCP server on a background thread using a named pipe / Unix domain socket.

            The socket file is made accessible to the owner only (mode 0600).  Every tool
            call must carry the server's auth token; a connection is closed on the first
            line that is not a valid JSON-RPC message.
        """
        self._start_background(
            self._run_pipe_server(pipe_name), join_timeout=MCP_STOP_JOIN_TIMEOUT, transport="Pipe"
        )
        return

    async def _run_pipe_server(self, pipe_name: str) -> None:
        """
            Internal coroutine to run the MCP server over a named pipe / Unix domain socket.
        """
        # Ensure the socket is removed if it already exists
        if os.path.exists(pipe_name):
            try:
                os.remove(pipe_name)
            except OSError:
                # Best-effort removal of a stale socket file; if it cannot be removed, the bind in
                # 'start_unix_server' below fails and reports the problem.
                pass

        if not hasattr(asyncio, "start_unix_server"):
            raise NotImplementedError("Named pipes / Unix domain sockets are not supported on this platform.")

        server = await asyncio.start_unix_server(self._on_stream_client, path=pipe_name)
        os.chmod(pipe_name, MCP_PIPE_SOCKET_MODE)
        await self._serve_until_cancelled(server)
        return

    def _start_background(self, coroutine, *, join_timeout: float, transport: str) -> None:
        """
            Run a server coroutine as a task on a new event loop in a background thread.

            :param coroutine: The coroutine that runs the server.
            :param join_timeout: Seconds :meth:`stop` waits for the thread.
            :param transport: The transport name used in log messages.
        """
        self._running = True
        self._stop_join_timeout = join_timeout
        loop = asyncio.new_event_loop()
        with self._lifecycle_lock:
            self._loop = loop
            self._serve_task = loop.create_task(coroutine)
        serve_task = self._serve_task

        def _target() -> None:
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(serve_task)
            except asyncio.CancelledError:
                # stop() cancelled the server task: this is the normal shutdown path.
                logger.debug("MCP Server %s transport stopped", transport)
            except Exception as e:
                logger.error("MCP Server %s error: %s", transport, e)
            finally:
                with self._lifecycle_lock:
                    self._loop = None
                    self._serve_task = None
                loop.close()

        self._thread = threading.Thread(target=_target, daemon=True)
        self._thread.start()
        return

    async def _serve_until_cancelled(self, server: asyncio.AbstractServer) -> None:
        """
            Serve connections until the serving task is cancelled, then close the
            listener and every open client connection.

            :param server: The started asyncio server.
        """
        try:
            async with server:
                await server.serve_forever()
        finally:
            client_tasks = list(self._client_tasks)
            for client_task in client_tasks:
                client_task.cancel()
            if client_tasks:
                await asyncio.gather(*client_tasks, return_exceptions=True)
        return

    async def _on_stream_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """
            Track a tcp/pipe client connection while it is served.
        """
        client_task = asyncio.current_task()
        self._client_tasks.add(client_task)
        try:
            await self._handle_stream_client(reader, writer)
        finally:
            self._client_tasks.discard(client_task)
        return

    async def _handle_stream_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """
            Run one MCP session over a newline-delimited JSON-RPC stream (tcp or pipe).

            The connection is closed on the first line that is not a valid JSON-RPC
            message, so a request of another protocol (for example an HTTP request
            sent by a web page) cannot smuggle MCP messages in its body.
        """
        import anyio
        from mcp.shared.message import SessionMessage

        producer_read, consumer_read = anyio.create_memory_object_stream(100)
        producer_write, consumer_write = anyio.create_memory_object_stream(100)

        async def _read_from_socket():
            try:
                while True:
                    line = await reader.readline()
                    if not line:
                        break
                    try:
                        msg = json.loads(line.decode('utf-8'))
                        parsed_msg = types.JSONRPCMessage.model_validate(msg)
                    except ValueError:
                        # Covers undecodable bytes, invalid JSON and pydantic's ValidationError
                        # (a ValueError subclass) for JSON that is not a JSON-RPC message.
                        logger.warning("MCP client sent a line that is not a JSON-RPC message; closing the connection")
                        break
                    await producer_read.send(
                        SessionMessage(message=parsed_msg, metadata=None)
                    )
            except anyio.ClosedResourceError:
                # The session closed its receive stream because the MCP session ended; there is
                # nothing more to forward, so reading from the socket simply stops.
                pass
            finally:
                producer_read.close()

        async def _write_to_socket():
            try:
                async with consumer_write:
                    async for msg in consumer_write:
                        # msg is a SessionMessage, we want to write msg.message
                        msg_inner = getattr(msg, "message", msg)
                        if hasattr(msg_inner, "model_dump"):
                            data = msg_inner.model_dump(by_alias=True, exclude_none=True)
                            writer.write((json.dumps(data) + "\n").encode('utf-8'))
                        else:
                            writer.write((json.dumps(msg_inner) + "\n").encode('utf-8'))
                        await writer.drain()
            finally:
                writer.close()

        read_task = asyncio.create_task(_read_from_socket())
        write_task = asyncio.create_task(_write_to_socket())

        try:
            await self._server.run(
                consumer_read,
                producer_write,
                self._server.create_initialization_options()
            )
        except Exception as e:
            logger.error("Error in MCP stream client: %s", e)
        finally:
            read_task.cancel()
            write_task.cancel()
            writer.close()
        return

    def stop(self) -> None:
        """
            Stop the background MCP server if running.

            For the tcp and pipe transports the listener and every open connection are
            closed before this returns.  The stdio transport stops when its blocking
            read of standard input returns.  The session clean-up thread is stopped.
        """
        self._running = False
        self._stop_event.set()

        with self._lifecycle_lock:
            loop = self._loop
            serve_task = self._serve_task
            if loop is not None and serve_task is not None and not loop.is_closed():
                loop.call_soon_threadsafe(serve_task.cancel)

        if self._thread is not None:
            self._thread.join(timeout=self._stop_join_timeout)
            self._thread = None
        return
