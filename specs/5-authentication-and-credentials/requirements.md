# F5.2 — Authentication and Credentials: Requirements

## Overview
Provide token-based authentication for the remote control server so that only authorized callers can
manage portals and trace configuration.

## User Stories

### US-1: Secure Remote Access
As an operations engineer, I want the remote control API to require authentication so that unauthorized
users cannot activate tracing on production applications.

## Requirements (EARS Notation)

### REQ-5.2.1
The remote control server SHALL accept a credential (string token) at construction time.

### REQ-5.2.2
WHEN a credential is configured, THE server SHALL reject any request that does not include a matching
`token` field in the JSON request body.

### REQ-5.2.3
WHEN no credential is configured, THE server SHALL accept all requests without authentication.

### REQ-5.2.4
The authentication mechanism SHALL use constant-time comparison to prevent timing attacks.

### REQ-5.2.5
Rejected requests SHALL receive a JSON error response with status `"error"` and message
`"Authentication failed"`.

### REQ-5.2.5 MCP server token (MYT-017, decision D28)
The MCP server SHALL always have an auth token: the configured `mcp_auth_token`, or, when none is configured,
one generated at start with `secrets.token_urlsafe(32)` and exposed as `McpServer.auth_token`. Every MCP tool
call on every transport (stdio, tcp, pipe) SHALL carry it as the `auth_token` argument (a required property
in every tool's `inputSchema`) and SHALL be refused with a tool error when it is missing or does not match
(constant-time comparison).

### REQ-5.2.6 MCP stream transports
On the tcp and pipe transports, a connection SHALL be closed at the first line that is not a valid JSON-RPC
message (for example an HTTP request line sent by a browser), without a reply. The pipe (Unix socket) SHALL be
created with mode 0600. The tcp transport SHALL refuse a non-loopback host unless explicitly allowed (F4.1).

### REQ-5.2.7 Registration credentials (F5.3)
WHEN `service_url` is configured, the remote control server SHALL use a remote credential: the configured
`remote_credential`, or one generated at start with `secrets.token_urlsafe(32)`. This credential is sent to
the time travel server as the registration `instance_credential`, and the server presents it as `token` when
it calls the remote control server.

## Acceptance Criteria

- AC-1: With a credential set, requests with the correct token succeed.
- AC-2: Requests with an incorrect token receive an authentication error.
- AC-3: With no credential set, all requests succeed regardless of token presence.
- AC-M1: An MCP tool call without `auth_token`, or with a wrong one, is refused on every transport.
- AC-M2: An HTTP POST sent to the MCP tcp transport gets no answer and runs no tool.
