"""The participant gateway: the agents' one way into the dataspace and Semantic Treehouse."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

import httpx
from fastmcp import FastMCP
from fastmcp.server.lifespan import lifespan
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..backend import BackendClient
from ..config import CHECK_TIMEOUT_S, display_url
from .calllog import CallLog
from .config import GatewaySettings
from .dataspace import ParticipantSchemas, ToolListWatch, dataspace_tools
from .events import EVENTS, issue_events
from .participants import Participants, ParticipantTokenVerifier
from .pipeline import build_generator, build_pipeline, pipeline_tools
from .sth import NAMESPACE, CommentLimit, SthProvider

log = logging.getLogger(__name__)

INSTRUCTIONS = (
    "You act as one participant in a simulated dataspace. These tools are your only way into "
    "it: they show the dataspace as your participant sees it. Tools starting with sth_ reach "
    "Semantic Treehouse, the vocabulary hub, with your participant's own account."
)


def build(settings: GatewaySettings) -> FastMCP:
    participants = Participants(settings.participants_file)
    backend = BackendClient(settings.backend_url)
    tools = dataspace_tools(backend)

    @lifespan
    async def watch_tools(server: FastMCP) -> AsyncIterator[dict]:
        if settings.tools_poll_s <= 0:
            log.info("GATEWAY_TOOLS_POLL_S is 0: clients are not told when tools change.")
            yield {}
            return
        watch = ToolListWatch(
            tools, participants, server.notify_tools_changed, settings.tools_poll_s
        )
        task = asyncio.create_task(watch.run())
        try:
            yield {}
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    mcp = FastMCP(
        "sim-gateway",
        instructions=INSTRUCTIONS,
        auth=ParticipantTokenVerifier(participants),
        lifespan=watch_tools,
    )
    mcp.add_middleware(CallLog(settings.call_log_file))
    mcp.add_middleware(ParticipantSchemas())
    for tool in tools:
        mcp.add_tool(tool)
    if settings.sth_mcp_url:
        mcp.add_provider(SthProvider(settings.sth_mcp_url, settings.sth_tools), namespace=NAMESPACE)
        log.info(
            "Proxying %d Semantic Treehouse tool(s) from %s.",
            len(settings.sth_tools),
            display_url(settings.sth_mcp_url),
        )
        if settings.max_issue_comments > 0:
            mcp.add_middleware(CommentLimit(settings.sth_mcp_url, settings.max_issue_comments))
            log.info(
                "Agents may not comment on an STH issue with %d or more comments.",
                settings.max_issue_comments,
            )
        if settings.events_poll_s > 0:
            mcp.add_extension(issue_events(settings.sth_mcp_url, settings.events_poll_s))
            log.info(
                "Offering events %s, read from STH every %g s.",
                ", ".join(EVENTS),
                settings.events_poll_s,
            )
        else:
            log.info("GATEWAY_EVENTS_POLL_S is 0: no events.")
    else:
        log.info("STH_MCP_URL is empty: no Semantic Treehouse tools.")

    if settings.pipeline_enabled:
        pipeline = build_pipeline(
            backend,
            settings.pipeline_state_dir,
            settings.message_translator_url,
            settings.message_translator_api_key,
            settings.matching_service_url,
            settings.sth_mcp_url,
        )
        generator = None
        if settings.sssom_to_jsonata_url and settings.sth_mcp_url:
            generator = build_generator(
                pipeline, settings.sssom_to_jsonata_url, settings.sth_mcp_url
            )
            log.info(
                "Generating translation mappings with sssom-to-jsonata at %s.",
                display_url(settings.sssom_to_jsonata_url),
            )
        for tool in pipeline_tools(pipeline, generator):
            mcp.add_tool(tool)
        log.info(
            "Pipeline on: message-translator at %s, matching at %s.",
            display_url(settings.message_translator_url),
            display_url(settings.matching_service_url),
        )
    else:
        log.info("MESSAGE_TRANSLATOR_URL or MATCHING_SERVICE_URL is empty: no pipeline tools.")

    @mcp.custom_route("/health", methods=["GET"])
    async def health(request: Request) -> JSONResponse:
        body: dict[str, object] = {"participants": len(participants)}
        try:
            await backend.check()
            body["backend"] = "ok"
        except httpx.HTTPError as err:
            body["backend"] = f"unreachable: {err or type(err).__name__}"
        body["sth"] = await _sth_status(settings.sth_mcp_url)
        ok = body["backend"] == "ok"
        body["status"] = "ok" if ok else "degraded"
        return JSONResponse(body, status_code=200 if ok else 503)

    return mcp


async def _sth_status(url: str) -> str:
    """STH answers an unauthenticated request with 401 when its MCP server is on."""
    if not url:
        return "off"
    try:
        async with httpx.AsyncClient(timeout=CHECK_TIMEOUT_S) as client:
            response = await client.get(url)
    except httpx.HTTPError as err:
        return f"unreachable: {err or type(err).__name__}"
    if response.status_code == 401:
        return "ok"
    return f"unexpected answer {response.status_code}, is its MCP server enabled?"
