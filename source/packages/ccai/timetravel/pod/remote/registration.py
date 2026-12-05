"""
    Provides service registration with the time travel server.

    This module contains the :class:`ServiceRegistration` class which registers and
    unregisters this process with the time travel server using JSON POST requests via
    ``urllib.request``, following server specs S1.1 and S1.2 (see pod spec F5.3):

    * ``POST <service_url>/api/v1/processes/register`` with
      ``{"credential_token", "host", "pid", "application_name", "pod_version",
      "remote_control_address", "instance_credential"}``; the server answers
      ``201`` with ``{"process_id": "<uuid>", "status": "registered"}``.
    * ``POST <service_url>/api/v1/processes/unregister`` with
      ``{"process_id", "credential_token"}``.

    The service credential is sent in the request body as ``credential_token``; no
    ``Authorization`` header is sent.
"""

import json
import logging
import os
import socket
import sys
import urllib.request
import uuid

from importlib import metadata
from typing import Optional


logger = logging.getLogger(__name__)

REGISTER_PATH = "/api/v1/processes/register"
UNREGISTER_PATH = "/api/v1/processes/unregister"

POD_DISTRIBUTION_NAME = "codecraftai-timetravel-pod"
POD_VERSION_UNKNOWN = "0.0.0+unknown"

REQUEST_TIMEOUT = 10


def get_pod_version() -> str:
    """
        Return the installed version of the time travel pod distribution.

        :returns: The version string, or "0.0.0+unknown" when the distribution metadata
                  is not installed (running from a source tree).
    """
    try:
        rtnval = metadata.version(POD_DISTRIBUTION_NAME)
    except metadata.PackageNotFoundError:
        rtnval = POD_VERSION_UNKNOWN
    return rtnval


def get_default_application_name() -> str:
    """
        Return the default application name reported at registration.

        :returns: The base name of the main script (``sys.argv[0]``), or "python".
    """
    script = sys.argv[0] if sys.argv and sys.argv[0] else ""
    rtnval = os.path.basename(script) or "python"
    return rtnval


class ServiceRegistration:
    """
        Manages registration with the time travel server.

        Sends JSON payloads to the ``/api/v1/processes/register`` and
        ``/api/v1/processes/unregister`` endpoints, authenticating with the service
        credential in the ``credential_token`` body field.  The server-assigned
        ``process_id`` is kept for unregistration, the heartbeat and the stream
        handshake.
    """

    def __init__(self, service_url: str, service_credential: str,
                 remote_host: str, remote_port: int,
                 instance_credential: str, *,
                 application_name: Optional[str] = None) -> None:
        """
            Create a ServiceRegistration.

            :param service_url: The base URL of the time travel server (scheme, host and
                                port, without the ``/api/v1`` prefix).
            :param service_credential: The credential token issued by the server's
                                       credential store.
            :param remote_host: The host this instance's remote control server listens on.
            :param remote_port: The port this instance's remote control server listens on.
            :param instance_credential: The credential the server must present to this
                                        instance's remote control server.
            :param application_name: Optional application name; defaults to the base name
                                     of the main script.
        """
        self._service_url = service_url.rstrip("/")
        self._service_credential = service_credential
        self._remote_host = remote_host
        self._remote_port = remote_port
        self._instance_credential = instance_credential
        if application_name is not None:
            self._application_name = application_name
        else:
            self._application_name = get_default_application_name()
        self._instance_id = str(uuid.uuid4())
        self._process_id: Optional[str] = None
        self._registered = False
        return

    @property
    def instance_id(self) -> str:
        """
            The local instance identifier (UUID string) of this registration object.
        """
        rtnval = self._instance_id
        return rtnval

    @property
    def process_id(self) -> Optional[str]:
        """
            The process id assigned by the server at registration, or None.
        """
        rtnval = self._process_id
        return rtnval

    @property
    def registered(self) -> bool:
        """
            Whether this instance is currently registered.
        """
        rtnval = self._registered
        return rtnval

    def build_register_payload(self) -> dict:
        """
            Build the registration request body (server spec S1.1).

            :returns: The registration payload.
        """
        rtnval = {
            "credential_token": self._service_credential,
            "host": socket.gethostname(),
            "pid": os.getpid(),
            "application_name": self._application_name,
            "pod_version": get_pod_version(),
            "remote_control_address": "{}:{}".format(self._remote_host, self._remote_port),
            "instance_credential": self._instance_credential,
        }
        return rtnval

    def register(self) -> bool:
        """
            Register this application instance with the time travel server.

            :returns: True if registration succeeded, False otherwise.
        """
        payload = self.build_register_payload()
        try:
            response_body = self._send_request(REGISTER_PATH, payload)
            response = json.loads(response_body.decode("utf-8"))
            process_id = response["process_id"]
            if not isinstance(process_id, str) or not process_id:
                raise ValueError("The registration response has no 'process_id': {!r}".format(response))
            self._process_id = process_id
            self._registered = True
            logger.info(
                "Registered with time travel server: %s (process: %s)",
                self._service_url, self._process_id
            )
            rtnval = True
            return rtnval
        except Exception as exc:
            logger.error("Failed to register with time travel server: %s", exc)
            rtnval = False
            return rtnval

    def unregister(self) -> None:
        """
            Unregister this application instance from the time travel server.
        """
        if not self._registered:
            return

        payload = {
            "process_id": self._process_id,
            "credential_token": self._service_credential,
        }
        try:
            self._send_request(UNREGISTER_PATH, payload)
            self._registered = False
            logger.info(
                "Unregistered from time travel server: %s",
                self._service_url
            )
        except Exception as exc:
            logger.error(
                "Failed to unregister from time travel server: %s", exc
            )
        return

    def stop(self) -> None:
        """
            Stop participating with the server: unregister this instance.
        """
        self.unregister()
        return

    def _send_request(self, path: str, payload: dict) -> bytes:
        """
            Send a JSON POST request to the time travel server.

            :param path: The URL path (e.g. "/api/v1/processes/register").
            :param payload: The JSON payload to send.

            :returns: The response body as bytes.
        """
        url = f"{self._service_url}{path}"
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            rtnval = response.read()
        return rtnval
