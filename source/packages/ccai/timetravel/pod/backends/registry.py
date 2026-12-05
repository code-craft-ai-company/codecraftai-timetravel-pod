"""
    Provides the stream backend registry for URI-based backend creation.

    This module contains the :class:`StreamBackendRegistry` class which maps
    URI schemes to backend factory functions, and the default registry
    factory that pre-registers the file, TCP, and Unix backends.

    A backend may be created for an opaque capture id (see
    :mod:`ccai.timetravel.pod.capturesessions`).  The capture id is resolved by the
    backend, never used as a path or URI:

    * ``file://<path>``: the capture is written to ``<capture_id>.bin`` in the directory
      of ``<path>``;
    * ``tcp://`` and ``unix://``: the capture id is sent as ``session_id`` in the stream
      handshake (see :mod:`ccai.timetravel.pod.backends.handshake`).
"""

import os

from typing import Optional
from urllib.parse import urlparse
from urllib.request import url2pathname

from ccai.timetravel.pod.backends.filebackend import FileStreamBackend
from ccai.timetravel.pod.backends.handshake import get_stream_identity
from ccai.timetravel.pod.backends.tcpbackend import TcpStreamBackend
from ccai.timetravel.pod.backends.unixbackend import UnixStreamBackend
from ccai.timetravel.pod.capturesessions import CAPTURE_FILE_SUFFIX
from ccai.timetravel.pod.capturesessions import normalize_capture_id


class StreamBackendRegistry:
    """
        Registry mapping URI schemes to stream backend factory functions.
    """

    def __init__(self) -> None:
        self._factories: dict = {}
        return

    def register(self, scheme: str, factory) -> None:
        """
            Register a factory function for a URI scheme.

            :param scheme: The URI scheme (e.g. "file", "tcp", "unix").
            :param factory: A callable that accepts a ParseResult and returns a backend.
        """
        self._factories[scheme] = factory
        return

    def validate_uri(self, uri: str) -> None:
        """
            Check that a URI names a registered scheme, without creating a backend.

            :param uri: A URI string such as "file:///tmp/trace.bin" or "tcp://host:9090".

            :raises: ValueError
        """
        parsed = urlparse(uri)
        self._get_factory(parsed.scheme)
        return

    def create_backend(self, uri: str, *, capture_id: Optional[str] = None):
        """
            Parse a URI and create the corresponding stream backend.

            :param uri: A URI string such as "file:///tmp/trace.bin" or "tcp://host:9090".
            :param capture_id: Optional opaque capture id the backend resolves; it is
                               passed to the factory as the ``capture_id`` keyword.

            :returns: A stream backend instance.

            :raises: ValueError
        """
        parsed = urlparse(uri)
        factory = self._get_factory(parsed.scheme)

        if capture_id is None:
            rtnval = factory(parsed)
        else:
            capture_id = normalize_capture_id(capture_id=capture_id)
            rtnval = factory(parsed, capture_id=capture_id)
        return rtnval

    def _get_factory(self, scheme: str):
        """
            Return the factory registered for a scheme.

            :param scheme: The URI scheme.

            :returns: The factory callable.

            :raises: ValueError
        """
        if scheme not in self._factories:
            errmsg = (
                f"Unknown stream backend scheme: '{scheme}'. "
                f"Known schemes: {list(self._factories.keys())}"
            )
            raise ValueError(errmsg)

        rtnval = self._factories[scheme]
        return rtnval

    @property
    def registered_schemes(self) -> list:
        """
            Return the list of registered URI schemes.

            :returns: A list of scheme strings.
        """
        rtnval = list(self._factories.keys())
        return rtnval


def _create_file_backend(parsed, capture_id: Optional[str] = None) -> FileStreamBackend:
    """
        Factory function for creating a FileStreamBackend from a parsed URI.

        The URI path is converted back into a native filesystem path with
        :func:`urllib.request.url2pathname` so that a URI produced by
        :meth:`pathlib.Path.as_uri` round-trips on every platform.  On Windows
        ``file:///C:/traces/trace.bin`` parses to the path ``/C:/traces/trace.bin``,
        which is not a usable filesystem path until the leading slash is removed
        and the separators are converted.

        With a capture id the capture is written to ``<capture_id>.bin`` in the
        directory of the configured file.

        :param parsed: A urllib.parse.ParseResult.
        :param capture_id: Optional validated capture id.

        :returns: A FileStreamBackend instance.
    """
    file_path = url2pathname(parsed.path)
    if capture_id is not None:
        file_path = os.path.join(os.path.dirname(file_path), capture_id + CAPTURE_FILE_SUFFIX)
    rtnval = FileStreamBackend(file_path=file_path)
    return rtnval


def _create_tcp_backend(parsed, capture_id: Optional[str] = None) -> TcpStreamBackend:
    """
        Factory function for creating a TcpStreamBackend from a parsed URI.

        The backend performs the stream handshake when a stream identity was set
        with :func:`ccai.timetravel.pod.backends.handshake.set_stream_identity`.

        :param parsed: A urllib.parse.ParseResult.
        :param capture_id: Optional validated capture id, sent as the handshake ``session_id``.

        :returns: A TcpStreamBackend instance.
    """
    host = parsed.hostname or "localhost"
    port = parsed.port or 9090
    rtnval = TcpStreamBackend(
        host=host, port=port, identity=get_stream_identity(), capture_id=capture_id
    )
    return rtnval


def _create_unix_backend(parsed, capture_id: Optional[str] = None) -> UnixStreamBackend:
    """
        Factory function for creating a UnixStreamBackend from a parsed URI.

        The backend performs the stream handshake when a stream identity was set
        with :func:`ccai.timetravel.pod.backends.handshake.set_stream_identity`.

        :param parsed: A urllib.parse.ParseResult.
        :param capture_id: Optional validated capture id, sent as the handshake ``session_id``.

        :returns: A UnixStreamBackend instance.
    """
    socket_path = parsed.path
    rtnval = UnixStreamBackend(
        socket_path=socket_path, identity=get_stream_identity(), capture_id=capture_id
    )
    return rtnval


def create_default_registry() -> StreamBackendRegistry:
    """
        Create and return a pre-configured StreamBackendRegistry with the
        built-in file, TCP, and Unix backend factories.

        :returns: A StreamBackendRegistry with "file", "tcp", and "unix" registered.
    """
    registry = StreamBackendRegistry()
    registry.register("file", _create_file_backend)
    registry.register("tcp", _create_tcp_backend)
    registry.register("unix", _create_unix_backend)
    rtnval = registry
    return rtnval
