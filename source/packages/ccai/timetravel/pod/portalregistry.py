"""
    Provides the thread-safe portal registry for managing portal activation state.

    This module contains the :class:`PortalRegistry` class which tracks which
    named portals are activated for tracing, and provides a process-wide
    singleton accessor.
"""

import threading
import uuid

from typing import Optional

from ccai.timetravel.pod.capturesessions import normalize_capture_id


class PortalRegistry:
    """
        Thread-safe registry of portal names and their activation state.

        Uses a ``threading.Lock`` to protect the internal dictionary from
        concurrent access.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._portals: dict = {}
        return

    def activate_portal(self, name: str, expression: str = None, once: bool = False,
                        capture_id: str = None, session_id: Optional[str] = None) -> None:
        """
            Activate a single portal by name.

            :param name: The portal name to activate.
            :param expression: Optional Python expression to dynamically determine tracing.
            :param once: If True, trace exactly once and deactivate the portal.
            :param capture_id: Optional opaque capture id (never a path or URI); it is
                               resolved by the capture session or the configured stream
                               backend.
            :param session_id: Optional capture session id; when given the capture is
                               written to that session's private directory (a capture
                               id is generated when none is given).

            :raises: InvalidCaptureIdError
        """
        if capture_id is not None:
            capture_id = normalize_capture_id(capture_id=capture_id)
        elif session_id is not None:
            capture_id = str(uuid.uuid4())

        with self._lock:
            self._portals[name] = {
                "active": True,
                "expression": expression,
                "once": once,
                "capture_id": capture_id,
                "session_id": session_id,
            }
        return

    def deactivate_portal(self, name: str) -> None:
        """
            Deactivate a single portal by name.

            :param name: The portal name to deactivate.
        """
        with self._lock:
            if name in self._portals:
                self._portals[name]["active"] = False
            else:
                self._portals[name] = {
                    "active": False, "expression": None, "once": False,
                    "capture_id": None, "session_id": None,
                }
        return

    def is_portal_active(self, name: str) -> bool:
        """
            Check whether a portal is active.

            Returns False for unknown portal names.

            :param name: The portal name to check.

            :returns: True if the portal is active, False otherwise.
        """
        with self._lock:
            portal_info = self._portals.get(name, {})
            rtnval = portal_info.get("active", False)
        return rtnval

    def get_portal_info(self, name: str) -> dict:
        """
            Return a portal's dictionary info.

            :param name: The portal name.

            :returns: The portal info dict, or an empty dict if not configured.
        """
        with self._lock:
            rtnval = self._portals.get(name, {})
            # Make a copy to avoid exposing the internal structure
            rtnval = dict(rtnval)
        return rtnval

    def activate_portals(self, names: list) -> None:
        """
            Activate multiple portals at once.

            :param names: A list of portal names to activate.
        """
        with self._lock:
            for name in names:
                self._portals[name] = {
                    "active": True,
                    "expression": None,
                    "once": False,
                    "capture_id": None,
                    "session_id": None,
                }
        return

    def deactivate_all(self) -> None:
        """
            Deactivate all registered portals.
        """
        with self._lock:
            for name in self._portals:
                self._portals[name]["active"] = False
        return

    def list_portals(self) -> list:
        """
            List all registered portals and their activation state.

            :returns: A list of dicts with 'name', 'active', 'expression', 'once', 'capture_id'
                      and 'session_id' keys.
        """
        with self._lock:
            rtnval = [
                {
                    "name": name,
                    "active": info.get("active", False),
                    "expression": info.get("expression", None),
                    "once": info.get("once", False),
                    "capture_id": info.get("capture_id", None),
                    "session_id": info.get("session_id", None),
                }
                for name, info in self._portals.items()
            ]
        return rtnval


_portal_registry = PortalRegistry()


def get_portal_registry() -> PortalRegistry:
    """
        Return the process-wide singleton PortalRegistry instance.

        :returns: The singleton PortalRegistry.
    """
    rtnval = _portal_registry
    return rtnval
