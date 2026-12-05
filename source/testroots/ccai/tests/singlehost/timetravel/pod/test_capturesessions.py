"""
    Tests for capture ids and the capture session store.
"""

import os
import stat

from ccai.timetravel.pod.capturesessions import CaptureSessionStore
from ccai.timetravel.pod.capturesessions import InvalidCaptureIdError
from ccai.timetravel.pod.capturesessions import normalize_capture_id


def test_normalize_capture_id_accepts_opaque_names() -> None:
    """
        Verify opaque names are accepted and a '.bin' suffix is removed.
    """
    assert normalize_capture_id(capture_id="cap_1-A") == "cap_1-A"
    assert normalize_capture_id(capture_id="cap1.bin") == "cap1"

    return


def test_normalize_capture_id_rejects_paths_and_uris() -> None:
    """
        Verify paths, traversal, URIs and empty or long names are rejected.
    """
    rejected = [
        "", "../escaped", "a/b", "a\\b", "/etc/passwd", "file:///tmp/x",
        "tcp://127.0.0.1:9", "x" * 65, "C:x", None,
    ]
    for capture_id in rejected:
        raised = False
        try:
            normalize_capture_id(capture_id=capture_id)
        except InvalidCaptureIdError:
            raised = True
        assert raised, capture_id

    return


def test_session_directory_is_private_and_unknown_sessions_do_not_resolve() -> None:
    """
        Verify a session directory is created with mode 0700 and only known
        sessions resolve capture paths (MYT-252, MYT-015).
    """
    store = CaptureSessionStore()
    session_id, session_dir = store.create_session()
    try:
        if os.name == "posix":
            mode = stat.S_IMODE(os.stat(session_dir).st_mode)
            assert mode & 0o077 == 0, "session dir mode is %o" % mode

        assert session_id not in session_dir
        resolved = store.resolve_capture_path(session_id=session_id, capture_id="cap1")
        assert resolved == os.path.join(session_dir, "cap1.bin")
        assert store.resolve_capture_path(session_id="never-created", capture_id="cap1") is None
    finally:
        store.close_session(session_id=session_id)

    assert not os.path.exists(session_dir)
    assert store.get_session_directory(session_id=session_id) is None

    return
