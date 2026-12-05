# F1.3 — Hybrid Serialization Format: Design

## Technical Design

### Module Location
`source/packages/ccai/timetravel/pod/traceserializer.py`

### Wire Format

Each serialized event consists of three contiguous sections:

```
┌──────────────────────────────────────┐
│  Struct Envelope (29 bytes fixed)    │
├──────────────────────────────────────┤
│  Filename (variable, UTF-8 bytes)    │
├──────────────────────────────────────┤
│  JSON Payload (variable, UTF-8)      │
└──────────────────────────────────────┘
```

### Struct Envelope Layout

```python
import struct

# Format: ! = network byte order (big-endian)
#   B  = event_type       (1 byte,  unsigned char)
#   Q  = timestamp_ns     (8 bytes, unsigned long long)
#   Q  = thread_id        (8 bytes, unsigned long long)
#   I  = filename_length  (4 bytes, unsigned int)
#   I  = lineno           (4 bytes, unsigned int)
#   I  = payload_length   (4 bytes, unsigned int)
ENVELOPE_FORMAT = "!BQQIII"
ENVELOPE_SIZE = struct.calcsize(ENVELOPE_FORMAT)  # 29 bytes
```

### Serializer

```python
import json

PAYLOAD_ENCODING = "utf-8"

class TraceSerializer:
    """Serializes TraceEvent objects into the hybrid struct+JSON binary format."""

    def __init__(self):
        self._pack = struct.Struct(ENVELOPE_FORMAT).pack

    def serialize(self, event: TraceEvent) -> bytes:
        """Serialize a single TraceEvent to bytes."""
        payload_data = self._extract_payload(event)
        if payload_data is not None:
            payload_text = json.dumps(
                payload_data, ensure_ascii=True, allow_nan=False, separators=(",", ":")
            )
            payload_bytes = payload_text.encode(PAYLOAD_ENCODING)
        else:
            payload_bytes = b""

        filename = self._extract_filename(event)
        filename_bytes = filename.encode("utf-8") if filename else b""
        lineno = self._extract_lineno(event)

        envelope = self._pack(
            event.event_type,
            event.timestamp_ns,
            event.thread_id,
            len(filename_bytes),
            lineno,
            len(payload_bytes),
        )

        rtnval = envelope + filename_bytes + payload_bytes
        return rtnval

    def _extract_filename(self, event: TraceEvent) -> str:
        """Extract filename from event, or empty string for events without one."""
        rtnval = getattr(event, "filename", "")
        return rtnval

    def _extract_lineno(self, event: TraceEvent) -> int:
        """Extract line number from event, or 0 for events without one."""
        rtnval = getattr(event, "lineno", 0)
        return rtnval

    def _extract_payload(self, event: TraceEvent) -> dict | None:
        """Extract the payload as a JSON-compatible dict; captured values go through as_trace_value."""
        ...
        # Returns a dict specific to each event type, e.g.:
        # CallEvent -> {"function_name": ..., "args": [...], "kwargs": {...} or None}
        # ReturnEvent -> {"function_name": ..., "return_value": ...}
        # LineEvent -> None (no payload needed)
        # VariableSnapshotEvent -> {"local_variables": ...}
        # PortalEnterEvent -> {"portal_name": ...}
        # GatewayStartEvent -> {"wall_clock_time": ...}
        # etc.
```

### Deserializer

```python
class TraceDeserializer:
    """Deserializes the hybrid struct+JSON binary format back into TraceEvent objects."""

    def __init__(self):
        self._unpack = struct.Struct(ENVELOPE_FORMAT).unpack

    def deserialize(self, data: bytes, offset: int = 0) -> tuple[TraceEvent, int]:
        """Deserialize one event starting at offset. Returns (event, next_offset)."""
        header = self._unpack(data[offset:offset + ENVELOPE_SIZE])
        event_type, timestamp_ns, thread_id, filename_len, lineno, payload_len = header
        offset += ENVELOPE_SIZE

        filename = data[offset:offset + filename_len].decode("utf-8")
        offset += filename_len

        payload_data = None
        if payload_len > 0:
            # UnicodeDecodeError and json.JSONDecodeError are both ValueError.
            payload_text = data[offset:offset + payload_len].decode(PAYLOAD_ENCODING)
            payload_data = json.loads(payload_text)
        offset += payload_len

        event = self._reconstruct_event(
            event_type, timestamp_ns, thread_id, filename, lineno, payload_data
        )
        rtnval = (event, offset)
        return rtnval

    def read_header(self, data: bytes, offset: int = 0) -> tuple[tuple, int]:
        """Read only the envelope header, returning (header_tuple, offset_after_header)."""
        header = self._unpack(data[offset:offset + ENVELOPE_SIZE])
        rtnval = (header, offset + ENVELOPE_SIZE)
        return rtnval

    def skip_event(self, data: bytes, offset: int = 0) -> int:
        """Skip past one event, returning the offset of the next event."""
        header = self._unpack(data[offset:offset + ENVELOPE_SIZE])
        _, _, _, filename_len, _, payload_len = header
        rtnval = offset + ENVELOPE_SIZE + filename_len + payload_len
        return rtnval
```

### Payload Mapping by Event Type

The payload is one JSON object. "trace value" means the result of `as_trace_value` (below).

| Event Type (tag) | Payload JSON object members |
|---|---|
| `CALL` (1) | `function_name`: string; `args`: array of trace values; `kwargs`: object of trace values, or `null` |
| `RETURN` (2) | `function_name`: string; `return_value`: trace value |
| `LINE` (3) | *(no payload — length 0)* |
| `VARIABLE_SNAPSHOT` (4) | `local_variables`: object mapping variable name to trace value |
| `PORTAL_ENTER` (5) | `portal_name`: string |
| `PORTAL_EXIT` (6) | `portal_name`: string |
| `GATEWAY_START` (7) | `wall_clock_time`: number |
| `GATEWAY_STOP` (8) | `wall_clock_time`: number |
| `EXCEPTION` (9) | `function_name`, `exception_type`, `exception_value`, `traceback_str`: strings |

Example `RETURN` payload: `{"function_name":"load","return_value":{"$type":"_thread.lock","$repr":"<unlocked _thread.lock object at 0x7f...>"}}`

### Trace Values (`source/packages/ccai/timetravel/pod/tracevalues.py`)

```python
TRACE_VALUE_MAX_DEPTH = 4      # containers below this depth become repr records
TRACE_VALUE_MAX_ITEMS = 100    # longer lists/tuples/dicts become repr records
TRACE_VALUE_MAX_STRING = 4096  # longer strings become repr records
TRACE_VALUE_MAX_REPR = 512     # maximum length of "$repr"
TRACE_VALUE_TYPE_KEY = "$type"
TRACE_VALUE_REPR_KEY = "$repr"

def as_trace_value(value, depth=0): ...   # REQ-1.3.5
def as_repr_record(value) -> dict: ...    # {"$type": "<module>.<qualname>", "$repr": bounded repr}
def is_repr_record(value) -> bool: ...    # dict with exactly the two string members
```

Conversion rules, checked on the exact type (`type(value) is ...`):

| Value | Trace value |
|---|---|
| `None`, `bool` | kept |
| `int` with -2**63 <= value <= 2**64-1 | kept; otherwise repr record (ints wider than 4096 bits use `"$repr": "<int of N bits>"`) |
| `float` | kept when finite; `nan`/`inf` become repr records |
| `str` | kept when at most 4096 characters; otherwise repr record |
| `list`, `tuple` | JSON array of converted items when depth < 4 and at most 100 items; otherwise repr record |
| `dict` that is a repr record | kept |
| `dict` with only `str` keys | JSON object of converted values when depth < 4 and at most 100 items; otherwise repr record |
| anything else (sets, bytes, objects, subclasses) | repr record |

The top-level `args` items, `kwargs` values and `local_variables` values are converted at depth 1;
`return_value` at depth 0. The repr is produced by a `reprlib.Repr` subclass (`maxlevel=3`,
`maxstring=256`, `maxother=512`, `maxlong=256`), which falls back to `<Type instance at 0x...>` when
the object's `__repr__` raises, so recording never raises into the traced application.

### Design Rationale

- `struct.Struct` is pre-compiled at `__init__` time for maximum packing/unpacking speed.
- Network byte order (`!`) ensures portable binary files across architectures.
- The filename is stored outside the payload because it is a simple UTF-8 string that benefits
  from being in the scannable envelope area.
- The payload is JSON, not pickle (decisions D18, D28): `pickle.loads` on a trace from a capture
  directory or a network peer executes arbitrary code, and `pickle.dumps` raises on locks, sockets,
  generators and similar objects found in real application frames. JSON plus repr records is safe to
  read anywhere and cannot fail on an application value.
- `ensure_ascii=True` keeps the payload pure ASCII; `allow_nan=False` keeps it strict RFC 8259 JSON
  (non-finite floats are already repr records).
- `LineEvent` has an empty payload to minimize the per-line overhead when line
  tracing is enabled — the filename and lineno are already in the envelope.
- Traces written by older pods (pickle payloads) are not readable; the reader raises `ValueError`.
