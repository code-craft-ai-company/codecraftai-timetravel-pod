# F1.3 — Hybrid Serialization Format: Requirements

## Overview
Provide a zero-dependency serialization scheme that converts `TraceEvent` objects into a compact binary
representation using `struct` for fixed-size event envelopes and a UTF-8 JSON document for the
variable-size payload.

The trace format is **data only** (decisions D18 and D28). It carries no pickled objects, and reading a
trace never constructs an application object or runs application code. This format is the wire contract
between the pod and the time travel server: the server reads exactly the records described here.

## User Stories

### US-1: Fast Serialization
As a developer, I want trace events to be serialized with minimal overhead so that tracing does not
significantly degrade application performance.

### US-2: Fast Scanning
As a developer building trace analysis tools, I want to quickly scan through serialized events by reading
fixed-size headers without deserializing payloads, enabling efficient filtering and seeking.

### US-3: Safe, Inspectable Values
As a developer, I want function arguments, return values, and variable snapshots to be recorded as plain
data (JSON values, or a bounded `repr` for objects JSON cannot represent) so that I can inspect them, and
so that reading a trace from an untrusted source can never execute code.

## Requirements (EARS Notation)

### REQ-1.3.1
The system shall provide a `TraceSerializer` class that serializes `TraceEvent` objects into bytes using
a three-part record: a struct envelope, the filename, and a JSON payload.

### REQ-1.3.2
The struct envelope SHALL contain: event type (1 byte, unsigned char), timestamp_ns (8 bytes, unsigned
long long), thread_id (8 bytes, unsigned long long), filename length (4 bytes, unsigned int),
lineno (4 bytes, unsigned int), payload length (4 bytes, unsigned int), in network byte order
(`struct` format `"!BQQIII"`).

### REQ-1.3.3
The struct envelope SHALL be followed by the filename bytes (UTF-8 encoded, filename length bytes),
followed by the payload bytes (payload length bytes).

### REQ-1.3.4
The payload SHALL be one JSON object (RFC 8259) encoded as UTF-8, produced with
`json.dumps(payload, ensure_ascii=True, allow_nan=False, separators=(",", ":"))`. Its members are the
event-specific data listed in the design's payload table. An event without payload data (a `LINE` event)
SHALL have payload length 0.

### REQ-1.3.5
Every captured value (each item of `args`, each value of `kwargs`, `return_value` and each value of
`local_variables`) SHALL be converted to a *trace value* before it is encoded:
- `None`, `bool`, `int` in the range -2**63 to 2**64-1, finite `float`, and `str` of at most 4096
  characters are kept as they are (exact types only, not subclasses);
- `list` and `tuple` become JSON arrays, and `dict` with only `str` keys becomes a JSON object, when the
  container holds at most 100 items and lies at most 4 levels deep below the top-level value;
  its items are converted by the same rules;
- every other value becomes a *repr record*: a JSON object with exactly two string members,
  `"$type"` (the value type's `"<module>.<qualname>"`) and `"$repr"` (a `reprlib` repr of at most
  512 characters).
A dict that already is a repr record is kept as it is, so the conversion is idempotent.

### REQ-1.3.6
WHEN a captured value cannot be represented as JSON, the serializer SHALL record its repr record and
SHALL NOT raise into the traced application.

### REQ-1.3.7
The system shall provide a `TraceDeserializer` class that reads the binary format and reconstructs
`TraceEvent` objects. It SHALL parse payloads with `json.loads` only; captured values come back as trace
values (repr records stay dicts), and `CallEvent.args` comes back as a tuple.

### REQ-1.3.8
WHEN a payload is not valid UTF-8 JSON (for example a pickle payload written by an older pod), the
`TraceDeserializer` SHALL raise `ValueError` and SHALL NOT interpret the bytes in any other way.

### REQ-1.3.9
The `TraceDeserializer` shall support header-only reads for scanning (read envelope, skip payload).

### REQ-1.3.10
The serialization SHALL use only Python standard library modules (`struct`, `json`, `reprlib`, `math`).
The modules `pickle`, `marshal` and `shelve` SHALL NOT be used anywhere in the trace format.

## Acceptance Criteria

- AC-1: A `TraceEvent` whose captured values are JSON values round-trips through serialize → deserialize
  with all fields preserved (`args` as a tuple).
- AC-2: The struct envelope has a fixed size of 29 bytes (1 + 8 + 8 + 4 + 4 + 4).
- AC-3: Scanning by header-only reads correctly skips payloads.
- AC-4: No third-party imports are required.
- AC-5: An unpicklable local (a `threading.Lock`) is recorded as `{"$type": "_thread.lock", "$repr": ...}`
  and the traced code is not affected.
- AC-6: A planted pickle payload is rejected with `ValueError` and is never unpickled.
