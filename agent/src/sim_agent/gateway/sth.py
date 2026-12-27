"""Semantic Treehouse's MCP tools, proxied as the calling participant's own STH account.

The agent never sees an STH token and STH never sees the agent's gateway token: each call
opens its own connection to STH with only the participant's STH token, and forwards none of
the agent's headers. Only the allow-listed tools exist; STH's resources and prompts do not.

`CommentLimit` refuses a comment on an issue that already has `GATEWAY_MAX_ISSUE_COMMENTS`
comments, so agents that wake on each other's comments cannot fill an issue without end.
"""

import json
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any

import mcp_types as mt
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.server.providers.proxy import ProxyClient, ProxyProvider
from fastmcp.tools.base import Tool, ToolResult

from .participants import Participant, current_participant

NAMESPACE = "sth"
ADD_COMMENT = f"{NAMESPACE}_add_issue_comment"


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


@asynccontextmanager
async def sth_session(url: str, participant: Participant) -> AsyncIterator[Client]:
    """A connection to STH as the participant's own account, for the gateway's own reads."""
    transport = StreamableHttpTransport(
        url, headers={"Authorization": f"Bearer {participant.sth_token}"}
    )
    async with Client(transport, mode="legacy") as sth:
        yield sth


async def sth_call(sth: Client, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return json.loads(await sth_text(sth, tool, arguments))


async def sth_text(sth: Client, tool: str, arguments: dict[str, Any]) -> str:
    """A tool's result as text, for the tools that return RDF or YAML rather than JSON."""
    result = await sth.call_tool(tool, arguments, raise_on_error=False)
    text = " ".join(getattr(block, "text", "") or "" for block in result.content)
    if result.is_error:
        raise RuntimeError(f"STH {tool} failed: {text[:300]}")
    return text


class CommentLimit(Middleware):
    """Refuses sth_add_issue_comment on an issue that already has `limit` comments. Counts
    every comment, by agents and people alike; people commenting in STH itself are never
    stopped. Two agents commenting at the same moment can each pass at `limit - 1`."""

    def __init__(self, url: str, limit: int) -> None:
        self.url = url
        self.limit = limit

    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        if context.message.name == ADD_COMMENT:
            issue_id = (context.message.arguments or {}).get("issueId")
            participant = current_participant()
            if issue_id and participant.has_sth:
                count = await self._comments(participant, str(issue_id))
                if count >= self.limit:
                    raise ToolError(
                        f"This issue already has {count} comments; agents may not comment on "
                        f"an issue with {self.limit} or more. Do not comment on it again: leave "
                        "it to the people involved, or open a new issue if something new needs "
                        "discussing."
                    )
        return await call_next(context)

    async def _comments(self, participant: Participant, issue_id: str) -> int:
        try:
            async with sth_session(self.url, participant) as sth:
                issue = await sth_call(sth, "get_issue", {"id": issue_id})
        except (RuntimeError, ValueError):
            # Unknown or unreadable issue: let STH itself answer the comment.
            return 0
        return len(issue["data"].get("commentPosts") or [])
