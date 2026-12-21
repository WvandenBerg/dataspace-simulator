"""sim-gateway: serves the dataspace and Semantic Treehouse to agents over MCP."""


def main() -> None:
    import logging

    import uvicorn

    from .config import GatewaySettings
    from .server import build

    logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = GatewaySettings.from_env()
    app = build(settings).http_app(path="/mcp")
    uvicorn.run(app, host=settings.host, port=settings.port)
