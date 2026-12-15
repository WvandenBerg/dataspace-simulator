"""Settings from the environment. The LLM settings are described in `.env.example`."""

import os
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

DEFAULT_LLM_BASE_URL = "http://host.docker.internal:11434/v1"
DEFAULT_LLM_MODEL = "qwen3.8:27b"
DEFAULT_BACKEND_URL = "http://localhost:4001"

# A local model can need minutes for one long answer; a health check should not wait for that.
LLM_TIMEOUT_S = 300.0
CHECK_TIMEOUT_S = 5.0


@dataclass(frozen=True)
class Settings:
    llm_base_url: str
    llm_model: str
    llm_api_key_header: str
    # Never put this in a response or a log line.
    llm_api_key: str
    backend_url: str
    host: str
    port: int

    @classmethod
    def from_env(cls) -> "Settings":
        def env(name: str, default: str = "") -> str:
            return os.environ.get(name, "").strip() or default

        return cls(
            llm_base_url=env("AGENT_LLM_BASE_URL", DEFAULT_LLM_BASE_URL).rstrip("/"),
            llm_model=env("AGENT_LLM_MODEL", DEFAULT_LLM_MODEL),
            llm_api_key_header=env("AGENT_LLM_API_KEY_HEADER"),
            llm_api_key=env("AGENT_LLM_API_KEY"),
            backend_url=env("BACKEND_URL", DEFAULT_BACKEND_URL).rstrip("/"),
            host=env("AGENT_HOST", "127.0.0.1"),
            port=int(env("AGENT_PORT", "8000")),
        )


def display_url(url: str) -> str:
    """The URL without any credentials written into it, safe to report."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return urlunsplit((parts.scheme, host, parts.path, "", ""))
