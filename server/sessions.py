"""Who is signed in. A prototype sign-in, as in the Streamlit dashboard: it is not real security.

A person who signs in gets a random token, kept in this process only and handed to the browser as a cookie the
page's own script cannot read. Restarting the service signs everyone out. Nothing is written to disk.
"""

from __future__ import annotations

import secrets
import threading

from dashboard import access


class Sessions:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._open: dict[str, str] = {}

    def open(self, user_id: str) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._open[token] = user_id
        return token

    def who(self, token: str | None) -> dict | None:
        """The person signed in with this token, while the sign-in screen still offers them; else None."""
        if not token:
            return None
        with self._lock:
            user_id = self._open.get(token)
        if user_id is None or user_id not in {user["id"] for user in access.offered()}:
            return None
        return access.find(user_id)

    def close(self, token: str | None) -> None:
        if token:
            with self._lock:
                self._open.pop(token, None)

    def count(self) -> int:
        with self._lock:
            return len(self._open)
