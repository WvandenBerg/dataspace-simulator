"""The browse and publish tools from `sim_agent.tools`, served over MCP as the caller."""

import asyncio
import hashlib
import json
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import mcp_types as mt
from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools.base import Tool, ToolResult
from pydantic import PrivateAttr

from ..backend import BackendClient, BackendError
from ..tools import ToolContext
from ..tools import ToolError as AgentToolError
from ..tools.browse import GetCatalog, GetOwnCatalog, ListParticipants, SemanticSearch
from ..tools.publish import PublishAsset
from ..tools.registry import Tool as AgentTool
from .participants import Participant, Participants, current_participant

log = logging.getLogger(__name__)


class DataspaceTool(Tool):
    """One Toolbox tool. Its description and schema depend on the caller's dataspace, so
    `ParticipantSchemas` fills them in for each list; these are only placeholders."""

    _tool: AgentTool = PrivateAttr()
    _backend: BackendClient = PrivateAttr()

    @classmethod
    def wrap(cls, tool: AgentTool, backend: BackendClient) -> "DataspaceTool":
        wrapped = cls(name=tool.name, description="", parameters={"type": "object"})
        wrapped._tool, wrapped._backend = tool, backend
        return wrapped

    def context(self, participant: Participant | None = None) -> ToolContext:
        participant = participant or current_participant()
        return ToolContext(self._backend, participant.dataspace_id, participant.participant_id)

    async def definition_for(self, participant: Participant) -> dict[str, Any]:
        return await self._tool.definition(self.context(participant))

    async def for_caller(self) -> "DataspaceTool":
        definition = await self._tool.definition(self.context())
        return self.model_copy(
            update={
                "description": definition["description"],
                "parameters": definition["parameters"],
            }
        )

    async def run(self, arguments: dict[str, Any]) -> ToolResult:
        try:
            result = await self._tool.run(self.context(), arguments or {})
        except (AgentToolError, BackendError) as err:
            raise ToolError(str(err)) from err
        return ToolResult(content=json.dumps(result, ensure_ascii=False))


def dataspace_tools(backend: BackendClient) -> list[DataspaceTool]:
    return [
        DataspaceTool.wrap(tool, backend)
        for tool in (
            ListParticipants(),
            GetCatalog(),
            GetOwnCatalog(),
            SemanticSearch(),
            PublishAsset(),
        )
    ]


class ParticipantSchemas(Middleware):
    """Describes each dataspace tool as the calling participant sees it."""

    async def on_list_tools(
        self,
        context: MiddlewareContext[mt.ListToolsRequest],
        call_next: CallNext[mt.ListToolsRequest, Sequence[Tool]],
    ) -> Sequence[Tool]:
        out: list[Tool] = []
        for tool in await call_next(context):
            if isinstance(tool, DataspaceTool):
                try:
                    tool = await tool.for_caller()
                except (AgentToolError, BackendError) as err:
                    # Listed anyway: a call then explains what is wrong.
                    log.warning("Cannot describe %s for this participant: %s", tool.name, err)
            out.append(tool)
        return out


class ToolListWatch:
    """Tells listening clients when a dataspace tool changes for any participant.

    A tool's definition follows its dataspace: a new catalog profile, the hub going on or off,
    or an entry that fills a field for the first time all change `semantic_search`. The
    backend pushes nothing, so this builds every participant's definitions again each
    interval, as `ParticipantSchemas` would, and sends `notifications/tools/list_changed` when
    one differs. It reaches every listening client, which then lists its own tools again.
    Clients on the handshake-era protocol do not listen; they see a change at their next list.
    """

    def __init__(
        self,
        tools: Sequence[DataspaceTool],
        participants: Participants,
        notify: Callable[[], Awaitable[None]],
        interval_s: float,
    ) -> None:
        self.tools = tools
        self.participants = participants
        self.notify = notify
        self.interval_s = interval_s
        self._seen: dict[tuple[str, str], str] = {}

    async def run(self) -> None:
        while True:
            try:
                await self.check()
            except Exception:
                log.exception("Checking the dataspace tools for changes failed.")
            await asyncio.sleep(self.interval_s)

    async def check(self) -> bool:
        """Compare every participant's tools with the last check; notify if any changed."""
        changed: list[str] = []
        for participant in self.participants.all():
            try:
                fingerprint = await self._fingerprint(participant)
            except (AgentToolError, BackendError) as err:
                # Keep the last fingerprint: a backend that is briefly away changes nothing.
                log.debug("Cannot describe tools for %s: %s", participant.participant_id, err)
                continue
            key = (participant.dataspace_id, participant.participant_id)
            before = self._seen.get(key)
            self._seen[key] = fingerprint
            if before is not None and before != fingerprint:
                changed.append(participant.participant_id)
        if changed:
            log.info("Dataspace tools changed for %s; telling clients.", ", ".join(changed))
            await self.notify()
        return bool(changed)

    async def _fingerprint(self, participant: Participant) -> str:
        definitions = [await tool.definition_for(participant) for tool in self.tools]
        return hashlib.sha256(json.dumps(definitions, sort_keys=True).encode()).hexdigest()
