"""Events the gateway offers over the MCP Events extension (SEP-3415), so an agent client can
wake its agent when something happens instead of polling on a timer.

`sth_issue_created`: an issue was opened in Semantic Treehouse that the participant's own STH
account can see, by someone else. STH pushes nothing, so each subscriber's stream reads STH's
newest issues as that participant every `GATEWAY_EVENTS_POLL_S` seconds. The cursor is the
newest creation time seen, with the ids created at that moment; it is built from STH's data
alone, so a client that resumes after a gateway restart misses nothing and repeats nothing.

An event carries only where to look, never the issue's text: the agent reads the issue with
`sth_get_issue` and decides itself whether it is real and what to do.
"""

import json
import logging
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
# The Events extension's "forbidden" error: it ends a subscriber's stream instead of retrying.
FORBIDDEN = -32024
# Pages of STH's newest issues read per poll; more new issues than this between two polls
# are reported only up to here.
MAX_PAGES = 5


class IssueCreated(BaseModel):
    """An issue was opened in Semantic Treehouse, by another account, that your participant's
    account can see. Only its id and number are given: read it with sth_get_issue (issue_id)
    to see what it is, and decide whether and how to respond, e.g. with sth_add_issue_comment.
    """

    issue_id: str
    number: int | None = None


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

    def is_new(self, created: datetime, issue_id: str) -> bool:
        if self.after is None:
            return True
        return created > self.after or (created == self.after and issue_id not in self.seen)

    def advanced(self, issues: list[tuple[datetime, dict[str, Any]]]) -> "_Cursor":
        if not issues:
            return self
        newest = max(created for created, _ in issues)
        if self.after is not None and newest < self.after:
            return self
        at_newest = {issue["id"] for created, issue in issues if created == newest}
        if newest == self.after:
            at_newest |= self.seen
        return _Cursor(newest, frozenset(at_newest))


def issue_events(sth_url: str, poll_s: float) -> EventsExtension:
    events = EventsExtension(poll_interval_ms=round(poll_s * 1000))
    events.event(ISSUE_CREATED)(IssueCreated)

    @events.reader(IssueCreated)
    async def read_issues(poll: EventPoll) -> EventBatch:
        participant = _subscriber()
        cursor = _Cursor.parse(poll.cursor) if poll.cursor else None
        issues = await _newest_issues(sth_url, participant, cursor)
        if cursor is None:
            # A new subscription starts from now.
            return EventBatch(cursor=_Cursor(None, frozenset()).advanced(issues).dump())
        new = sorted(
            ((created, issue) for created, issue in issues if cursor.is_new(created, issue["id"])),
            key=lambda item: item[0],
        )
        # Its own issues advance the cursor but wake nobody.
        others = [
            (created, issue)
            for created, issue in new
            if (issue.get("submitter") or {}).get("id") != participant.sth_account
        ]
        if others:
            log.info(
                "%s: %d new STH issue(s) for %s.",
                ISSUE_CREATED,
                len(others),
                participant.participant_id,
            )
        return EventBatch(
            events=[
                Event(
                    data={"issue_id": issue["id"], "number": issue.get("humanId")},
                    event_id=issue["id"],
                    timestamp=created,
                )
                for created, issue in others
            ],
            cursor=cursor.advanced(new).dump(),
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


async def _newest_issues(
    sth_url: str, participant: Participant, cursor: "_Cursor | None"
) -> list[tuple[datetime, dict[str, Any]]]:
    """STH's issues the participant can see, newest first, down to the cursor's time."""
    transport = StreamableHttpTransport(
        sth_url, headers={"Authorization": f"Bearer {participant.sth_token}"}
    )
    out: list[tuple[datetime, dict[str, Any]]] = []
    async with Client(transport, mode="legacy") as sth:
        for page in range(MAX_PAGES):
            result = await sth.call_tool(
                "list_issues",
                {"filter": "all", "orderBy": "createdAt", "orderDir": "DESC", "page": page},
                raise_on_error=False,
            )
            text = " ".join(getattr(block, "text", "") or "" for block in result.content)
            if result.is_error:
                raise RuntimeError(f"STH list_issues failed: {text[:300]}")
            body = json.loads(text)
            batch = [(datetime.fromisoformat(issue["createdAt"]), issue) for issue in body["data"]]
            out += batch
            reached = cursor is None or any(
                cursor.after is not None and created < cursor.after for created, _ in batch
            )
            if reached or (page + 1) * body["pageSize"] >= body["numResults"]:
                break
    return out
