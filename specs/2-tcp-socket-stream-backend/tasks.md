# F2.2 — TCP Socket Stream Backend: Tasks

## Implementation Tasks

- [x] 1. Create the module `source/packages/ccai/timetravel/pod/backends/tcpbackend.py`
- [x] 2. Implement `TcpStreamBackend.__init__` with host, port, timeout, retry settings
- [x] 3. Implement `_connect()` for initial socket connection
- [x] 4. Implement `_reconnect()` with exponential backoff
- [x] 5. Implement `write()` with reconnection on failure
- [x] 6. Implement `close()` with socket cleanup

## Testing Tasks

- [x] 7. Create test file `source/tests/ccai/timetravel/pod/backends/test_tcpbackend.py`
- [x] 8. Test: successful connection and write to a local TCP server
- [x] 9. Test: reconnection is attempted on connection loss
- [x] 10. Test: after max retries, data is dropped without exception
- [x] 11. Test: `close()` cleans up the socket
- [x] 12. Test: connection timeout is respected

## Wire Contract Tasks (decisions D18/D28, MYT-133, MYT-137 pod side)

- [x] H1. Move connection/reconnect logic into `SocketStreamBackend` (`socketbackend.py`)
- [x] H2. Add `handshake.py`: `StreamIdentity`, `set/clear/get_stream_identity`, `build_handshake_line`, `perform_handshake`, `StreamHandshakeError`
- [x] H3. Add keyword-only `identity=` and `capture_id=` to the constructor; perform the handshake on every (re)connection
- [x] H4. Treat a missing socket after a failed reconnect as a failed send (MYT-133)
- [x] H5. Test (`backends/test_handshake.py`): handshake line sent before data, error reply raises, registry passes identity and capture id
- [x] H6. Test: `write()` after a failed reconnect does not raise (MYT-133)
