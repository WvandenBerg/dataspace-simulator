"""Client for sim-backend, the agent's only way into the dataspace."""

from typing import Any
from urllib.parse import quote

import httpx

from .config import CHECK_TIMEOUT_S


class BackendError(Exception):
    """sim-backend could not be reached or answered with an error."""

    def __init__(self, message: str, status: int | None = None, body: Any = None) -> None:
        super().__init__(message)
        self.status = status
        self.body = body


class BackendClient:
    def __init__(self, backend_url: str) -> None:
        self.base_url = backend_url
        self._client = httpx.AsyncClient(base_url=backend_url, timeout=30.0)

    async def check(self) -> None:
        """Raise httpx.HTTPError unless sim-backend answers its health check."""
        response = await self._client.get("/api/health", timeout=CHECK_TIMEOUT_S)
        response.raise_for_status()

    async def dataspaces(self) -> list[dict[str, Any]]:
        return await self._request("GET", "/api/dataspaces")

    async def nodes(self) -> list[dict[str, Any]]:
        return await self._request("GET", "/api/nodes")

    async def catalog(
        self, dataspace_id: str, consumer_id: str | None, provider_id: str
    ) -> list[dict[str, Any]]:
        """A provider's entries. Without a consumer, every entry, as its owner sees them."""
        params = {"dataspaceId": dataspace_id, "providerNodeId": provider_id}
        if consumer_id:
            params["consumerNodeId"] = consumer_id
        return await self._request("GET", "/api/catalog", params=params)

    async def catalog_model(self, dataspace_id: str) -> dict[str, Any]:
        return await self._request(
            "GET", f"/api/dataspaces/{quote(dataspace_id, safe='')}/catalog-model"
        )

    async def hub_profiles(self, dataspace_id: str) -> list[dict[str, Any]] | None:
        """The hub's profiles, or None while the dataspace runs no hub."""
        try:
            return await self._request(
                "GET", "/api/vocabhub/profiles", params={"dataspaceId": dataspace_id}
            )
        except BackendError as err:
            if err.status == 409:
                return None
            raise

    async def semantic_search(self, body: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/api/semantic/search", json=body)

    async def asset(self, asset_id: str) -> dict[str, Any]:
        """One asset, with its owner (`ownerNodeId`) and its content as stored."""
        return await self._request("GET", f"/api/assets/{quote(asset_id, safe='')}")

    async def publish_asset(self, body: dict[str, Any]) -> dict[str, Any]:
        """Publish an asset. With `requireValid`, a 422 carries the validation in its body."""
        return await self._request("POST", "/api/assets", json=body)

    async def close(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = await self._client.request(method, path, **kwargs)
        except httpx.HTTPError as err:
            raise BackendError(f"sim-backend is unreachable: {err or type(err).__name__}") from err
        if response.is_error:
            body = _json_or_none(response)
            raise BackendError(
                f"sim-backend answered {response.status_code} to {method} {path}: "
                f"{_error_text(response, body)}",
                status=response.status_code,
                body=body,
            )
        return response.json()


def _json_or_none(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _error_text(response: httpx.Response, body: Any) -> str:
    if body is None:
        return response.text[:200]
    if isinstance(body, dict):
        return str(body.get("details") or body.get("error") or body)[:200]
    return str(body)[:200]
