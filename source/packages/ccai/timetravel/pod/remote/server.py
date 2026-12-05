"""
    Provides the remote control TCP server for portal management.

    This module contains the :class:`RemoteControlServer` which runs as a
    background daemon thread, accepts JSON-lines over TCP, and dispatches
    commands to manage portals and configuration at runtime.
"""

import json
import socket
import logging
import threading

from typing import Optional

from ccai.timetravel.pod.capturesessions import InvalidCaptureIdError
from ccai.timetravel.pod.gateway import get_active_gateway
from ccai.timetravel.pod.portalregistry import get_portal_registry
from ccai.timetravel.pod.remote.auth import verify_credential
from ccai.timetravel.pod.safeexpression import UnsafeExpressionError
from ccai.timetravel.pod.safeexpression import validate_expression
from ccai.timetravel.pod.traceconfiguration import TraceConfiguration


logger = logging.getLogger(__name__)

# A client must send its request line within this many seconds.
CLIENT_TIMEOUT = 5.0

# The longest request line accepted, in bytes (including the newline).
MAX_REQUEST_SIZE = 64 * 1024

# The TraceConfiguration fields that update_configuration accepts.
CONFIGURATION_FIELDS = ("trace_calls", "trace_lines", "trace_variables", "record_inner_portals")


class RemoteControlServer:
    """
        Background TCP server for remote portal management.

        Protocol: JSON-lines over TCP. Each message is a single JSON object
        terminated by a newline character. One request-response per connection.
        Each connection is served on its own short-lived thread, must deliver its
        request line within ``CLIENT_TIMEOUT`` seconds and may not exceed
        ``MAX_REQUEST_SIZE`` bytes.
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 9876,
                 credential: Optional[str] = None) -> None:
        """
            Create a RemoteControlServer.

            :param host: The host to bind to.
            :param port: The port to bind to.
            :param credential: Optional credential for authentication.
        """
        self._host = host
        self._port = port
        self._credential = credential
        self._server_socket: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        return

    @property
    def host(self) -> str:
        """
            The host the server is bound to.
        """
        rtnval = self._host
        return rtnval

    @property
    def port(self) -> int:
        """
            The port the server is bound to.
        """
        rtnval = self._port
        return rtnval

    def start(self) -> None:
        """
            Start the server in a background daemon thread.
        """
        self._server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server_socket.bind((self._host, self._port))
        self._server_socket.listen(5)
        self._server_socket.settimeout(1.0)
        self._running = True

        self._thread = threading.Thread(target=self._serve_loop, daemon=True)
        self._thread.start()
        return

    def stop(self) -> None:
        """
            Stop the server and wait for the background thread to exit.
        """
        self._running = False
        if self._server_socket is not None:
            self._server_socket.close()
            self._server_socket = None
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        return

    def _serve_loop(self) -> None:
        """
            Accept loop that runs on the background thread.
        """
        while self._running:
            try:
                client_socket, addr = self._server_socket.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            client_thread = threading.Thread(
                target=self._handle_client, args=(client_socket,), daemon=True
            )
            client_thread.start()
        return

    def _handle_client(self, client_socket: socket.socket) -> None:
        """
            Handle a single client connection (one request-response).

            :param client_socket: The client socket.
        """
        try:
            client_socket.settimeout(CLIENT_TIMEOUT)
            data = b""
            while b"\n" not in data:
                if len(data) >= MAX_REQUEST_SIZE:
                    logger.error(
                        "Remote control request exceeds %d bytes, closing the connection",
                        MAX_REQUEST_SIZE
                    )
                    return
                chunk = client_socket.recv(4096)
                if not chunk:
                    return
                data += chunk

            line = data.split(b"\n", 1)[0]
            request = json.loads(line.decode("utf-8"))
            response = self._dispatch(request)
            response_bytes = json.dumps(response).encode("utf-8") + b"\n"
            client_socket.sendall(response_bytes)
        except Exception as exc:
            logger.error("Error handling remote control request: %s", exc)
        finally:
            client_socket.close()
        return

    def _dispatch(self, request: dict) -> dict:
        """
            Route a command to the appropriate handler.

            :param request: The parsed JSON request dictionary.

            :returns: A response dictionary.
        """
        # Authentication check
        token = request.get("token")
        if not verify_credential(token, self._credential):
            rtnval = {"status": "error", "message": "Authentication failed"}
            return rtnval

        command = request.get("command", "")
        params = request.get("params", {})

        handler = _COMMAND_HANDLERS.get(command)
        if handler is None:
            rtnval = {
                "status": "error",
                "message": f"Unknown command: {command}",
            }
            return rtnval

        rtnval = handler(self, params)
        return rtnval


def _handle_list_portals(server, params: dict) -> dict:
    """
        Handle the list_portals command.

        :param server: The RemoteControlServer instance.
        :param params: The command parameters.

        :returns: A response dict with portal data.
    """
    registry = get_portal_registry()
    rtnval = {"status": "ok", "data": {"portals": registry.list_portals()}}
    return rtnval


def _handle_activate_portal(server, params: dict) -> dict:
    """
        Handle the activate_portal command.

        :param server: The RemoteControlServer instance.
        :param params: The command parameters.

        :returns: A response dict.
    """
    name = params.get("name")
    if name is None:
        rtnval = {"status": "error", "message": "Missing 'name' parameter"}
        return rtnval
    expression = params.get("expression")
    once = params.get("once", False)
    capture_id = params.get("capture_id")

    if expression is not None:
        # Reject an unsafe predicate at set-time so the caller gets a clear error; the
        # portal also validates when it evaluates the predicate.
        try:
            validate_expression(expression=expression)
        except UnsafeExpressionError as xcpt:
            rtnval = {"status": "error", "message": str(xcpt)}
            return rtnval

    registry = get_portal_registry()
    try:
        registry.activate_portal(name, expression=expression, once=once, capture_id=capture_id)
    except InvalidCaptureIdError as xcpt:
        rtnval = {"status": "error", "message": str(xcpt)}
        return rtnval

    rtnval = {"status": "ok", "data": {"activated": name}}
    return rtnval


def _handle_deactivate_portal(server, params: dict) -> dict:
    """
        Handle the deactivate_portal command.

        :param server: The RemoteControlServer instance.
        :param params: The command parameters.

        :returns: A response dict.
    """
    name = params.get("name")
    if name is None:
        rtnval = {"status": "error", "message": "Missing 'name' parameter"}
        return rtnval
    registry = get_portal_registry()
    registry.deactivate_portal(name)
    rtnval = {"status": "ok", "data": {"deactivated": name}}
    return rtnval


def _handle_get_configuration(server, params: dict) -> dict:
    """
        Handle the get_configuration command.

        :param server: The RemoteControlServer instance.
        :param params: The command parameters (none are used).

        :returns: A response dict with the active gateway's trace configuration.
    """
    gateway = get_active_gateway()
    if gateway is None:
        rtnval = {"status": "error", "message": "No active gateway"}
        return rtnval

    rtnval = {"status": "ok", "data": {"configuration": gateway.configuration.as_dict()}}
    return rtnval


def _handle_update_configuration(server, params: dict) -> dict:
    """
        Handle the update_configuration command.

        The parameters are any subset of the TraceConfiguration fields
        (``trace_calls``, ``trace_lines``, ``trace_variables``,
        ``record_inner_portals``), each a boolean.  A new TraceConfiguration is
        created from the current one with those fields replaced and becomes the
        active gateway's configuration.

        :param server: The RemoteControlServer instance.
        :param params: The fields to change.

        :returns: A response dict with the new trace configuration.
    """
    gateway = get_active_gateway()
    if gateway is None:
        rtnval = {"status": "error", "message": "No active gateway"}
        return rtnval

    if not isinstance(params, dict):
        rtnval = {"status": "error", "message": "'params' must be an object"}
        return rtnval

    unknown_fields = sorted(key for key in params if key not in CONFIGURATION_FIELDS)
    if unknown_fields:
        rtnval = {
            "status": "error",
            "message": "Unknown configuration field(s): {}".format(", ".join(unknown_fields)),
        }
        return rtnval

    non_boolean_fields = sorted(key for key, value in params.items() if not isinstance(value, bool))
    if non_boolean_fields:
        rtnval = {
            "status": "error",
            "message": "Configuration field(s) must be booleans: {}".format(", ".join(non_boolean_fields)),
        }
        return rtnval

    updated = gateway.configuration.as_dict()
    updated.update(params)
    configuration = TraceConfiguration.from_dict(updated)
    gateway.update_configuration(configuration)

    rtnval = {"status": "ok", "data": {"configuration": configuration.as_dict()}}
    return rtnval


_COMMAND_HANDLERS = {
    "list_portals": _handle_list_portals,
    "activate_portal": _handle_activate_portal,
    "deactivate_portal": _handle_deactivate_portal,
    "get_configuration": _handle_get_configuration,
    "update_configuration": _handle_update_configuration,
}
