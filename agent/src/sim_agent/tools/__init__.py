"""The agent's tools. A new capability is a Tool subclass, added to `browsing_tools`."""

from .browse import GetCatalog, GetOwnCatalog, ListParticipants, SemanticSearch
from .finish import Finish
from .registry import Tool, Toolbox, ToolContext, ToolError


def browsing_tools(ctx: ToolContext) -> Toolbox:
    return Toolbox(ctx, [ListParticipants(), GetCatalog(), GetOwnCatalog(), SemanticSearch()])


__all__ = ["Finish", "Tool", "ToolContext", "ToolError", "Toolbox", "browsing_tools"]
