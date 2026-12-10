"""The tool layer: what the model may call, and how a call becomes data for it."""

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, ClassVar

from ..backend import BackendClient, BackendError


class ToolError(Exception):
    """A call the model can correct: bad arguments, an unknown id, an empty query."""


@dataclass(frozen=True)
class ToolContext:
    """Who the agent is: its participant's node id, in its dataspace."""

    backend: BackendClient
    dataspace_id: str
    participant_id: str


class Tool(ABC):
    name: ClassVar[str]

    @abstractmethod
    async def definition(self, ctx: ToolContext) -> dict[str, Any]:
        """The `function` part of the tool definition: name, description, parameters."""

    @abstractmethod
    async def run(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        """Do the call. Raise ToolError for anything the model should hear about."""


class Toolbox:
    """The tools of one agent. More (negotiation, transfer) arrive by registering them."""

    def __init__(self, ctx: ToolContext, tools: list[Tool] | None = None) -> None:
        self.ctx = ctx
        self._tools: dict[str, Tool] = {}
        for tool in tools or []:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"a tool named {tool.name!r} is already registered")
        self._tools[tool.name] = tool

    @property
    def names(self) -> list[str]:
        return list(self._tools)

    async def definitions(self) -> list[dict[str, Any]]:
        """Built fresh each time, since some describe the dataspace as it is now."""
        return [
            {"type": "function", "function": await tool.definition(self.ctx)}
            for tool in self._tools.values()
        ]

    async def call(self, name: str, arguments: str | None) -> dict[str, Any]:
        """Run one tool call. Failures come back as `{"error": ...}` for the model to read."""
        tool = self._tools.get(name)
        if tool is None:
            return {"error": f"There is no tool {name!r}. Available: {', '.join(self.names)}."}
        try:
            args = json.loads(arguments) if arguments and arguments.strip() else {}
        except json.JSONDecodeError as err:
            return {"error": f"The arguments are not valid JSON: {err}"}
        if not isinstance(args, dict):
            return {"error": "The arguments must be a JSON object."}
        try:
            return await tool.run(self.ctx, args)
        except (ToolError, BackendError) as err:
            return {"error": str(err)}
