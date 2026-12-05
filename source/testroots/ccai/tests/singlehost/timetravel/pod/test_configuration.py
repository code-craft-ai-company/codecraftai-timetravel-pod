"""
    Tests for the F4.1 Startup Configuration module.
"""

from ccai.timetravel.pod.configuration import TimeTravelConfig
from ccai.timetravel.pod.configuration import configure_timetravel
from ccai.timetravel.pod.traceconfiguration import TraceConfiguration
from ccai.timetravel.pod.traceconfiguration import DEFAULT_TRACE_CONFIGURATION
from ccai.timetravel.pod.portalregistry import PortalRegistry
from ccai.timetravel.pod.portalregistry import get_portal_registry


def _setup_configure_timetravel() -> PortalRegistry:
    """
        Replicates the TestConfigureTimetravel.setUp behaviour, acquiring the
        portal registry used by the configure_timetravel tests.

        :returns: The portal registry instance.
    """
    registry = get_portal_registry()
    return registry


def test_defaults_are_correct() -> None:
    """
        Verify TimeTravelConfig defaults are correct.
    """
    config = TimeTravelConfig()

    assert config.active_portals == []
    assert config.trace_configuration is DEFAULT_TRACE_CONFIGURATION
    assert config.backend_uri is None
    assert not config.remote_enabled
    assert config.remote_host == "127.0.0.1"
    assert config.remote_port == 9876
    assert config.remote_credential is None
    assert config.service_url is None
    assert config.service_credential is None
    assert not config.mcp_enabled
    assert config.mcp_transport == "stdio"
    # Loopback, NOT 0.0.0.0.  This is the MCP control server's BIND
    # address, and it was deliberately narrowed by the commit "Shut down
    # the timetravel-pod RCE surface".  Restoring 0.0.0.0 here would
    # re-expose that surface on every interface by default.
    assert config.mcp_host == "127.0.0.1"
    assert config.mcp_port == 9999
    assert config.mcp_pipe is None

    return


def test_as_dict_from_dict_round_trip() -> None:
    """
        Verify as_dict() / from_dict() round-trip.
    """
    trace_config = TraceConfiguration(
        trace_calls=True, trace_lines=True, trace_variables=True
    )
    original = TimeTravelConfig(
        active_portals=["portal_a", "portal_b"],
        trace_configuration=trace_config,
        backend_uri="file:///tmp/trace.bin",
        remote_enabled=True,
        remote_host="0.0.0.0",
        remote_port=8080,
        mcp_enabled=True,
        mcp_transport="pipe",
        mcp_host="10.0.0.1",
        mcp_port=10000,
        mcp_pipe="/tmp/test.sock"
    )

    data = original.as_dict()
    restored = TimeTravelConfig.from_dict(data)

    assert restored.active_portals == ["portal_a", "portal_b"]
    assert restored.backend_uri == "file:///tmp/trace.bin"
    assert restored.remote_enabled
    assert restored.remote_host == "0.0.0.0"
    assert restored.remote_port == 8080
    assert restored.trace_configuration.trace_calls
    assert restored.trace_configuration.trace_lines
    assert restored.trace_configuration.trace_variables
    assert restored.mcp_enabled
    assert restored.mcp_transport == "pipe"
    assert restored.mcp_host == "10.0.0.1"
    assert restored.mcp_port == 10000
    assert restored.mcp_pipe == "/tmp/test.sock"

    return


def test_as_dict_excludes_credentials() -> None:
    """
        Verify credentials are excluded from as_dict().
    """
    config = TimeTravelConfig(
        remote_credential="secret", service_credential="token"
    )

    data = config.as_dict()

    assert "remote_credential" not in data
    assert "service_credential" not in data

    return


def test_active_portals_returns_copy() -> None:
    """
        Verify active_portals returns a copy, not the internal list.
    """
    config = TimeTravelConfig(active_portals=["a", "b"])

    portals = config.active_portals
    portals.append("c")

    assert len(config.active_portals) == 2

    return


def test_activates_specified_portals() -> None:
    """
        Verify configure_timetravel activates specified portals in the registry.
    """
    registry = _setup_configure_timetravel()

    try:
        config = TimeTravelConfig(
            active_portals=["portal_x", "portal_y"]
        )

        configure_timetravel(config)

        assert registry.is_portal_active("portal_x")
        assert registry.is_portal_active("portal_y")
    finally:
        registry.deactivate_all()

    return


def test_no_backend_uri_does_not_create_backend() -> None:
    """
        Verify configure_timetravel with no backend URI does not create
        a backend (no error occurs).
    """
    registry = _setup_configure_timetravel()

    try:
        config = TimeTravelConfig()

        # This should not raise
        configure_timetravel(config)
    finally:
        registry.deactivate_all()

    return


def test_from_dict_with_empty_dict() -> None:
    """
        Verify from_dict with empty dict uses defaults.
    """
    registry = _setup_configure_timetravel()

    try:
        config = TimeTravelConfig.from_dict({})

        assert config.active_portals == []
        assert config.backend_uri is None
        assert not config.remote_enabled
        assert not config.mcp_enabled
        assert config.mcp_transport == "stdio"
    finally:
        registry.deactivate_all()

    return


def test_from_dict_keeps_credentials_and_service_settings() -> None:
    """
        MYT-518: from_dict must read remote_credential, service_url and
        service_credential.
    """
    config = TimeTravelConfig.from_dict({
        "remote_enabled": True,
        "remote_credential": "s3cret",
        "service_url": "http://127.0.0.1:1",
        "service_credential": "svc",
    })
    assert config.remote_credential == "s3cret"
    assert config.service_url == "http://127.0.0.1:1"
    assert config.service_credential == "svc"

    return


def test_configure_timetravel_does_not_truncate_backend_file() -> None:
    """
        MYT-519: configure_timetravel must not open-and-discard the configured
        file backend (which truncates an existing trace), and must still reject
        an unknown backend scheme.
    """
    import os
    import pathlib
    import shutil
    import tempfile

    workdir = tempfile.mkdtemp(prefix="myt519_")
    try:
        trace = os.path.join(workdir, "trace.bin")
        with open(trace, "wb") as f:
            f.write(b"yesterday's trace")
        servers = configure_timetravel(TimeTravelConfig(backend_uri=pathlib.Path(trace).as_uri()))
        for srv in servers.values():
            srv.stop()
        assert os.path.getsize(trace) == len(b"yesterday's trace"), (
            "configure_timetravel truncated the existing trace file"
        )

        raised = False
        try:
            configure_timetravel(TimeTravelConfig(backend_uri="bogus://nowhere"))
        except ValueError:
            raised = True
        assert raised
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    return


def test_service_url_requires_credential_and_remote_control() -> None:
    """
        MYT-653: registering with the server requires the service credential
        and the remote control server; a partial setup fails early.
    """
    from ccai.errors.exceptions import ConfigurationError

    for config in (
        TimeTravelConfig(service_url="http://127.0.0.1:1", remote_enabled=True),
        TimeTravelConfig(service_url="http://127.0.0.1:1", service_credential="svc"),
    ):
        raised = False
        try:
            configure_timetravel(config)
        except ConfigurationError:
            raised = True
        assert raised

    return


def test_configure_timetravel_registers_and_sets_stream_identity() -> None:
    """
        MYT-653 / MYT-518: with service settings, configure_timetravel registers
        per server spec S1.1 (sending a generated instance credential that the
        remote control server accepts), starts the heartbeat and sets the
        stream identity to the server-assigned process id.
    """
    import json
    import socket
    import threading

    from http.server import BaseHTTPRequestHandler
    from http.server import HTTPServer

    from ccai.timetravel.pod.backends.handshake import clear_stream_identity
    from ccai.timetravel.pod.backends.handshake import get_stream_identity

    received = []

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            received.append((self.path, json.loads(self.rfile.read(length).decode("utf-8"))))
            self.send_response(201 if self.path.endswith("/register") else 200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"process_id": "proc-123", "status": "registered"}')
            return

        def log_message(self, format, *args) -> None:
            return

    http_server = HTTPServer(("127.0.0.1", 0), _Handler)
    http_thread = threading.Thread(target=http_server.serve_forever, daemon=True)
    http_thread.start()

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.bind(("127.0.0.1", 0))
    remote_port = probe.getsockname()[1]
    probe.close()

    servers = {}
    try:
        servers = configure_timetravel(TimeTravelConfig(
            remote_enabled=True, remote_host="127.0.0.1", remote_port=remote_port,
            service_url="http://127.0.0.1:{}".format(http_server.server_address[1]),
            service_credential="svc-token",
        ))

        assert "heartbeat" in servers
        identity = get_stream_identity()
        assert identity is not None
        assert identity.process_id == "proc-123"
        assert identity.token == "svc-token"

        path, payload = received[0]
        assert path == "/api/v1/processes/register"
        assert payload["credential_token"] == "svc-token"
        assert payload["remote_control_address"] == "127.0.0.1:{}".format(remote_port)
        instance_credential = payload["instance_credential"]
        assert isinstance(instance_credential, str) and len(instance_credential) >= 32

        request = {"command": "list_portals", "token": instance_credential, "params": {}}
        with socket.create_connection(("127.0.0.1", remote_port), timeout=5) as client:
            client.sendall(json.dumps(request).encode("utf-8") + b"\n")
            reply = b""
            while b"\n" not in reply:
                chunk = client.recv(4096)
                if not chunk:
                    break
                reply += chunk
        assert json.loads(reply.split(b"\n", 1)[0].decode("utf-8"))["status"] == "ok"
    finally:
        for srv in servers.values():
            srv.stop()
        clear_stream_identity()
        http_server.shutdown()
        http_thread.join(timeout=2.0)

    paths = [path for path, _ in received]
    assert "/api/v1/processes/unregister" in paths

    return


def test_mcp_server_gets_a_generated_token() -> None:
    """
        MYT-017: an MCP server started without a configured token gets a
        generated one.
    """
    import socket

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.bind(("127.0.0.1", 0))
    mcp_port = probe.getsockname()[1]
    probe.close()

    servers = configure_timetravel(TimeTravelConfig(
        mcp_enabled=True, mcp_transport="tcp", mcp_host="127.0.0.1", mcp_port=mcp_port,
    ))
    try:
        token = servers["mcp"].auth_token
        assert isinstance(token, str) and len(token) >= 32
    finally:
        for srv in servers.values():
            srv.stop()

    return
