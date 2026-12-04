"""Atomic hot reload: an audit sees the old pack or the new one, never a mix."""

import threading
from collections.abc import Mapping

from callguard.policy.loader import PolicySet, parse_policies


class PolicyStore:
    """Holds the policy set in force.

    Invariant: ``current`` always returns one complete, validated set. Readers take the reference
    once per call and keep using it; a reload only changes which set later calls get.
    """

    def __init__(self, initial: PolicySet) -> None:
        """Start with an already validated set."""
        self._current = initial
        self._write_lock = threading.Lock()

    @property
    def current(self) -> PolicySet:
        """Return the set in force. Reading one reference is atomic, so no lock is needed."""
        return self._current

    def apply(self, files: Mapping[str, str]) -> PolicySet:
        """Validate new file contents and put them in force.

        Raise PolicyError and keep the old set if anything in them is invalid.
        """
        with self._write_lock:
            candidate = parse_policies(files)
            self._current = candidate
        return candidate
