"""sim-agent: runs a dataspace participant with an LLM."""


def main() -> None:
    import uvicorn

    from .config import Settings

    settings = Settings.from_env()
    uvicorn.run("sim_agent.app:app", host=settings.host, port=settings.port)
