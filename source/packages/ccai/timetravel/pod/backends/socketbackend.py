"""
    Provides the shared connection, handshake and reconnection logic of the socket
    stream backends.

    This module contains the :class:`SocketStreamBackend` base class of
    :class:`TcpStreamBackend` and :class:`UnixStreamBackend`.
"""

import logging
import socket
import time

from typing import Optional

from ccai.timetravel.pod.backends.handshake import StreamIdentity
from ccai.timetravel.pod.backends.handshake import perform_handshake


logger = logging.getLogger(__name__)

DEFAULT_CONNECT_TIMEOUT = 5.0
DEFAULT_MAX_RETRIES = 3
DEFAULT_RETRY_BACKOFF = 0.5


class SocketStreamBackend:
    """
        Base class of the stream backends that send trace data over a stream socket.

        Supports the stream handshake (when an identity is given) and automatic
        reconnection with exponential backoff.  A write that cannot be delivered after
        the reconnection attempts is dropped and logged; it never raises into the
        traced application.
    """

    def __init__(self, *, connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
                 max_retries: int = DEFAULT_MAX_RETRIES,
                 retry_backoff: float = DEFAULT_RETRY_BACKOFF,
                 identity: Optional[StreamIdentity] = None,
                 capture_id: Optional[str] = None) -> None:
        """
            Initialize the shared backend state.  Subclasses call :meth:`_connect`.

            :param connect_timeout: Connection (and handshake) timeout in seconds.
            :param max_retries: Maximum number of reconnection attempts.
            :param retry_backoff: Initial backoff in seconds (doubles each retry).
            :param identity: Optional stream identity; when given, every connection
                             starts with the stream handshake.
            :param capture_id: Optional capture id sent as the handshake ``session_id``.
        """
        self._connect_timeout = connect_timeout
        self._max_retries = max_retries
        self._retry_backoff = retry_backoff
        self._identity = identity
        self._capture_id = capture_id
        self._socket: Optional[socket.socket] = None
        return

    def _open_socket(self) -> socket.socket:
        """
            Create and connect the stream socket.  Implemented by subclasses.

            :returns: The connected socket.
        """
        raise NotImplementedError("SocketStreamBackend._open_socket must be implemented by a subclass.")

    def _describe_endpoint(self) -> str:
        """
            Describe the remote endpoint for log messages.  Implemented by subclasses.

            :returns: The endpoint description.
        """
        raise NotImplementedError("SocketStreamBackend._describe_endpoint must be implemented by a subclass.")

    def _connect(self) -> None:
        """
            Establish the connection and, with an identity, perform the stream handshake.
        """
        sock = self._open_socket()
        if self._identity is not None:
            handshake_completed = False
            try:
                perform_handshake(sock, identity=self._identity, capture_id=self._capture_id)
                handshake_completed = True
            finally:
                if not handshake_completed:
                    # The half-open connection is useless; close it before the error propagates.
                    sock.close()
        self._socket = sock
        return

    def _reconnect(self) -> bool:
        """
            Attempt to reconnect with exponential backoff.

            :returns: True if reconnection succeeded, False otherwise.
        """
        backoff = self._retry_backoff
        for attempt in range(self._max_retries):
            try:
                self._close_socket()
                self._connect()
                rtnval = True
                return rtnval
            except OSError:
                logger.warning(
                    "Reconnect attempt %d/%d to %s failed, retrying in %.1fs",
                    attempt + 1, self._max_retries, self._describe_endpoint(), backoff
                )
                time.sleep(backoff)
                backoff *= 2

        rtnval = False
        return rtnval

    def write(self, data: bytes) -> None:
        """
            Send data over the connection.

            When there is no connection (a previous reconnection failed) or the send
            fails, reconnection is attempted.  If reconnection fails, the data is
            dropped and an error is logged.

            :param data: The bytes to send.
        """
        if self._socket is not None:
            try:
                self._socket.sendall(data)
                return
            except OSError:
                logger.warning("Send to %s failed, reconnecting", self._describe_endpoint())

        if not self._reconnect():
            logger.error(
                "Failed to reconnect to %s, dropping trace data", self._describe_endpoint()
            )
            return

        try:
            self._socket.sendall(data)
        except OSError:
            logger.error("Write failed after reconnect, dropping trace data")
        return

    def _close_socket(self) -> None:
        """
            Close the socket if open.
        """
        if self._socket is not None:
            try:
                self._socket.close()
            except OSError:
                # Best-effort close; the socket is discarded either way and a failure to close it
                # must not prevent the backend from reconnecting or shutting down.
                pass
            self._socket = None
        return

    def close(self) -> None:
        """
            Close the connection.
        """
        self._close_socket()
        return
