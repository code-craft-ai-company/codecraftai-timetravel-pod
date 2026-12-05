# F5.1 — Remote Control Server: Tasks

## Implementation Tasks

- [x] 1. Create the `source/packages/ccai/timetravel/pod/remote/` package with `__init__.py`
- [x] 2. Create the module `source/packages/ccai/timetravel/pod/remote/server.py`
- [x] 3. Implement `RemoteControlServer.__init__` with host, port, credential
- [x] 4. Implement `start()` — socket setup, bind, listen, daemon thread creation
- [x] 5. Implement `stop()` — set running flag, close socket, join thread
- [x] 6. Implement `_serve_loop()` with accept, timeout, and shutdown checks
- [x] 7. Implement `_handle_client()` — receive, parse, dispatch, respond
- [x] 8. Implement `_dispatch()` with authentication check and command routing
- [x] 9. Implement command handlers: `list_portals`, `activate_portal`, `deactivate_portal`, `get_configuration`, `update_configuration`

## Testing Tasks

- [x] 10. Create test file `source/tests/ccai/timetravel/pod/remote/test_server.py`
- [x] 11. Test: server starts and accepts TCP connections
- [x] 12. Test: `list_portals` command returns portal data
- [x] 13. Test: `activate_portal` command activates a portal
- [x] 14. Test: `deactivate_portal` command deactivates a portal
- [x] 15. Test: authentication rejects requests with wrong token
- [x] 16. Test: unknown command returns error response
- [x] 17. Test: `stop()` cleanly shuts down the server

## Wire Contract Tasks (decisions D18/D28, MYT-136 pod side, MYT-287, MYT-253, MYT-016)

- [x] C1. Handle each client on its own thread with `CLIENT_TIMEOUT` and `MAX_REQUEST_SIZE`
- [x] C2. Validate `expression` and `capture_id` in `activate_portal` before activating
- [x] C3. Implement `get_configuration` and `update_configuration` against the active gateway
- [x] C4. Test: idle client does not block; oversize request is refused (`remote/test_server.py`)
- [x] C5. Test: unsafe expression and path capture id are refused; opaque capture id is stored
- [x] C6. Test: get/update configuration, including unknown-field and non-boolean errors
