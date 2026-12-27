"""Who may use the gateway: a token per participant, and that participant's STH account.

The participants file is the gateway's only secret. It holds the SHA-256 of each gateway
token, never the token itself, and the participant's Semantic Treehouse token, which only
the gateway sends, and only to STH. Nothing serves this file, so an agent cannot read it.
"""

import hashlib
import json
import logging
from dataclasses import dataclass
from pathlib import Path

from fastmcp.exceptions import ToolError
from fastmcp.server.auth import TokenVerifier
from fastmcp.server.auth.auth import AccessToken
from fastmcp.server.dependencies import get_access_token

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Participant:
    dataspace_id: str
    participant_id: str
    sth_account: str | None = None
    # Never put this in a response or a log line.
    sth_token: str | None = None
    # May use the planner's pipeline tools (`pipeline.py`).
    pipeline: bool = False

    @property
    def has_sth(self) -> bool:
        return bool(self.sth_token)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Participants:
    """The participants file, read again whenever it changes, so adding one needs no restart."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._mtime: float | None = None
        self._missing = False
        self._by_hash: dict[str, Participant] = {}

    def __len__(self) -> int:
        self._reload_if_changed()
        return len(self._by_hash)

    def all(self) -> list[Participant]:
        self._reload_if_changed()
        return list(self._by_hash.values())

    def by_token(self, token: str) -> Participant | None:
        self._reload_if_changed()
        return self._by_hash.get(token_hash(token))

    def _reload_if_changed(self) -> None:
        try:
            mtime = self.path.stat().st_mtime
        except FileNotFoundError:
            if not self._missing:
                log.warning("No participants file at %s: every token is refused.", self.path)
            self._missing, self._mtime, self._by_hash = True, None, {}
            return
        self._missing = False
        if mtime == self._mtime:
            return
        try:
            self._by_hash = _parse(json.loads(self.path.read_text()))
        except (OSError, ValueError, KeyError, TypeError) as err:
            # Keep the participants we had rather than lock every agent out over a typo.
            log.error("Cannot read %s, keeping the previous participants: %s", self.path, err)
            return
        self._mtime = mtime
        log.info("Loaded %d participant(s) from %s.", len(self._by_hash), self.path)


def _parse(data: dict) -> dict[str, Participant]:
    out: dict[str, Participant] = {}
    for entry in data["participants"]:
        sth = entry.get("sth") or {}
        out[str(entry["tokenSha256"]).lower()] = Participant(
            dataspace_id=str(entry["dataspaceId"]),
            participant_id=str(entry["participantId"]),
            sth_account=sth.get("account") or None,
            sth_token=sth.get("token") or None,
            pipeline=entry.get("pipeline") is True,
        )
    return out


class ParticipantTokenVerifier(TokenVerifier):
    """Accepts a bearer token only if it belongs to a participant in the participants file."""

    def __init__(self, participants: Participants) -> None:
        super().__init__()
        self.participants = participants

    async def verify_token(self, token: str) -> AccessToken | None:
        participant = self.participants.by_token(token)
        if participant is None:
            return None
        return AccessToken(
            token=token,
            client_id=participant.participant_id,
            scopes=[],
            claims={"participant": participant},
        )


def current_participant() -> Participant:
    """The participant the current request's token belongs to."""
    access = get_access_token()
    participant = access.claims.get("participant") if access else None
    if not isinstance(participant, Participant):
        raise ToolError("This request carries no participant token.")
    return participant
