"""
    Provides the Unix domain socket stream backend for sending trace data.

    This module contains the :class:`UnixStreamBackend` class which sends
    serialized trace data over a Unix domain socket with reconnection support.
"""

import os
import socket
import sys

from typing import Optional

from ccai.errors.exceptions import ConfigurationError

from ccai.timetravel.pod.backends.handshake import StreamIdentity
from ccai.timetravel.pod.backends.socketbackend import SocketStreamBackend
from ccai.timetravel.pod.backends.socketbackend import DEFAULT_CONNECT_TIMEOUT
from ccai.timetravel.pod.backends.socketbackend import DEFAULT_MAX_RETRIES
from ccai.timetravel.pod.backends.socketbackend import DEFAULT_RETRY_BACKOFF


__all__ = [
    "UnixStreamBackend",
    "DEFAULT_CONNECT_TIMEOUT",
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_RETRY_BACKOFF",
]


class UnixStreamBackend(SocketStreamBackend):
    """
        Stream backend that sends trace data over a Unix domain socket.

        Supports the stream handshake and automatic reconnection with exponential
        backoff on failure.
    """

    def __init__(self, socket_path: str,
                 connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
                 max_retries: int = DEFAULT_MAX_RETRIES,
                 retry_backoff: float = DEFAULT_RETRY_BACKOFF, *,
                 identity: Optional[StreamIdentity] = None,
                 capture_id: Optional[str] = None) -> None:
        """
            Create a UnixStreamBackend.

            :param socket_path: The path to the Unix domain socket.
            :param connect_timeout: Connection timeout in seconds.
            :param max_retries: Maximum number of reconnection attempts.
            :param retry_backoff: Initial backoff in seconds (doubles each retry).
            :param identity: Optional stream identity; when given, every connection
                             starts with the stream handshake.
            :param capture_id: Optional capture id sent as the handshake ``session_id``.
        """
        super().__init__(
            connect_timeout=connect_timeout, max_retries=max_retries,
            retry_backoff=retry_backoff, identity=identity, capture_id=capture_id,
        )
        self._socket_path = socket_path

        # Unix domain sockets are only available where the 'socket' module exposes
        # 'AF_UNIX'.  Check this here, at the point of use, so that a 'unix://'
        # backend configured on a platform without them (such as Windows) fails
        # with a clear message rather than an AttributeError from deep inside the
        # connect path.
        if not hasattr(socket, "AF_UNIX"):
            errmsg_lines = [
                "Unix domain sockets are not supported on this platform.",
                f"    platform: {sys.platform}",
                f"    socket_path: {socket_path}",
                "Use a 'file://' or 'tcp://' stream backend on this platform instead.",
            ]
            errmsg = os.linesep.join(errmsg_lines)
            raise ConfigurationError(errmsg)

        self._connect()
        return

    def _open_socket(self) -> socket.socket:
        """
            Create a Unix domain socket connected to the socket path.

            :returns: The connected socket.
        """
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self._connect_timeout)
        connected = False
        try:
            sock.connect(self._socket_path)
            connected = True
        finally:
            if not connected:
                sock.close()
        rtnval = sock
        return rtnval

    def _describe_endpoint(self) -> str:
        """
            Describe the remote endpoint for log messages.

            :returns: The socket path.
        """
        rtnval = self._socket_path
        return rtnval
