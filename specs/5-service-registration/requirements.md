# F5.3 — Service Registration: Requirements

## Overview
Provide the ability for the application's remote control server to register with an external debugging
service on startup and unregister on shutdown, enabling centralized discovery and management.

## User Stories

### US-1: Service Discovery
As an operations engineer, I want running applications to register themselves with a central debugging
service so that I can discover all running instances from a single dashboard.

### US-2: Clean Lifecycle
As a developer, I want the application to unregister from the debugging service on shutdown so that
stale entries are removed.

## Requirements (EARS Notation)

### REQ-5.3.1
The system shall provide a `ServiceRegistration` class that registers the application with an external
debugging service via an HTTP POST request.

### REQ-5.3.2
WHEN registering, THE application SHALL send: instance identifier, remote control host/port, and an
instance-specific credential for callbacks.

### REQ-5.3.3
WHEN registering, THE application SHALL authenticate with the debugging service using a provided
registration credential.

### REQ-5.3.4
WHEN the application shuts down, THE `ServiceRegistration` SHALL send an unregister
request to the debugging service.

### REQ-5.3.5
IF the registration request fails, THE system SHALL log the error and continue without
crashing the application.

### REQ-5.3.6
The registration SHALL use only Python standard library modules (`urllib.request`, `json`).

### REQ-5.3.7 Register request (server spec S1.1, MYT-653, MYT-518)
Registration SHALL be `POST <service_url>/api/v1/processes/register` with `Content-Type: application/json`
and this JSON body:
- `credential_token` (string): the service credential;
- `host` (string): `socket.gethostname()`;
- `pid` (integer): `os.getpid()`;
- `application_name` (string): the configured name, or the base name of `sys.argv[0]`, or `"python"`;
- `pod_version` (string): the installed `codecraftai-timetravel-pod` version, or `"0.0.0+unknown"`;
- `remote_control_address` (string): `"<remote_host>:<remote_port>"` of the remote control server;
- `instance_credential` (string): the remote credential (F5.2 REQ-5.2.7).
No `Authorization` header is sent. A 2xx reply (the server answers `201`) SHALL carry a JSON object with a
string `process_id`; the pod keeps it as `ServiceRegistration.process_id`. A reply without `process_id`
counts as a failed registration.

### REQ-5.3.8 Unregister request (server spec S1.2)
Unregistration SHALL be `POST <service_url>/api/v1/processes/unregister` with body
`{"process_id": "<process_id>", "credential_token": "<service credential>"}`, sent only after a successful
registration. `stop()` unregisters.

### REQ-5.3.9 Startup wiring
WHEN `service_url` is configured, `configure_timetravel` SHALL require `service_credential` and
`remote_enabled` (else `ConfigurationError`), start the remote control server, register, and on success
set the process-wide stream identity (`token` = service credential, `process_id` = the returned id, F2.2)
and start the heartbeat (F5.4) with that `process_id`. A failed registration is logged; the application
continues without a stream identity and without a heartbeat.

## Acceptance Criteria

- AC-1: A registration request is sent to the service URL with the correct payload.
- AC-2: An unregistration request is sent on shutdown.
- AC-3: Registration failure is logged but does not raise an exception.
- AC-4: The register body has exactly the S1.1 fields and the returned `process_id` is kept.
- AC-5: The unregister body is `{"process_id", "credential_token"}`.
