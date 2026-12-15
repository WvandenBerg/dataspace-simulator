"""Client for sim-backend, the agent's only way into the dataspace."""

import httpx

from .config import CHECK_TIMEOUT_S, Settings


class BackendClient:
    def __init__(self, settings: Settings) -> None:
        self.base_url = settings.backend_url
        self._client = httpx.AsyncClient(base_url=settings.backend_url, timeout=30.0)

    async def check(self) -> None:
        """Raise httpx.HTTPError unless sim-backend answers its health check."""
        response = await self._client.get("/api/health", timeout=CHECK_TIMEOUT_S)
        response.raise_for_status()

    async def close(self) -> None:
        await self._client.aclose()
