# F4.1 — Startup Configuration: Tasks

## Implementation Tasks

- [x] 1. Create the module `source/packages/ccai/timetravel/pod/configuration.py`
- [x] 2. Implement `TimeTravelConfig` with all properties, `as_dict()`, and `from_dict()`
- [x] 3. Implement `configure_timetravel()` bootstrap function
- [x] 4. Export public symbols from the module

## Testing Tasks

- [x] 5. Create test file `source/tests/ccai/timetravel/pod/test_configuration.py`
- [x] 6. Test: `TimeTravelConfig` defaults are correct
- [x] 7. Test: `as_dict()` / `from_dict()` round-trip
- [x] 8. Test: `configure_timetravel` activates specified portals in the registry
- [x] 9. Test: `configure_timetravel` with no backend URI does not create a backend

## Configuration Tasks (MYT-518, MYT-519, MYT-653, MYT-017)

- [x] K1. Read the credential and service fields in `from_dict`
- [x] K2. Validate the backend URI instead of creating the backend
- [x] K3. Wire registration, stream identity and heartbeat; fail early on incomplete service settings
- [x] K4. Tests in `test_configuration.py` (mock service on 127.0.0.1)
