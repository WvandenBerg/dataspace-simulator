"""Gateway settings from the environment, described in `DOCUMENTATION.md`."""

import os
from dataclasses import dataclass
from pathlib import Path

from ..config import DEFAULT_BACKEND_URL


@dataclass(frozen=True)
class GatewaySettings:
    backend_url: str
    participants_file: Path
    call_log_file: Path
    host: str
    port: int

    @classmethod
    def from_env(cls) -> "GatewaySettings":
        def env(name: str, default: str = "") -> str:
            return os.environ.get(name, "").strip() or default

        return cls(
            backend_url=env("BACKEND_URL", DEFAULT_BACKEND_URL).rstrip("/"),
            participants_file=Path(
                env("GATEWAY_PARTICIPANTS_FILE", "../secrets/gateway-participants.json")
            ),
            call_log_file=Path(env("GATEWAY_CALL_LOG", "gateway-calls.jsonl")),
            host=env("GATEWAY_HOST", "127.0.0.1"),
            port=int(env("GATEWAY_PORT", "8000")),
        )
