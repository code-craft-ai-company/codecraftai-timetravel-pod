"""
    Provides capture identifiers and the process-wide store of capture sessions.

    A *capture id* is an opaque name chosen by a remote controller (an MCP agent or the
    time travel server) for one capture.  It is never a path or a URI: it must match
    ``CAPTURE_ID_PATTERN`` and is resolved to a destination only by pod code, either
    inside a capture session directory created by the pod or by the operator-configured
    stream backend.

    A *capture session* is a private directory (mode 0700) created by the pod with
    :func:`tempfile.mkdtemp`.  Sessions are known only by the opaque session id returned
    when the session is created; an unknown session id never resolves to a directory.
"""

import os
import re
import shutil
import tempfile
import threading
import uuid

from typing import Dict, List, Optional, Tuple


CAPTURE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
CAPTURE_FILE_SUFFIX = ".bin"
CAPTURE_SESSION_DIR_PREFIX = "ccai_session_"


class InvalidCaptureIdError(ValueError):
    """
        Raised when a capture id is not an opaque name matching ``CAPTURE_ID_PATTERN``.
    """


def normalize_capture_id(*, capture_id: str) -> str:
    """
        Validate a capture id and return its canonical form.

        A trailing ``.bin`` (the suffix of the capture file, as returned by
        ``list_captures``) is accepted and removed.

        :param capture_id: The capture id supplied by a caller.

        :returns: The capture id without the ``.bin`` suffix.
        :raises: InvalidCaptureIdError
    """
    if not isinstance(capture_id, str):
        err_msg_lines = ["A capture id must be a string."]
        err_msg_lines.append("CAPTURE_ID: {!r}".format(capture_id))
        err_msg = "\n".join(err_msg_lines)
        raise InvalidCaptureIdError(err_msg)

    candidate = capture_id
    if candidate.endswith(CAPTURE_FILE_SUFFIX):
        candidate = candidate[:-len(CAPTURE_FILE_SUFFIX)]

    if CAPTURE_ID_PATTERN.match(candidate) is None:
        err_msg_lines = [
            "A capture id must be an opaque name of 1 to 64 letters, digits, '_' or '-'; "
            "paths and URIs are not accepted."
        ]
        err_msg_lines.append("CAPTURE_ID: {!r}".format(capture_id))
        err_msg = "\n".join(err_msg_lines)
        raise InvalidCaptureIdError(err_msg)

    rtnval = candidate
    return rtnval


class CaptureSessionStore:
    """
        Thread-safe store of the capture sessions created by this process.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: Dict[str, str] = {}
        return

    def create_session(self) -> Tuple[str, str]:
        """
            Create a private capture session directory.

            :returns: A tuple of (session_id, session_directory).
        """
        session_id = str(uuid.uuid4())
        session_dir = tempfile.mkdtemp(prefix=CAPTURE_SESSION_DIR_PREFIX)
        with self._lock:
            self._sessions[session_id] = session_dir
        rtnval = (session_id, session_dir)
        return rtnval

    def close_session(self, *, session_id: str) -> Optional[str]:
        """
            Forget a capture session and delete its directory.

            :param session_id: The session id.

            :returns: The deleted session directory, or None for an unknown session.
        """
        with self._lock:
            session_dir = self._sessions.pop(session_id, None)
        if session_dir is not None and os.path.exists(session_dir):
            shutil.rmtree(session_dir)
        rtnval = session_dir
        return rtnval

    def get_session_directory(self, *, session_id: str) -> Optional[str]:
        """
            Return the directory of a known capture session.

            :param session_id: The session id.

            :returns: The session directory, or None for an unknown session.
        """
        with self._lock:
            rtnval = self._sessions.get(session_id)
        return rtnval

    def resolve_capture_path(self, *, session_id: str, capture_id: str) -> Optional[str]:
        """
            Resolve a capture id to its capture file inside a known session directory.

            :param session_id: The session id.
            :param capture_id: The capture id (validated with :func:`normalize_capture_id`).

            :returns: The capture file path, or None for an unknown session.
            :raises: InvalidCaptureIdError
        """
        capture_name = normalize_capture_id(capture_id=capture_id)
        session_dir = self.get_session_directory(session_id=session_id)

        rtnval = None
        if session_dir is not None:
            capture_path = os.path.join(session_dir, capture_name + CAPTURE_FILE_SUFFIX)
            real_dir = os.path.realpath(session_dir)
            real_path = os.path.realpath(capture_path)
            if os.path.dirname(real_path) == real_dir:
                rtnval = capture_path
        return rtnval

    def list_capture_files(self, *, session_id: str) -> Optional[List[str]]:
        """
            List the capture file names of a known session.

            :param session_id: The session id.

            :returns: The sorted capture file names, or None for an unknown session.
        """
        session_dir = self.get_session_directory(session_id=session_id)
        rtnval = None
        if session_dir is not None:
            rtnval = sorted(
                name for name in os.listdir(session_dir)
                if name.endswith(CAPTURE_FILE_SUFFIX)
            )
        return rtnval


_capture_session_store = CaptureSessionStore()


def get_capture_session_store() -> CaptureSessionStore:
    """
        Return the process-wide capture session store.

        :returns: The singleton CaptureSessionStore.
    """
    rtnval = _capture_session_store
    return rtnval
