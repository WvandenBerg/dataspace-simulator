"""The agent service's HTTP API."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .backend import BackendClient, BackendError
from .config import Settings
from .llm import LLMClient, LLMError
from .runner import Agent, RunConflict, Runner


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings.from_env()
    app.state.llm = LLMClient(settings)
    app.state.backend = BackendClient(settings.backend_url)
    app.state.runner = Runner(app.state.llm, app.state.backend)
    yield
    await app.state.runner.shutdown()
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


class StartRequest(BaseModel):
    dataspaceId: str


class StopRequest(BaseModel):
    dataspaceId: str | None = None
    reason: str | None = None


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": message})


def _run_response(status: int = 200, **extra: object) -> JSONResponse:
    run = app.state.runner.run
    return JSONResponse(
        status_code=status, content={"run": run.to_dict() if run else None, **extra}
    )


@app.get("/run")
async def get_run() -> JSONResponse:
    """The active run, or the last one that ended. null before the first."""
    return _run_response()


@app.post("/run")
async def start_run(body: StartRequest) -> JSONResponse:
    """Start the dataspace's agent on its mission."""
    runner: Runner = app.state.runner
    if runner.run and runner.run.active:
        return _error(409, f"Run {runner.run.id} is {runner.run.status}; stop it first.")

    # The backend answers its health check while startup reindexing still runs, which
    # only slows the tools down; a backend that does not answer at all would fail them.
    try:
        await runner.backend.check()
        spaces = await runner.backend.dataspaces()
    except (httpx.HTTPError, BackendError) as err:
        return _error(503, f"sim-backend is not answering yet: {err or type(err).__name__}")
    try:
        await runner.llm.check()
    except LLMError as err:
        return _error(503, str(err))

    space = next((s for s in spaces if s.get("id") == body.dataspaceId), None)
    if space is None:
        return _error(404, f"No dataspace {body.dataspaceId!r}.")
    agent = space.get("agent")
    if not agent:
        return _error(409, f"Dataspace {body.dataspaceId!r} has no agent participant.")

    try:
        await runner.start(
            Agent(
                dataspace_id=body.dataspaceId,
                participant_id=agent["participantId"],
                name=agent.get("name") or agent["participantId"],
                mission=agent["mission"],
            )
        )
    except RunConflict as err:
        return _error(409, str(err))
    return _run_response(201)


@app.post("/run/pause")
async def pause_run() -> JSONResponse:
    """Pause before the next model call. The status is pausing until then."""
    run = app.state.runner.run
    if run is None:
        return _error(409, "There is no run.")
    try:
        run.pause()
    except RunConflict as err:
        return _error(409, str(err))
    return _run_response()


@app.post("/run/resume")
async def resume_run() -> JSONResponse:
    run = app.state.runner.run
    if run is None:
        return _error(409, "There is no run.")
    try:
        run.resume()
    except RunConflict as err:
        return _error(409, str(err))
    return _run_response()


@app.post("/run/stop")
async def stop_run(body: StopRequest | None = None) -> JSONResponse:
    """End the active run, interrupting a model call in flight.

    With a dataspaceId, only a run in that dataspace stops: sim-backend calls this before
    it deletes or resets a dataspace. `stopped` says whether a run ended.
    """
    body = body or StopRequest()
    run = app.state.runner.run
    if run is None or not run.active or body.dataspaceId not in (None, run.agent.dataspace_id):
        return _run_response(stopped=False)
    try:
        await run.stop(body.reason or "stopped by the user")
    except RunConflict:
        return _run_response(stopped=False)
    return _run_response(stopped=True)
