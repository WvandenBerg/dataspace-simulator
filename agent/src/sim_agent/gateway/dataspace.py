"""The browse tools from `sim_agent.tools`, served over MCP as the calling participant."""

import json
import logging
from collections.abc import Sequence
from typing import Any

import mcp_types as mt
from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools.base import Tool, ToolResult
from pydantic import PrivateAttr

from ..backend import BackendClient, BackendError
from ..tools import ToolContext
from ..tools import ToolError as AgentToolError
from ..tools.browse import GetCatalog, ListParticipants, SemanticSearch
from ..tools.registry import Tool as AgentTool
from .participants import current_participant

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

    def context(self) -> ToolContext:
        participant = current_participant()
        return ToolContext(self._backend, participant.dataspace_id, participant.participant_id)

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
        for tool in (ListParticipants(), GetCatalog(), SemanticSearch())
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
