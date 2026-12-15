"""The agent's run: a loop of model calls and tool calls toward the participant's mission.

One run at a time, kept in memory. Pause takes effect before the next model call. Stop
cancels the loop, including a model call in flight, since a run has no budget.
"""

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from .backend import BackendClient
from .llm import LLMClient, LLMError
from .tools import Finish, ToolContext, browsing_tools

log = logging.getLogger(__name__)

ACTIVE = {"running", "pausing", "paused"}

SYSTEM_PROMPT = """\
You are the software agent of {name}, participant {id} in a dataspace. \
You act on its behalf, and you see the dataspace as it does.

Pursue the mission you are given with your tools. Nobody answers questions while you work, \
so decide for yourself and keep going. When the mission is done, or you conclude it cannot \
be done, call finish with your answer."""

NUDGE = (
    "Nobody reads this until you finish. Continue with your tools, or call finish with your answer."
)


class RunConflict(Exception):
    """The request does not fit the run's state, such as starting while one is active."""


@dataclass(frozen=True)
class Agent:
    dataspace_id: str
    participant_id: str
    name: str
    mission: str


def _short(text: str | None, limit: int = 300) -> str:
    """One line of at most `limit` characters, for the log."""
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Run:
    def __init__(self, agent: Agent, llm: LLMClient, backend: BackendClient) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.agent = agent
        self.status = "running"
        self.steps = 0
        self.started_at = _now()
        self.ended_at: str | None = None
        self.answer: str | None = None
        self.error: str | None = None
        self.stop_reason: str | None = None
        self._llm = llm
        self._tools = browsing_tools(ToolContext(backend, agent.dataspace_id, agent.participant_id))
        self._tools.register(Finish())
        self._resume = asyncio.Event()
        self._resume.set()
        self._task: asyncio.Task[None] | None = None

    @property
    def active(self) -> bool:
        return self.status in ACTIVE

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop(), name=f"run-{self.id}")

    def pause(self) -> None:
        if self.status != "running":
            raise RunConflict(f"Only a running run can pause; this one is {self.status}.")
        self.status = "pausing"
        self._resume.clear()

    def resume(self) -> None:
        if self.status not in ("pausing", "paused"):
            raise RunConflict(f"Only a paused run can resume; this one is {self.status}.")
        self.status = "running"
        self._resume.set()
        log.info("run %s resumed", self.id)

    async def stop(self, reason: str) -> None:
        if not self.active:
            raise RunConflict(f"The run has already ended: it is {self.status}.")
        self._end("stopped", stop_reason=reason)
        if self._task is not None:
            self._task.cancel()
            await asyncio.wait([self._task])

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "status": self.status,
            "dataspaceId": self.agent.dataspace_id,
            "participant": {"id": self.agent.participant_id, "name": self.agent.name},
            "mission": self.agent.mission,
            "steps": self.steps,
            "startedAt": self.started_at,
            "endedAt": self.ended_at,
            "answer": self.answer,
            "error": self.error,
            "stopReason": self.stop_reason,
        }

    def _end(self, status: str, **fields: str) -> None:
        self.status = status
        self.ended_at = _now()
        for key, value in fields.items():
            setattr(self, key, value)
        self._resume.set()
        details = "".join(f", {k}: {_short(v)}" for k, v in fields.items())
        log.info("run %s %s%s", self.id, status, details)

    async def _loop(self) -> None:
        agent = self.agent
        log.info("run %s started: %s in %s", self.id, agent.participant_id, agent.dataspace_id)
        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": SYSTEM_PROMPT.format(name=agent.name, id=agent.participant_id),
            },
            {"role": "user", "content": agent.mission},
        ]
        try:
            while True:
                await self._gate()
                self.steps += 1
                reply = await self._llm.chat(messages, tools=await self._tools.definitions())
                messages.append(reply.model_dump(exclude_none=True))
                if reply.content:
                    log.info("run %s step %d says: %s", self.id, self.steps, _short(reply.content))
                if not reply.tool_calls:
                    messages.append({"role": "user", "content": NUDGE})
                    continue
                for call in reply.tool_calls:
                    name, arguments = call.function.name, call.function.arguments
                    result = await self._tools.call(name, arguments)
                    log.info(
                        "run %s step %d: %s(%s)%s",
                        self.id,
                        self.steps,
                        name,
                        _short(arguments),
                        f" -> {result['error']}" if "error" in result else "",
                    )
                    if name == Finish.name and "answer" in result:
                        self._end("finished", answer=result["answer"])
                        return
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.id,
                            "content": json.dumps(result, ensure_ascii=False),
                        }
                    )
        except asyncio.CancelledError:
            if self.active:
                self._end("stopped", stop_reason="cancelled")
            raise
        except LLMError as err:
            self._end("failed", error=str(err))
        except Exception as err:
            log.exception("run %s failed", self.id)
            self._end("failed", error=f"{type(err).__name__}: {err}")

    async def _gate(self) -> None:
        """Wait here while paused: pausing only takes effect between steps."""
        if self._resume.is_set():
            return
        self.status = "paused"
        log.info("run %s paused after step %d", self.id, self.steps)
        await self._resume.wait()


class Runner:
    """Holds the one run, active or the last one that ended."""

    def __init__(self, llm: LLMClient, backend: BackendClient) -> None:
        self.llm = llm
        self.backend = backend
        self.run: Run | None = None
        self._starting = asyncio.Lock()

    async def start(self, agent: Agent) -> Run:
        async with self._starting:
            if self.run and self.run.active:
                raise RunConflict(f"Run {self.run.id} is {self.run.status}; stop it first.")
            self.run = Run(agent, self.llm, self.backend)
            self.run.start()
            return self.run

    async def shutdown(self) -> None:
        if self.run and self.run.active:
            await self.run.stop("sim-agent shut down")
