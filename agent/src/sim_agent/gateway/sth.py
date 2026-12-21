"""Semantic Treehouse's MCP tools, proxied as the calling participant's own STH account.

The agent never sees an STH token and STH never sees the agent's gateway token: each call
opens its own connection to STH with only the participant's STH token, and forwards none of
the agent's headers. Only the allow-listed tools exist; STH's resources and prompts do not.
"""

from collections.abc import Sequence
from typing import Any

from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError
from fastmcp.server.providers.proxy import ProxyClient, ProxyProvider
from fastmcp.tools.base import Tool

from .participants import current_participant

NAMESPACE = "sth"


def _client_for_caller(url: str) -> ProxyClient:
    participant = current_participant()
    if not participant.has_sth:
        raise ToolError("Your participant has no Semantic Treehouse account.")
    transport = StreamableHttpTransport(
        url, headers={"Authorization": f"Bearer {participant.sth_token}"}
    )
    # "legacy" is the initialize handshake, which STH speaks. Mirroring the agent's era
    # instead could try a protocol STH does not offer.
    return ProxyClient(transport, forward_incoming_headers=False, mode="legacy")


def _caller_has_sth() -> bool:
    try:
        return current_participant().has_sth
    except ToolError:
        return False


class SthProvider(ProxyProvider):
    def __init__(self, url: str, allowed: Sequence[str]) -> None:
        super().__init__(lambda: _client_for_caller(url))
        self.url = url
        self.allowed = frozenset(allowed)

    async def _list_tools(self) -> Sequence[Tool]:
        if not _caller_has_sth():
            return []
        return [t for t in await super()._list_tools() if t.name in self.allowed]

    async def _get_tool(self, name: str, version: Any = None) -> Tool | None:
        if name not in self.allowed or not _caller_has_sth():
            return None
        return await super()._get_tool(name, version)

    async def _get_tool_by_hash(self, tool_hash: str, tool_name: str) -> Tool | None:
        # The hash, not the name, picks the tool, so a hashed call is never allowed.
        return None

    async def _list_resources(self) -> Sequence[Any]:
        return []

    async def _get_resource(self, *args: Any, **kwargs: Any) -> None:
        return None

    async def _list_resource_templates(self) -> Sequence[Any]:
        return []

    async def _get_resource_template(self, *args: Any, **kwargs: Any) -> None:
        return None

    async def _list_prompts(self) -> Sequence[Any]:
        return []

    async def _get_prompt(self, *args: Any, **kwargs: Any) -> None:
        return None
