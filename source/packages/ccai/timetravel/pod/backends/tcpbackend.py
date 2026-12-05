"""
    Provides the TCP socket stream backend for sending trace data over TCP.

    This module contains the :class:`TcpStreamBackend` class which sends
    serialized trace data to a remote TCP endpoint with reconnection support.
"""

import socket

from typing import Optional

from ccai.timetravel.pod.backends.handshake import StreamIdentity
from ccai.timetravel.pod.backends.socketbackend import SocketStreamBackend
from ccai.timetravel.pod.backends.socketbackend import DEFAULT_CONNECT_TIMEOUT
from ccai.timetravel.pod.backends.socketbackend import DEFAULT_MAX_RETRIES
from ccai.timetravel.pod.backends.socketbackend import DEFAULT_RETRY_BACKOFF


__all__ = [
    "TcpStreamBackend",
    "DEFAULT_CONNECT_TIMEOUT",
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_RETRY_BACKOFF",
]


class TcpStreamBackend(SocketStreamBackend):
    """
        Stream backend that sends trace data to a TCP endpoint.

        Supports the stream handshake and automatic reconnection with exponential
        backoff on failure.
    """

    def __init__(self, host: str, port: int,
                 connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
                 max_retries: int = DEFAULT_MAX_RETRIES,
                 retry_backoff: float = DEFAULT_RETRY_BACKOFF, *,
                 identity: Optional[StreamIdentity] = None,
                 capture_id: Optional[str] = None) -> None:
        """
            Create a TcpStreamBackend.

            :param host: The remote host to connect to.
            :param port: The remote port to connect to.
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
        self._host = host
        self._port = port
        self._connect()
        return

    def _open_socket(self) -> socket.socket:
        """
            Create a TCP socket connected to the remote endpoint.

            :returns: The connected socket.
        """
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(self._connect_timeout)
        connected = False
        try:
            sock.connect((self._host, self._port))
            connected = True
        finally:
            if not connected:
                sock.close()
        rtnval = sock
        return rtnval

    def _describe_endpoint(self) -> str:
        """
            Describe the remote endpoint for log messages.

            :returns: "<host>:<port>".
        """
        rtnval = "{}:{}".format(self._host, self._port)
        return rtnval
