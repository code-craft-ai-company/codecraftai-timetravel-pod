# F5.1 — Remote Control Server: Requirements

## Overview
Provide an optional lightweight TCP server running in a background thread that exposes a JSON-lines
API for listing, activating, and deactivating portals, and querying/updating trace configuration at runtime.

## User Stories

### US-1: Dynamic Portal Control
As an operations engineer, I want to connect to a running application and activate or deactivate portals
without restarting it.

### US-2: Inspect Active State
As a developer, I want to query the current portal activation state and trace configuration of a running
application from an external tool.

## Requirements (EARS Notation)

### REQ-5.1.1
The system shall provide a `RemoteControlServer` class that runs a TCP server in a daemon background thread.

### REQ-5.1.2
The server SHALL accept JSON-lines messages (one JSON object per line) and respond with JSON-lines replies.

### REQ-5.1.3
The server SHALL support the following commands:
- `list_portals` — returns all portals and their activation state
- `activate_portal` — activates a portal by name
- `deactivate_portal` — deactivates a portal by name
- `get_configuration` — returns the current `TraceConfiguration` as a dict
- `update_configuration` — creates a new `TraceConfiguration` from provided fields

### REQ-5.1.4
The server SHALL bind to a configurable host and port.

### REQ-5.1.5
The server SHALL support a `stop()` method that shuts down the server and its background thread cleanly.

### REQ-5.1.6
The server SHALL use only Python standard library modules (`socket`, `json`, `threading`).

### REQ-5.1.7 Request limits (MYT-287)
The server SHALL handle each client connection on its own daemon thread, so a client that sends nothing does
not delay other clients. A client SHALL send its request line within 5 seconds (`CLIENT_TIMEOUT`), and a
request line SHALL be at most 64 KiB (`MAX_REQUEST_SIZE`, including the newline); otherwise the connection is
closed without a reply.

### REQ-5.1.8 `activate_portal` parameters (wire contract, decisions D18/D28)
`activate_portal` SHALL accept `params`:
- `name` (string, required);
- `expression` (string, optional): a predicate; it SHALL be validated (F4.2/F3.2 safe-expression rules) before
  the portal is activated, and an unsafe predicate SHALL be answered with
  `{"status": "error", "message": "<reason>"}` without activating the portal;
- `once` (boolean, optional, default `false`);
- `capture_id` (string, optional): an opaque id matching `^[A-Za-z0-9_-]{1,64}$` (a trailing `.bin` is
  removed). It is resolved only by the pod's configured backend (F2.4): the server's own stream receives it as
  the handshake `session_id` (F2.2). A capture id that is a path, a URI or otherwise does not match SHALL be
  answered with an error and the portal SHALL NOT be activated.
The reply is `{"status": "ok", "data": {"activated": "<name>"}}`.

### REQ-5.1.9 `get_configuration`
`get_configuration` (no params) SHALL reply
`{"status": "ok", "data": {"configuration": {"trace_calls": <bool>, "trace_lines": <bool>,
"trace_variables": <bool>, "record_inner_portals": <bool>}}}` with the active gateway's trace configuration,
or `{"status": "error", "message": "No active gateway"}` when no gateway is active.

### REQ-5.1.10 `update_configuration`
`update_configuration` SHALL accept `params` holding any subset of the four fields `trace_calls`,
`trace_lines`, `trace_variables`, `record_inner_portals`, each a JSON boolean. A new `TraceConfiguration`
made from the current one with those fields replaced SHALL become the active gateway's configuration
(`TimeTravelGateway.update_configuration`), and the reply SHALL be the same shape as `get_configuration`
holding the new configuration. Portal passes that start after the update use the new configuration; a pass
that is already tracing keeps the configuration it started with. The command SHALL reply with an error and
change nothing when no gateway is active, when `params` is not an object, when a field is unknown, or when a
value is not a boolean.

## Acceptance Criteria

- AC-1: A TCP client can connect, send a `list_portals` command, and receive a JSON response.
- AC-2: `activate_portal` and `deactivate_portal` commands change portal state.
- AC-3: The server runs in a background thread and does not block the main application.
- AC-4: `stop()` cleanly terminates the server.
- AC-5: An idle connected client does not stop a second client from being served.
- AC-6: An unsafe `expression` or a path/URI `capture_id` is refused with an error.
- AC-7: `get_configuration` and `update_configuration` read and change the active gateway's configuration.
