"""The participant gateway: the agents' one way into the dataspace."""

import httpx
from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

from ..backend import BackendClient
from .calllog import CallLog
from .config import GatewaySettings
from .dataspace import ParticipantSchemas, dataspace_tools
from .participants import Participants, ParticipantTokenVerifier

INSTRUCTIONS = (
    "You act as one participant in a simulated dataspace. These tools are your only way into "
    "it: they show the dataspace as your participant sees it."
)


def build(settings: GatewaySettings) -> FastMCP:
    participants = Participants(settings.participants_file)
    backend = BackendClient(settings.backend_url)
    mcp = FastMCP(
        "sim-gateway",
        instructions=INSTRUCTIONS,
        auth=ParticipantTokenVerifier(participants),
    )
    mcp.add_middleware(CallLog(settings.call_log_file))
    mcp.add_middleware(ParticipantSchemas())
    for tool in dataspace_tools(backend):
        mcp.add_tool(tool)

    @mcp.custom_route("/health", methods=["GET"])
    async def health(request: Request) -> JSONResponse:
        body: dict[str, object] = {"participants": len(participants)}
        try:
            await backend.check()
            body["backend"] = "ok"
        except httpx.HTTPError as err:
            body["backend"] = f"unreachable: {err or type(err).__name__}"
        ok = body["backend"] == "ok"
        body["status"] = "ok" if ok else "degraded"
        return JSONResponse(body, status_code=200 if ok else 503)

    return mcp
