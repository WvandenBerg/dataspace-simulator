"""sim-agent: runs a dataspace participant with an LLM."""


def main() -> None:
    import logging

    import uvicorn

    from .config import Settings

    logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings.from_env()
    uvicorn.run("sim_agent.app:app", host=settings.host, port=settings.port)
