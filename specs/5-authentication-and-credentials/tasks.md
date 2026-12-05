# F5.2 — Authentication and Credentials: Tasks

## Implementation Tasks

- [x] 1. Create the module `source/packages/ccai/timetravel/pod/remote/auth.py`
- [x] 2. Implement `verify_credential()` with `hmac.compare_digest`
- [x] 3. Integrate `verify_credential` into `RemoteControlServer._dispatch`

## Testing Tasks

- [x] 4. Create test file `source/tests/ccai/timetravel/pod/remote/test_auth.py`
- [x] 5. Test: matching credential returns `True`
- [x] 6. Test: non-matching credential returns `False`
- [x] 7. Test: `None` expected credential allows all (returns `True`)
- [x] 8. Test: `None` provided credential with non-None expected returns `False`

## MCP and Registration Credential Tasks (MYT-017, MYT-653)

- [x] M1. Always hold an MCP token (configured or generated); require it on every tool call
- [x] M2. Close tcp/pipe connections at the first non-JSON-RPC line; pipe socket mode 0600
- [x] M3. Generate the remote credential when `service_url` is set without one
- [x] M4. Test: tool call without/with wrong token refused; HTTP cross-protocol POST refused; authenticated tcp session works (`remote/test_mcpserver_security.py`)
