# F2.3 — Unix Socket Stream Backend: Tasks

## Implementation Tasks

- [x] 1. Create the module `source/packages/ccai/timetravel/pod/backends/unixbackend.py`
- [x] 2. Implement `UnixStreamBackend.__init__` with socket path and retry settings
- [x] 3. Implement `_connect()`, `_reconnect()`, `write()`, `close()`

## Testing Tasks

- [x] 4. Create test file `source/tests/ccai/timetravel/pod/backends/test_unixbackend.py`
- [x] 5. Test: successful connection and write to a local Unix socket server
- [x] 6. Test: reconnection is attempted on connection loss
- [x] 7. Test: after max retries, data is dropped without exception
- [x] 8. Test: `close()` cleans up the socket
- [x] 9. Test: connection to non-existent socket path raises `ConnectionError` or `OSError`

## Wire Contract Tasks (decisions D18/D28, MYT-133, MYT-137 pod side)

- [x] H1. Move connection/reconnect logic into `SocketStreamBackend` (`socketbackend.py`)
- [x] H2. Add `handshake.py`: `StreamIdentity`, `set/clear/get_stream_identity`, `build_handshake_line`, `perform_handshake`, `StreamHandshakeError`
- [x] H3. Add keyword-only `identity=` and `capture_id=` to the constructor; perform the handshake on every (re)connection
- [x] H4. Treat a missing socket after a failed reconnect as a failed send (MYT-133)
- [x] H5. Test (`backends/test_handshake.py`): handshake line sent before data, error reply raises, registry passes identity and capture id
- [x] H6. Test: `write()` after a failed reconnect does not raise (MYT-133)
