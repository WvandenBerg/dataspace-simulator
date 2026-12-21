"""Every tool call through the gateway, one JSON line each, for following and comparing runs."""

import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import mcp_types as mt
from fastmcp.server.dependencies import get_http_headers
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools.base import ToolResult

from .participants import current_participant

log = logging.getLogger("sim_agent.gateway.calls")

SUMMARY_CHARS = 300


class CallLog(Middleware):
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        participant = current_participant()
        entry: dict[str, Any] = {
            "time": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "dataspaceId": participant.dataspace_id,
            "participantId": participant.participant_id,
            "tool": context.message.name,
            "arguments": context.message.arguments or {},
            "session": get_http_headers(include={"mcp-session-id"}).get("mcp-session-id"),
        }
        if context.message.name.startswith("sth_"):
            entry["sthAccount"] = participant.sth_account
        start = time.monotonic()
        try:
            result = await call_next(context)
        except Exception as err:
            entry["error"] = str(err)[:SUMMARY_CHARS] or type(err).__name__
            raise
        else:
            text = _text(result)
            entry["error" if result.is_error else "result"] = text[:SUMMARY_CHARS]
            return result
        finally:
            entry["ms"] = round((time.monotonic() - start) * 1000)
            self._write(entry)

    def _write(self, entry: dict[str, Any]) -> None:
        outcome = "error" if "error" in entry else "ok"
        log.info("%s %s %s (%d ms)", entry["participantId"], entry["tool"], outcome, entry["ms"])
        try:
            with self.path.open("a", encoding="utf-8") as out:
                out.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
        except OSError as err:
            log.error("Cannot write the call log %s: %s", self.path, err)


def _text(result: ToolResult) -> str:
    return " ".join(getattr(block, "text", "") or "" for block in result.content or [])
