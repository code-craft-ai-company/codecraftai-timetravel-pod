"""
    Provides the stream handshake of the TCP and Unix socket stream backends.

    When the pod is registered with a time travel server, every TCP or Unix socket
    stream connection starts with a handshake before any trace data is sent:

    1. The pod sends one line: a UTF-8 JSON object followed by ``"\\n"``::

           {"token": "<service credential>", "process_id": "<server process id>",
            "session_id": "<capture id or null>"}

    2. The server answers with one line: a UTF-8 JSON object followed by ``"\\n"``,
       either ``{"status": "ok"}`` or ``{"status": "error", "message": "<reason>"}``.
       After an error reply the server closes the connection.

    After an ``ok`` reply the connection carries only F1.3 event records from the pod to
    the server.  There are no control frames in either direction; the pod ends the stream
    by closing the connection.

    The stream identity (token and process id) is process-wide and is set by
    :func:`ccai.timetravel.pod.configuration.configure_timetravel` after a successful
    registration.  Without an identity no handshake is sent (plain trace streams for
    collectors that are not a time travel server).
"""

import json
import socket
import threading

from typing import Optional


HANDSHAKE_ENCODING = "utf-8"
HANDSHAKE_MAX_REPLY_SIZE = 4096
HANDSHAKE_STATUS_OK = "ok"


class StreamHandshakeError(ConnectionError):
    """
        Raised when the stream handshake is rejected by the server or is malformed.
    """


class StreamIdentity:
    """
        The credential and server-assigned process id presented in the stream handshake.
    """

    __slots__ = ("_token", "_process_id")

    def __init__(self, *, token: str, process_id: str) -> None:
        """
            Create a StreamIdentity.

            :param token: The service credential (the registration ``credential_token``).
            :param process_id: The process id assigned by the server at registration.
        """
        self._token = token
        self._process_id = process_id
        return

    @property
    def token(self) -> str:
        """
            The service credential presented in the handshake.
        """
        rtnval = self._token
        return rtnval

    @property
    def process_id(self) -> str:
        """
            The server-assigned process id presented in the handshake.
        """
        rtnval = self._process_id
        return rtnval


_identity_lock = threading.Lock()
_stream_identity: Optional[StreamIdentity] = None


def set_stream_identity(*, token: str, process_id: str) -> None:
    """
        Set the process-wide stream identity used by new stream connections.

        :param token: The service credential.
        :param process_id: The process id assigned by the server at registration.
    """
    global _stream_identity
    with _identity_lock:
        _stream_identity = StreamIdentity(token=token, process_id=process_id)
    return


def clear_stream_identity() -> None:
    """
        Clear the process-wide stream identity; new stream connections send no handshake.
    """
    global _stream_identity
    with _identity_lock:
        _stream_identity = None
    return


def get_stream_identity() -> Optional[StreamIdentity]:
    """
        Return the process-wide stream identity.

        :returns: The StreamIdentity, or None when the pod is not registered.
    """
    with _identity_lock:
        rtnval = _stream_identity
    return rtnval


def build_handshake_line(*, identity: StreamIdentity, capture_id: Optional[str]) -> bytes:
    """
        Build the handshake line sent by the pod.

        :param identity: The stream identity.
        :param capture_id: The capture id sent as ``session_id``, or None.

        :returns: The encoded handshake line including the trailing newline.
    """
    message = {
        "token": identity.token,
        "process_id": identity.process_id,
        "session_id": capture_id,
    }
    rtnval = (json.dumps(message, separators=(",", ":")) + "\n").encode(HANDSHAKE_ENCODING)
    return rtnval


def perform_handshake(sock: socket.socket, *, identity: StreamIdentity,
                      capture_id: Optional[str]) -> None:
    """
        Send the handshake line on a connected socket and check the server's reply.

        The socket's current timeout bounds the wait for the reply.

        :param sock: The connected stream socket.
        :param identity: The stream identity.
        :param capture_id: The capture id sent as ``session_id``, or None.

        :raises: StreamHandshakeError
    """
    sock.sendall(build_handshake_line(identity=identity, capture_id=capture_id))

    reply = b""
    while b"\n" not in reply:
        chunk = sock.recv(HANDSHAKE_MAX_REPLY_SIZE)
        if not chunk:
            raise StreamHandshakeError("The server closed the stream during the handshake.")
        reply += chunk
        if len(reply) > HANDSHAKE_MAX_REPLY_SIZE:
            raise StreamHandshakeError("The server's handshake reply exceeds the maximum size.")

    reply_line = reply.split(b"\n", 1)[0]
    try:
        reply_message = json.loads(reply_line.decode(HANDSHAKE_ENCODING))
    except ValueError as xcpt:
        raise StreamHandshakeError(
            "The server's handshake reply is not a JSON line: {!r}".format(reply_line[:200])
        ) from xcpt

    if not isinstance(reply_message, dict) or reply_message.get("status") != HANDSHAKE_STATUS_OK:
        if isinstance(reply_message, dict):
            reason = reply_message.get("message", "")
        else:
            reason = ""
        err_msg_lines = ["The server rejected the stream handshake."]
        err_msg_lines.append("PROCESS_ID: {}".format(identity.process_id))
        err_msg_lines.append("SESSION_ID: {}".format(capture_id))
        err_msg_lines.append("REASON: {}".format(reason))
        err_msg = "\n".join(err_msg_lines)
        raise StreamHandshakeError(err_msg)

    return
