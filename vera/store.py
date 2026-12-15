"""Versioned in-memory context store keyed by (scope, context_id)."""
import threading
from typing import Dict, Optional, Tuple

SCOPES = ("category", "merchant", "customer", "trigger")


class ContextStore:
    def __init__(self) -> None:
        self._data: Dict[Tuple[str, str], Tuple[int, dict]] = {}
        self._lock = threading.Lock()

    def put(self, scope: str, context_id: str, version: int, payload: dict) -> Tuple[bool, int]:
        """Returns (accepted, current_version).
        Same or lower version -> not stored (stale). Higher replaces atomically."""
        key = (scope, context_id)
        with self._lock:
            cur = self._data.get(key)
            if cur is not None and cur[0] >= version:
                return False, cur[0]
            self._data[key] = (version, payload)
            return True, version

    def get(self, scope: str, context_id: str) -> Optional[dict]:
        item = self._data.get((scope, context_id))
        return item[1] if item else None

    def version(self, scope: str, context_id: str) -> Optional[int]:
        item = self._data.get((scope, context_id))
        return item[0] if item else None

    def counts(self) -> Dict[str, int]:
        out = {s: 0 for s in SCOPES}
        with self._lock:
            for (scope, _cid) in self._data:
                out[scope] = out.get(scope, 0) + 1
        return out

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
