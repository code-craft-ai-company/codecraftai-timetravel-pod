# F2.3 — Unix Socket Stream Backend: Requirements

## Overview
Provide a stream backend that sends serialized trace data over a Unix domain socket for low-latency,
same-host trace collection.

## User Stories

### US-1: Low-Latency Local Streaming
As a developer, I want to stream trace data to a local collector through a Unix domain socket so that
I get lower latency and avoid TCP overhead for same-host collection.

## Requirements (EARS Notation)

### REQ-2.3.1
The system shall provide a `UnixStreamBackend` class that connects to a Unix domain socket at a
configurable path and implements `write(data: bytes)` and `close()`.

### REQ-2.3.2
IF the connection is lost during a write, THEN THE `UnixStreamBackend` SHALL attempt to reconnect
up to a configurable number of retries with exponential backoff.

### REQ-2.3.3
IF all reconnection attempts fail, THEN THE `UnixStreamBackend` SHALL log the failure and silently
drop the data.

### REQ-2.3.4
WHEN `close()` is called, THE `UnixStreamBackend` SHALL close the socket.

### REQ-2.3.5
IF the socket path does not exist at connection time, THEN THE `UnixStreamBackend` SHALL raise
a `ConnectionError`.

### REQ-2.3.6 Stream handshake (wire contract with the time travel server, decisions D18/D28)
WHEN the backend is created with a stream identity (`identity=StreamIdentity(token=..., process_id=...)`,
or, for backends created from a URI, the process-wide identity set by `set_stream_identity` after a
successful registration), THEN on every (re)connection, before any trace data, THE backend SHALL send
exactly one line: a UTF-8 JSON object followed by `"\n"` with exactly these members:
- `token` (string): the service credential (the registration `credential_token`);
- `process_id` (string): the `process_id` the server returned at registration (S1.1);
- `session_id` (string or `null`): the capture id of the portal pass (the opaque `capture_id`, F3.3),
  or `null` when the portal has none.

### REQ-2.3.7
After sending the handshake line THE backend SHALL read the server's reply: one line, a UTF-8 JSON object
followed by `"\n"`, of at most 4096 bytes. `{"status": "ok"}` accepts the stream; any other reply
(`{"status": "error", "message": "<reason>"}`, a non-JSON line, an oversize reply or a closed connection)
SHALL fail the connection with `StreamHandshakeError` (a `ConnectionError`). The connect timeout bounds the
wait for the reply. The server closes the connection after an error reply.

### REQ-2.3.8
After an `ok` reply the connection SHALL carry only F1.3 event records from the pod to the server. There
SHALL be no control frames in either direction; the pod ends the stream by closing the connection.

### REQ-2.3.9
WHEN no stream identity is set, THE backend SHALL send no handshake (plain F1.3 stream to a collector that
is not a time travel server).

### REQ-2.3.10
IF a reconnection attempt fails (including a rejected handshake), THEN the backend has no socket; a later
`write()` SHALL try to reconnect again and drop the data if that fails, and SHALL NOT raise (MYT-133).

## Acceptance Criteria

- AC-1: Connecting to an existing Unix socket and writing data succeeds.
- AC-2: Reconnection is attempted on connection loss.
- AC-3: After max retries, data is dropped without exception.
- AC-4: `close()` closes the socket cleanly.
- AC-H1: With an identity, the first line received by the server is
  `{"token": ..., "process_id": ..., "session_id": ...}` and only trace data follows an `ok` reply.
- AC-H2: An error reply raises `StreamHandshakeError` carrying the server's message.
- AC-H3: `write()` after a failed reconnect drops the data without raising.
