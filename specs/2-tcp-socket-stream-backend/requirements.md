# F2.2 — TCP Socket Stream Backend: Requirements

## Overview
Provide a stream backend that sends serialized trace data to a remote TCP endpoint, handling connection
lifecycle, reconnection on failure, and back-pressure.

## User Stories

### US-1: Remote Trace Collection
As a developer, I want to stream trace data to a remote collector over TCP so that traces can be
aggregated and analyzed centrally.

### US-2: Resilient Streaming
As a developer, I want the TCP backend to handle transient network failures gracefully so that
brief connectivity issues do not crash the traced application.

## Requirements (EARS Notation)

### REQ-2.2.1
The system shall provide a `TcpStreamBackend` class that connects to a configurable host and port
and implements `write(data: bytes)` and `close()`.

### REQ-2.2.2
IF the connection is lost during a write, THEN THE `TcpStreamBackend` SHALL attempt to reconnect
up to a configurable number of retries with exponential backoff.

### REQ-2.2.3
IF all reconnection attempts fail, THEN THE `TcpStreamBackend` SHALL log the failure and silently
drop the data rather than crashing the application.

### REQ-2.2.4
WHEN `close()` is called, THE `TcpStreamBackend` SHALL flush pending data and close the socket.

### REQ-2.2.5
The `TcpStreamBackend` shall support a configurable connection timeout.

### REQ-2.2.6 Stream handshake (wire contract with the time travel server, decisions D18/D28)
WHEN the backend is created with a stream identity (`identity=StreamIdentity(token=..., process_id=...)`,
or, for backends created from a URI, the process-wide identity set by `set_stream_identity` after a
successful registration), THEN on every (re)connection, before any trace data, THE backend SHALL send
exactly one line: a UTF-8 JSON object followed by `"\n"` with exactly these members:
- `token` (string): the service credential (the registration `credential_token`);
- `process_id` (string): the `process_id` the server returned at registration (S1.1);
- `session_id` (string or `null`): the capture id of the portal pass (the opaque `capture_id`, F3.3),
  or `null` when the portal has none.

### REQ-2.2.7
After sending the handshake line THE backend SHALL read the server's reply: one line, a UTF-8 JSON object
followed by `"\n"`, of at most 4096 bytes. `{"status": "ok"}` accepts the stream; any other reply
(`{"status": "error", "message": "<reason>"}`, a non-JSON line, an oversize reply or a closed connection)
SHALL fail the connection with `StreamHandshakeError` (a `ConnectionError`). The connect timeout bounds the
wait for the reply. The server closes the connection after an error reply.

### REQ-2.2.8
After an `ok` reply the connection SHALL carry only F1.3 event records from the pod to the server. There
SHALL be no control frames in either direction; the pod ends the stream by closing the connection.

### REQ-2.2.9
WHEN no stream identity is set, THE backend SHALL send no handshake (plain F1.3 stream to a collector that
is not a time travel server).

### REQ-2.2.10
IF a reconnection attempt fails (including a rejected handshake), THEN the backend has no socket; a later
`write()` SHALL try to reconnect again and drop the data if that fails, and SHALL NOT raise (MYT-133).

## Acceptance Criteria

- AC-1: Connecting to a listening TCP server and writing data succeeds.
- AC-2: Reconnection is attempted on connection loss.
- AC-3: After max retries, data is dropped without raising an exception.
- AC-4: `close()` closes the socket cleanly.
- AC-H1: With an identity, the first line received by the server is
  `{"token": ..., "process_id": ..., "session_id": ...}` and only trace data follows an `ok` reply.
- AC-H2: An error reply raises `StreamHandshakeError` carrying the server's message.
- AC-H3: `write()` after a failed reconnect drops the data without raising.
