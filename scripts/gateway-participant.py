#!/usr/bin/env python3
"""Give a participant access to sim-gateway and, optionally, its own Semantic Treehouse account.

    python3 scripts/gateway-participant.py --participant fuse4ccam-mwxb5q95::tno --sth

- Writes a new gateway token to ~/.secrets/participant-<id>-token, for the agent client
  (OpenCode reads it with {file:...}). Running again replaces the participant's token.
- Records the participant in secrets/gateway-participants.json, with only the token's SHA-256.
  sim-gateway reads that file again when it changes; no restart needed.
- With --sth: creates the STH account agent-<id> in a *local dev* STH database, if it does not
  exist, and a new STH token for it, which only the gateway holds. Earlier tokens this script
  made for the account are revoked.
- With --sth-maintainer-of <project slug>: also makes the account a maintainer of that STH
  project, so the agent may create specifications, code list entries and mappings in it.
- With --pipeline: lets the participant use the planner's pipeline tools (translate and match
  other participants' released orders). Give it only to the planner.

Only the standard library; STH is reached through `docker exec` into its MariaDB container.
"""

import argparse
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import urllib.request
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STH_TOKEN_NAME = "sim-gateway"


def main() -> None:
    args = parse_args()
    dataspace_id, name = find_participant(args)
    slug = re.sub(r"[^a-z0-9]+", "-", args.participant.lower()).strip("-")

    token = secrets.token_urlsafe(32)
    token_file = args.token_dir.expanduser() / f"participant-{slug}-token"

    entry: dict = {
        "dataspaceId": dataspace_id,
        "participantId": args.participant,
        "tokenSha256": hashlib.sha256(token.encode()).hexdigest(),
    }
    if args.sth:
        account = f"agent-{slug}"
        entry["sth"] = {"account": account, "token": sth_token(args, account, name)}
    if args.pipeline:
        entry["pipeline"] = True

    # Only once every step has succeeded, so a failure leaves a working token in place.
    save_entry(args.file, entry)
    write_secret(token_file, token)
    print(f"Gateway token for {args.participant} ({name}): {token_file}")
    if args.sth:
        print(f"STH account: {entry['sth']['account']}")
    if args.pipeline:
        print("May use the pipeline tools.")
    print(f"Participants file: {args.file}")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--participant", required=True, help="the participant's node id")
    p.add_argument(
        "--dataspace", help="its dataspace id; by default looked up in sim-backend"
    )
    p.add_argument("--sth", action="store_true", help="also give it an STH account and token")
    p.add_argument(
        "--sth-expires-days",
        type=int,
        help="let the STH token expire after this many days (default: never)",
    )
    p.add_argument(
        "--sth-maintainer-of",
        metavar="PROJECT_SLUG",
        help="make the STH account a maintainer of this STH project",
    )
    p.add_argument(
        "--sth-db-container",
        help="STH's MariaDB container (default: found by its compose project semantic-treehouse)",
    )
    p.add_argument(
        "--pipeline",
        action="store_true",
        help="let it use the planner's pipeline tools (translate and match released orders)",
    )
    p.add_argument("--backend", default="http://localhost:4001", help="sim-backend's URL")
    p.add_argument("--token-dir", type=Path, default=Path("~/.secrets"))
    p.add_argument(
        "--file", type=Path, default=REPO / "secrets" / "gateway-participants.json"
    )
    args = p.parse_args()
    if args.sth_maintainer_of and not args.sth:
        p.error("--sth-maintainer-of needs --sth")
    return args


def find_participant(args: argparse.Namespace) -> tuple[str, str]:
    """The participant's dataspace and name, from sim-backend; fails if it does not exist."""
    try:
        with urllib.request.urlopen(f"{args.backend}/api/nodes", timeout=10) as response:
            nodes = json.load(response)
    except OSError as err:
        if args.dataspace:
            print(f"warning: cannot check the participant in sim-backend: {err}", file=sys.stderr)
            return args.dataspace, args.participant
        sys.exit(f"Cannot reach sim-backend at {args.backend} ({err}); pass --dataspace.")
    for node in nodes:
        if node.get("node_id") == args.participant:
            dataspace = (node.get("metadata") or {}).get("dataspaceId") or "demo"
            if args.dataspace and args.dataspace != dataspace:
                sys.exit(f"{args.participant} is in dataspace {dataspace}, not {args.dataspace}.")
            return dataspace, node.get("name") or args.participant
    sys.exit(f"sim-backend has no participant {args.participant!r}.")


def sth_token(args: argparse.Namespace, account: str, display_name: str) -> str:
    raw = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw.encode()).hexdigest()
    expires = (
        f"NOW() + INTERVAL {int(args.sth_expires_days)} DAY"
        if args.sth_expires_days
        else "NULL"
    )
    a, n = sql_string(account), sql_string(display_name)
    # account and its default notification config refer to each other, hence the FK checks.
    sql = f"""
SET FOREIGN_KEY_CHECKS = 0;
START TRANSACTION;
INSERT IGNORE INTO account (id, username, displayName, defaultNotificationConfigId, updatedAt)
  VALUES ({a}, {a}, {n}, {sql_string(account + "_config")}, NOW());
INSERT IGNORE INTO notificationChannel (id, accountId, type, email, updatedAt)
  VALUES ({sql_string(account + "_channel")}, {a}, 'email',
          {sql_string(account + "@agents.invalid")}, NOW());
INSERT IGNORE INTO notificationConfig (id, channelId, digest, accountId, level, updatedAt)
  VALUES ({sql_string(account + "_config")}, {sql_string(account + "_channel")}, 'never', {a},
          'none', NOW());
INSERT IGNORE INTO allowedRole (accountId, roleId) VALUES ({a}, 'User');
DELETE FROM oAuthToken WHERE accountId = {a} AND name = {sql_string(STH_TOKEN_NAME)};
INSERT INTO oAuthToken (id, name, tokenHash, accountId, createdAt, expiresAt)
  VALUES ({sql_string(f"OAuthToken_{uuid.uuid4()}")}, {sql_string(STH_TOKEN_NAME)},
          {sql_string(token_hash)}, {a}, NOW(), {expires});
{maintainer_sql(account, args.sth_maintainer_of) if args.sth_maintainer_of else ""}
COMMIT;
SET FOREIGN_KEY_CHECKS = 1;
"""
    container = args.sth_db_container or find_sth_db()
    # The credentials stay inside the container: its own environment supplies them.
    run = subprocess.run(
        [
            "docker", "exec", "-i", container, "sh", "-c",
            'mariadb -u"$MARIADB_USER" -p"$MARIADB_PASSWORD" "$MARIADB_DATABASE"',
        ],
        input=sql, text=True, capture_output=True,
    )  # fmt: skip
    if run.returncode != 0:
        sys.exit(f"Creating the STH account failed in {container}:\n{run.stderr.strip()}")
    if args.sth_maintainer_of and "maintainer-of-project" not in run.stdout:
        sys.exit(f"STH has no project with slug {args.sth_maintainer_of!r}.")
    return raw


def maintainer_sql(account: str, project_slug: str) -> str:
    """A maintainer membership of the project, once; prints a marker if the project exists."""
    a, membership = sql_string(account), sql_string(f"ProjectMembership_{account}_{project_slug}")
    return f"""
INSERT IGNORE INTO projectMembership (id, accountId, projectId, addedAt, updatedAt)
  SELECT {membership}, {a}, id, NOW(), NOW() FROM project WHERE slug = {sql_string(project_slug)};
INSERT IGNORE INTO projectMembership_role (projectMembershipId, roleId)
  SELECT id, 'Beheerder' FROM projectMembership WHERE id = {membership};
SELECT 'maintainer-of-project' FROM projectMembership WHERE id = {membership};
"""


def find_sth_db() -> str:
    run = subprocess.run(
        [
            "docker", "ps", "--filter", "label=com.docker.compose.project=semantic-treehouse",
            "--format", "{{.Names}} {{.Image}}",
        ],
        text=True, capture_output=True,
    )  # fmt: skip
    found = [line.split()[0] for line in run.stdout.splitlines() if "mariadb" in line]
    if len(found) != 1:
        sys.exit(
            "Cannot tell which container is STH's database "
            f"(found: {', '.join(found) or 'none'}); pass --sth-db-container."
        )
    return found[0]


def sql_string(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "''") + "'"


def write_secret(path: Path, value: str) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as out:
        out.write(value)
    tmp.replace(path)


def save_entry(path: Path, entry: dict) -> None:
    data = json.loads(path.read_text()) if path.exists() else {"participants": []}
    key = (entry["dataspaceId"], entry["participantId"])
    others = []
    for p in data["participants"]:
        if (p["dataspaceId"], p["participantId"]) != key:
            others.append(p)
        else:
            # A new gateway token alone keeps the STH account and the pipeline.
            if "sth" in p and "sth" not in entry:
                entry["sth"] = p["sth"]
            if p.get("pipeline") and "pipeline" not in entry:
                entry["pipeline"] = True
    data["participants"] = [*others, entry]
    write_secret(path, json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
