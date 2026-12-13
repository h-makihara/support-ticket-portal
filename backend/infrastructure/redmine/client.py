"""Connection settings shared by the Redmine adapters."""

from dataclasses import dataclass, field

import httpx


@dataclass(frozen=True)
class Redmine:
    base_url: str
    project_id: str
    service_key: str = field(repr=False)

    def client(self, api_key: str, *, timeout: float = 10.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url,
            headers={"X-Redmine-API-Key": api_key, "Content-Type": "application/json"},
            timeout=timeout,
        )
