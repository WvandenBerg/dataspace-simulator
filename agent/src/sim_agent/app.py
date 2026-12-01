"""The agent service's HTTP API."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from .backend import BackendClient
from .config import Settings
from .llm import LLMClient, LLMError


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings.from_env()
    app.state.llm = LLMClient(settings)
    app.state.backend = BackendClient(settings)
    yield
    await app.state.llm.close()
    await app.state.backend.close()


app = FastAPI(title="sim-agent", lifespan=lifespan)


@app.get("/health")
async def health() -> JSONResponse:
    llm: LLMClient = app.state.llm
    backend: BackendClient = app.state.backend

    llm_error = None
    try:
        await llm.check()
    except LLMError as err:
        llm_error = str(err)

    backend_error = None
    try:
        await backend.check()
    except httpx.HTTPError as err:
        detail = str(err) or type(err).__name__
        backend_error = f"sim-backend at {backend.base_url} failed its health check: {detail}"

    ok = llm_error is None and backend_error is None
    return JSONResponse(
        status_code=200 if ok else 503,
        content={
            "status": "ok" if ok else "unavailable",
            "llm": {
                "ok": llm_error is None,
                "baseUrl": llm.base_url,
                "model": llm.model,
                "error": llm_error,
            },
            "backend": {
                "ok": backend_error is None,
                "url": backend.base_url,
                "error": backend_error,
            },
        },
    )
