# F2.3 — Unix Socket Stream Backend: Design

## Technical Design

### Module Location
`source/packages/ccai/timetravel/pod/backends/unixbackend.py`

### Class Design

```python
import socket
import time
import logging

logger = logging.getLogger(__name__)

DEFAULT_CONNECT_TIMEOUT = 5.0
DEFAULT_MAX_RETRIES = 3
DEFAULT_RETRY_BACKOFF = 0.5


class UnixStreamBackend:
    """Stream backend that sends trace data over a Unix domain socket."""

    def __init__(self, socket_path: str,
                 connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
                 max_retries: int = DEFAULT_MAX_RETRIES,
                 retry_backoff: float = DEFAULT_RETRY_BACKOFF):
        self._socket_path = socket_path
        self._connect_timeout = connect_timeout
        self._max_retries = max_retries
        self._retry_backoff = retry_backoff
        self._socket: socket.socket | None = None
        self._connect()

    def _connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self._connect_timeout)
        sock.connect(self._socket_path)
        self._socket = sock

    def _reconnect(self) -> bool:
        backoff = self._retry_backoff
        for attempt in range(self._max_retries):
            try:
                self._close_socket()
                self._connect()
                return True
            except OSError:
                logger.warning("Unix socket reconnect attempt %d/%d failed",
                               attempt + 1, self._max_retries)
                time.sleep(backoff)
                backoff *= 2
        return False

    def write(self, data: bytes) -> None:
        try:
            self._socket.sendall(data)
        except OSError:
            if not self._reconnect():
                logger.error("Failed to reconnect to %s, dropping trace data",
                             self._socket_path)
                return
            try:
                self._socket.sendall(data)
            except OSError:
                logger.error("Write failed after reconnect, dropping trace data")

    def _close_socket(self) -> None:
        if self._socket is not None:
            try:
                self._socket.close()
            except OSError:
                pass
            self._socket = None

    def close(self) -> None:
        self._close_socket()
```

### Stream Handshake and Shared Socket Logic

The connection, handshake and reconnection logic is shared with the TCP backend through
`SocketStreamBackend` (`source/packages/ccai/timetravel/pod/backends/socketbackend.py`); the handshake is
in `source/packages/ccai/timetravel/pod/backends/handshake.py`.

```python
class UnixStreamBackend(SocketStreamBackend):
    def __init__(self, socket_path: str, connect_timeout=DEFAULT_CONNECT_TIMEOUT,
                 max_retries=DEFAULT_MAX_RETRIES, retry_backoff=DEFAULT_RETRY_BACKOFF,
                 *, identity: Optional[StreamIdentity] = None,
                 capture_id: Optional[str] = None) -> None: ...
```

Exchange on every (re)connection when `identity` is not None:

```
pod    -> server: {"token":"<service credential>","process_id":"<process id>","session_id":"<capture id>"|null}\n
server -> pod:    {"status":"ok"}\n                              (stream accepted)
             or:  {"status":"error","message":"<reason>"}\n     (then the server closes)
pod    -> server: F1.3 event records ... (no control frames; the pod closes to end the stream)
```

- `HANDSHAKE_MAX_REPLY_SIZE = 4096` bytes; anything else than `{"status": "ok"}` raises
  `StreamHandshakeError(ConnectionError)`, which the reconnect loop treats like any connection failure.
- The first connection is made in `__init__`; a failure there (including `StreamHandshakeError`) raises to
  the code that creates the backend (`TimeTravelPortal.__enter__`, F3.2), so a rejected credential is
  visible at once. Later failures go through the reconnect-or-drop path and never raise.
- `_connect()` closes the new socket if the handshake does not complete.
- `write()` treats `self._socket is None` (left by a failed reconnect) as a failed send: it reconnects or
  drops the data (MYT-133).
- The `session_id` is the portal's capture id: the server files the stream under that id (F3.3, F5.1
  `activate_portal`).

### Design Rationale

- The implementation mirrors `TcpStreamBackend` but uses `AF_UNIX` instead of `AF_INET`.
- Unix domain sockets bypass the network stack entirely, providing lower latency and higher
  throughput for same-host communication.
- The reconnection and error-handling patterns are identical to the TCP backend for consistency.
