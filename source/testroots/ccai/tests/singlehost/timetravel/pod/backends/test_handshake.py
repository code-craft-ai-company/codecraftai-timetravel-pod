"""
    Tests for the stream handshake of the socket stream backends (pod spec F2.2,
    MYT-137 pod side).

    The collector is a 127.0.0.1 listener thread.
"""

import json
import socket
import threading

from ccai.timetravel.pod.backends.handshake import StreamHandshakeError
from ccai.timetravel.pod.backends.handshake import StreamIdentity
from ccai.timetravel.pod.backends.handshake import clear_stream_identity
from ccai.timetravel.pod.backends.handshake import set_stream_identity
from ccai.timetravel.pod.backends.registry import create_default_registry
from ccai.timetravel.pod.backends.tcpbackend import TcpStreamBackend


class HandshakeCollector:
    """
        A one-connection collector that reads the handshake line, answers with
        the configured reply line and then collects the stream.
    """

    def __init__(self, reply: dict) -> None:
        self._reply = reply
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(1)
        self.port = self._listener.getsockname()[1]
        self.handshake = None
        self.stream = bytearray()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        return

    def _serve(self) -> None:
        conn, _ = self._listener.accept()
        try:
            conn.settimeout(5.0)
            data = b""
            while b"\n" not in data:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                data += chunk
            line, rest = data.split(b"\n", 1)
            self.handshake = json.loads(line.decode("utf-8"))
            conn.sendall(json.dumps(self._reply).encode("utf-8") + b"\n")
            self.stream.extend(rest)
            while True:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                self.stream.extend(chunk)
        finally:
            conn.close()
        return

    def stop(self) -> None:
        self._thread.join(timeout=5.0)
        self._listener.close()
        return


def test_handshake_line_is_sent_before_trace_data() -> None:
    """
        Verify the pod sends {"token", "process_id", "session_id"} as one JSON
        line, waits for {"status": "ok"} and then sends only trace data.
    """
    collector = HandshakeCollector({"status": "ok"})
    try:
        backend = TcpStreamBackend(
            "127.0.0.1", collector.port,
            identity=StreamIdentity(token="svc-token", process_id="proc-1"),
            capture_id="session-9",
        )
        backend.write(b"trace-bytes")
        backend.close()
    finally:
        collector.stop()

    assert collector.handshake == {"token": "svc-token", "process_id": "proc-1", "session_id": "session-9"}
    assert bytes(collector.stream) == b"trace-bytes"

    return


def test_rejected_handshake_raises() -> None:
    """
        Verify an error reply makes the connection fail with StreamHandshakeError.
    """
    collector = HandshakeCollector({"status": "error", "message": "invalid credential"})
    raised = None
    try:
        try:
            TcpStreamBackend(
                "127.0.0.1", collector.port,
                identity=StreamIdentity(token="bad", process_id="proc-1"),
            )
        except StreamHandshakeError as xcpt:
            raised = xcpt
    finally:
        collector.stop()

    assert raised is not None
    assert "invalid credential" in str(raised)
    assert collector.handshake["session_id"] is None

    return


def test_registry_uses_stream_identity_and_capture_id() -> None:
    """
        Verify backends created from a tcp:// URI use the process-wide stream
        identity and send the capture id as the handshake session_id.
    """
    collector = HandshakeCollector({"status": "ok"})
    set_stream_identity(token="svc-token", process_id="proc-2")
    try:
        backend = create_default_registry().create_backend(
            "tcp://127.0.0.1:{}".format(collector.port), capture_id="cap-3"
        )
        backend.write(b"x")
        backend.close()
    finally:
        clear_stream_identity()
        collector.stop()

    assert collector.handshake == {"token": "svc-token", "process_id": "proc-2", "session_id": "cap-3"}
    assert bytes(collector.stream) == b"x"

    return
