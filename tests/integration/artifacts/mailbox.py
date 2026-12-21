"""Access to the mails caught by Mailpit (https://mailpit.axllent.org/docs/api-v1/)."""
import time
from typing import Any, Optional

import httpx


class Mailbox:
    def __init__(self, base_url: str):
        self._client = httpx.Client(base_url=f"{base_url}/api/v1", timeout=10)

    def close(self) -> None:
        self._client.close()

    def clear(self) -> None:
        """Delete all caught mails."""
        self._client.delete("/messages").raise_for_status()

    def messages(self) -> list[dict[str, Any]]:
        """Summaries of all caught mails, newest first."""
        resp = self._client.get("/messages")
        resp.raise_for_status()
        return resp.json()["messages"]

    def message(self, message_id: str) -> dict[str, Any]:
        """Full mail including ``Text`` and ``HTML`` bodies."""
        resp = self._client.get(f"/message/{message_id}")
        resp.raise_for_status()
        return resp.json()

    def wait_for(
            self,
            to: Optional[str] = None,
            subject: Optional[str] = None,
            timeout: float = 10,
    ) -> dict[str, Any]:
        """Wait until a mail matching all given filters arrives and return it in full.

        Polls because mails may be sent asynchronously (background tasks, workers).
        """
        deadline = time.monotonic() + timeout
        while True:
            for summary in self.messages():
                recipients = [addr["Address"] for addr in summary.get("To", [])]
                if to is not None and to not in recipients:
                    continue
                if subject is not None and subject not in summary.get("Subject", ""):
                    continue
                return self.message(summary["ID"])
            if time.monotonic() > deadline:
                raise AssertionError(f"No mail with to={to!r}, subject={subject!r} within {timeout}s")
            time.sleep(0.2)
