# F2.1 — File Stream Backend: Tasks

## Implementation Tasks

- [x] 1. Create the `source/packages/ccai/timetravel/pod/backends/` package with `__init__.py`
- [x] 2. Create the module `source/packages/ccai/timetravel/pod/backends/filebackend.py`
- [x] 3. Implement `FileStreamBackend.__init__` with path, append, max_file_size, and parent directory creation
- [x] 4. Implement `write()` with byte counting and rotation trigger
- [x] 5. Implement `_rotate()` for size-based file rotation
- [x] 6. Implement `close()` with flush and file handle cleanup
- [x] 7. Export public symbols from the backends package

## Testing Tasks

- [x] 8. Create test file `source/tests/ccai/timetravel/pod/backends/test_filebackend.py`
- [x] 9. Test: writing data creates a file at the specified path
- [x] 10. Test: data written can be read back from the file
- [x] 11. Test: with rotation enabled, exceeding max size creates rotated file
- [x] 12. Test: rotation naming follows `{base}.{index}` pattern
- [x] 13. Test: parent directories are created if they don't exist
- [x] 14. Test: `close()` makes the file handle unavailable
- [x] 15. Test: append mode appends to existing file

## Hardening Tasks (MYT-252, MYT-134, MYT-016)

- [x] F1. Create trace files with mode 0600 through `os.open`
- [x] F2. Flush to the OS on every `write()`
- [x] F3. Resolve a capture id to `<capture_id>.bin` next to the configured file (registry factory)
- [x] F4. Test: session capture files are created 0600 (POSIX; `remote/test_mcpserver_security.py`)
- [x] F5. Test: a capture id resolves next to the configured file (`test_portal_recording.py`)
