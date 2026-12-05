# F5.3 — Service Registration: Tasks

## Implementation Tasks

- [x] 1. Create the module `source/packages/ccai/timetravel/pod/remote/registration.py`
- [x] 2. Implement `ServiceRegistration.__init__` with service URL, credentials, remote info
- [x] 3. Implement `register()` — send JSON POST to `/register` endpoint
- [x] 4. Implement `unregister()` — send JSON POST to `/unregister` endpoint
- [x] 5. Implement `_send_request()` helper with `urllib.request`

## Testing Tasks

- [x] 6. Create test file `source/tests/ccai/timetravel/pod/remote/test_registration.py`
- [x] 7. Test: `register()` sends correct payload (using mock HTTP server)
- [x] 8. Test: `unregister()` sends correct payload
- [x] 9. Test: registration failure is caught and returns `False`
- [x] 10. Test: `unregister()` is a no-op if not registered
- [x] 11. Test: instance_id is a valid UUID string

## Wire Contract Tasks (server spec S1.1/S1.2, MYT-653, MYT-518)

- [x] S1. Send the S1.1 register body to `/api/v1/processes/register`; keep `process_id`
- [x] S2. Send the S1.2 unregister body to `/api/v1/processes/unregister`
- [x] S3. Wire registration, stream identity and heartbeat into `configure_timetravel`
- [x] S4. Test: payloads and paths (`remote/test_registration.py`); startup wiring against a 127.0.0.1 mock server (`test_configuration.py`)
