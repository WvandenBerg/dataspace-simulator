"""Events the gateway offers over the MCP Events extension (SEP-3415), so an agent client can
wake its agent when something happens instead of polling on a timer.

- `sth_issue_created`: an issue was opened in Semantic Treehouse that the participant's own
  STH account can see, by someone else.
- `sth_issue_commented`: someone else commented on such an issue.

STH pushes nothing, so each subscriber's stream reads STH's issues as that participant every
`GATEWAY_EVENTS_POLL_S` seconds: newest first by creation for issues, by latest comment for
comments. The cursor is the newest creation time seen, with the ids created at that moment; it
is built from STH's data alone, so a client that resumes after a gateway restart misses nothing
and repeats nothing.

An event carries only where to look, never the text: the agent reads the issue with
`sth_get_issue` and decides itself whether it is real and what to do.
"""

import json
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError
from fastmcp_events import Event, EventBatch, EventPoll, EventsExtension
from mcp.shared.exceptions import MCPError
from pydantic import BaseModel

from .participants import Participant, current_participant

log = logging.getLogger(__name__)

ISSUE_CREATED = "sth_issue_created"
ISSUE_COMMENTED = "sth_issue_commented"
EVENTS = (ISSUE_CREATED, ISSUE_COMMENTED)
# The Events extension's "forbidden" error: it ends a subscriber's stream instead of retrying.
FORBIDDEN = -32024
# Pages of STH's issues read per poll; more new issues or commented issues than this between
# two polls are reported only up to here.
MAX_PAGES = 5


class IssueCreated(BaseModel):
    """An issue was opened in Semantic Treehouse, by another account, that your participant's
    account can see. Only its id and number are given: read it with sth_get_issue (id) to see
    what it is, and decide whether and how to respond, e.g. with sth_add_issue_comment.
    """

    issue_id: str
    number: int | None = None


class IssueCommented(BaseModel):
    """Another account commented on an issue in Semantic Treehouse that your participant's
    account can see. Only the ids and the issue's number are given: read the issue and its
    comments with sth_get_issue (id), and decide whether and how to respond. Reply only when
    you have something to add, not to every comment.
    """

    issue_id: str
    number: int | None = None
    comment_id: str


Stamped = tuple[datetime, str]


@dataclass
class _Cursor:
    after: datetime | None
    seen: frozenset[str]

    @classmethod
    def parse(cls, text: str) -> "_Cursor":
        data = json.loads(text)
        after = data.get("after")
        return cls(datetime.fromisoformat(after) if after else None, frozenset(data["seen"]))

    def dump(self) -> str:
        after = self.after.isoformat() if self.after else None
        return json.dumps({"after": after, "seen": sorted(self.seen)})

    def is_new(self, at: datetime, item_id: str) -> bool:
        if self.after is None:
            return True
        return at > self.after or (at == self.after and item_id not in self.seen)

    def advanced(self, items: list[Stamped]) -> "_Cursor":
        if not items:
            return self
        newest = max(at for at, _ in items)
        if self.after is not None and newest < self.after:
            return self
        at_newest = {item_id for at, item_id in items if at == newest}
        if newest == self.after:
            at_newest |= self.seen
        return _Cursor(newest, frozenset(at_newest))


def issue_events(sth_url: str, poll_s: float) -> EventsExtension:
    events = EventsExtension(poll_interval_ms=round(poll_s * 1000))
    events.event(ISSUE_CREATED)(IssueCreated)
    events.event(ISSUE_COMMENTED)(IssueCommented)

    @events.reader(IssueCreated)
    async def read_issues(poll: EventPoll) -> EventBatch:
        participant = _subscriber()
        cursor = _Cursor.parse(poll.cursor) if poll.cursor else None
        async with _sth(sth_url, participant) as sth:
            issues = await _newest_issues(sth, "createdAt", _created, cursor)
        stamped = [(_created(issue), issue) for issue in issues]
        if cursor is None:
            # A new subscription starts from now.
            start = _Cursor(None, frozenset()).advanced([(at, i["id"]) for at, i in stamped])
            return EventBatch(cursor=start.dump())
        new = sorted(
            ((at, issue) for at, issue in stamped if cursor.is_new(at, issue["id"])),
            key=lambda item: item[0],
        )
        # Its own issues advance the cursor but wake nobody.
        others = [(at, issue) for at, issue in new if not _by(issue, participant)]
        _log_delivery(ISSUE_CREATED, len(others), participant)
        return EventBatch(
            events=[
                Event(
                    data={"issue_id": issue["id"], "number": issue.get("humanId")},
                    event_id=issue["id"],
                    timestamp=at,
                )
                for at, issue in others
            ],
            cursor=cursor.advanced([(at, issue["id"]) for at, issue in new]).dump(),
        )

    @events.reader(IssueCommented)
    async def read_comments(poll: EventPoll) -> EventBatch:
        participant = _subscriber()
        cursor = _Cursor.parse(poll.cursor) if poll.cursor else None
        async with _sth(sth_url, participant) as sth:
            issues = await _newest_issues(sth, "lastComment", _last_comment, cursor)
            comments = [
                (_created(comment), comment, issue)
                for issue in issues
                for comment in issue.get("commentPosts") or []
            ]
            if cursor is None:
                start = _Cursor(None, frozenset()).advanced(
                    [(at, c["id"]) for at, c, _ in comments]
                )
                return EventBatch(cursor=start.dump())
            new = sorted(
                ((at, c, issue) for at, c, issue in comments if cursor.is_new(at, c["id"])),
                key=lambda item: item[0],
            )
            # The listed comments name no author; the issue itself does.
            authors: dict[str, str | None] = {}
            for issue_id in {issue["id"] for _, _, issue in new}:
                full = await _call(sth, "get_issue", {"id": issue_id})
                for comment in full["data"].get("commentPosts") or []:
                    authors[comment["id"]] = (comment.get("submitter") or {}).get("id")
        # Its own comments advance the cursor but wake nobody.
        others = [
            (at, c, issue)
            for at, c, issue in new
            if authors.get(c["id"]) != participant.sth_account
        ]
        _log_delivery(ISSUE_COMMENTED, len(others), participant)
        return EventBatch(
            events=[
                Event(
                    data={
                        "issue_id": issue["id"],
                        "number": issue.get("humanId"),
                        "comment_id": comment["id"],
                    },
                    event_id=comment["id"],
                    timestamp=at,
                )
                for at, comment, issue in others
            ],
            cursor=cursor.advanced([(at, c["id"]) for at, c, _ in new]).dump(),
        )

    return events


def _subscriber() -> Participant:
    try:
        participant = current_participant()
    except ToolError as err:
        raise MCPError(FORBIDDEN, "This request carries no participant token.") from err
    if not participant.has_sth:
        raise MCPError(FORBIDDEN, "Your participant has no Semantic Treehouse account.")
    return participant


def _log_delivery(event: str, count: int, participant: Participant) -> None:
    if count:
        log.info("%s: %d new for %s.", event, count, participant.participant_id)


def _created(item: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(item["createdAt"])


def _last_comment(issue: dict[str, Any]) -> datetime | None:
    return max((_created(c) for c in issue.get("commentPosts") or []), default=None)


def _by(item: dict[str, Any], participant: Participant) -> bool:
    return (item.get("submitter") or {}).get("id") == participant.sth_account


@asynccontextmanager
async def _sth(sth_url: str, participant: Participant) -> AsyncIterator[Client]:
    transport = StreamableHttpTransport(
        sth_url, headers={"Authorization": f"Bearer {participant.sth_token}"}
    )
    async with Client(transport, mode="legacy") as sth:
        yield sth


async def _call(sth: Client, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    result = await sth.call_tool(tool, arguments, raise_on_error=False)
    text = " ".join(getattr(block, "text", "") or "" for block in result.content)
    if result.is_error:
        raise RuntimeError(f"STH {tool} failed: {text[:300]}")
    return json.loads(text)


async def _newest_issues(
    sth: Client,
    order_by: str,
    time_of: Callable[[dict[str, Any]], datetime | None],
    cursor: _Cursor | None,
) -> list[dict[str, Any]]:
    """STH's issues the participant can see, newest first by `order_by`, down to the cursor's
    time. `time_of` gives an issue's time in that order; issues without one sort last."""
    out: list[dict[str, Any]] = []
    for page in range(MAX_PAGES):
        body = await _call(
            sth,
            "list_issues",
            {"filter": "all", "orderBy": order_by, "orderDir": "DESC", "page": page},
        )
        batch = body["data"]
        out += batch
        reached = cursor is None or any(
            (at := time_of(issue)) is None or (cursor.after is not None and at < cursor.after)
            for issue in batch
        )
        if reached or (page + 1) * body["pageSize"] >= body["numResults"]:
            break
    return out
