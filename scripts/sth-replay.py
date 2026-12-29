#!/usr/bin/env python3
"""Make a read-only replay of the Semantic Treehouse (STH) project of a scenario run.

    python3 scripts/sth-replay.py reconstruct .local/runs/fpsl-pipeline-2026-12-27
    uv run --with playwright scripts/sth-replay.py record .local/runs/fpsl-pipeline-2026-12-27

Works on a run folder exported by agent-run.py and writes only to <run>/sth-replay/. That
folder must hold a milestones.json: the moments of the run the replay can show (see
sth-replay/README.md). Both commands need the replay stack (sth-replay/compose.yml) running
an STH image built from the run's STH commit; they check it.

- reconstruct: copies the run's final STH database from the STH the run used (only read, with
  mariadb-dump) into the replay stack, removes every other project and the OAuth tokens, adds
  the plain user the replay is recorded as (replay-viewer), marks the project's versions
  published, and saves it as states/final.sql.gz. It then reads the STH writes in
  gateway-calls.jsonl, which must all be creates, checks that they explain everything in the
  project apart from the seed, and walks back from the last milestone to the first: it
  deletes what was created after each milestone and dumps states/<milestone>.sql.gz. Prints
  the counts per milestone.
- record: loads the final state and, as replay-viewer, opens every page of the project in the
  replay STH with Playwright: each specification, version, element, code list entry, mapping
  and issue. It keeps every API request the frontend makes, plus the exports
  (requests.json). It then loads each milestone's state, fetches those requests and stores
  the responses: the bodies once in responses/<sha256>, and per milestone
  index/<milestone>.json. Fails if a response holds an e-mail address or the name of a
  removed project. sth-replay/server.py serves the result.

Needs docker. record needs Playwright for Python (hence `uv run --with playwright`).
"""

import argparse
import functools
import gzip
import hashlib
import http.cookiejar
import importlib.util
import json
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STH_URL = "http://localhost:8099"
DB_CONTAINER = "sth-replay-replay-db-1"
STH_CONTAINER = "sth-replay-replay-sth-1"
DB_CLIENT = ["mariadb", "-uroot", "-preplay"]

# The tool that created an entity, and the pattern of the id it returns. Entries have none:
# their result is cut off after the first one, so they are looked up by code.
CREATES = {
    "sth_create_specification": ("specification", r'"id": "(\w+Spec_[0-9a-f-]+)"'),
    "sth_create_spec_version": ("version", r'"id": "(\w+Version_[0-9a-f-]+)"'),
    "sth_import_linkml_message_model": ("version", r'"versionId": "(\w+Version_[0-9a-f-]+)"'),
    "sth_save_mapping": ("mapping", r'"id": "(Mapping_[0-9a-f-]+)"'),
    "sth_create_issue": ("issue", r'"id": "(Issue_[0-9a-f-]+)"'),
    "sth_add_issue_comment": ("comment", r'"id": "(CommentPost_[0-9a-f-]+)"'),
    "sth_add_codelist_entries": ("entries", None),
}
# Whatever refers to something goes first: mappings (and whole mapping specifications) refer
# to elements and code list entries, message models to code lists.
DELETE_ORDER = [
    "comment",
    "issue",
    "mapping",
    "mapping specification",
    "entry",
    "version",
    "messageModel specification",
    "specification",
]


@dataclass
class Write:
    index: int
    time: datetime
    tool: str
    kind: str
    args: dict
    id: str | None = None
    entries: list[tuple[str, str]] = field(default_factory=list)  # (entry id, version id)


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def read_writes(log_lines) -> list[Write]:
    """The STH writes in a gateway call log, in log order. Refuses anything but creates."""
    writes = []
    for index, line in enumerate(log_lines):
        call = json.loads(line)
        tool = call["tool"]
        if not tool.startswith("sth_") or tool.startswith(("sth_get", "sth_list", "sth_search")):
            continue
        if tool not in CREATES:
            raise ValueError(
                f"line {index + 1}: {tool} is not a create; the replay only undoes creates"
            )
        args = call.get("arguments") or {}
        if tool == "sth_save_mapping" and args.get("mappingId"):
            raise ValueError(
                f"line {index + 1}: save_mapping updates {args['mappingId']}; "
                "only creates can be undone"
            )
        kind, pattern = CREATES[tool]
        write = Write(index, parse_time(call["time"]), tool, kind, args)
        if pattern:
            found = re.search(pattern, call.get("result") or "")
            if not found:
                raise ValueError(f"line {index + 1}: no created id in the result of {tool}")
            write.id = found.group(1)
        writes.append(write)
    return writes


def after(writes: list[Write], at: datetime) -> list[Write]:
    """The writes a state at `at` does not have yet."""
    return [w for w in writes if w.time >= at]


def deletion_plan(
    writes: list[Write], spec_types: dict[str, str]
) -> list[tuple[str, str, str | None]]:
    """(kind, id, parent) to delete to undo `writes`, children first. The parent is the
    version a mapping or code list entry is in."""
    plan = []
    for w in writes:
        if w.kind == "entries":
            plan += [("entry", entry, version) for entry, version in w.entries]
        else:
            plan.append((w.kind, w.id, w.args.get("mappingVersionId")))

    def key(item):
        kind, ident, _ = item
        typed = f"{spec_types.get(ident)} {kind}"
        return DELETE_ORDER.index(typed if typed in DELETE_ORDER else kind)

    return sorted(plan, key=key)


def load_milestones(folder: Path) -> dict:
    path = folder / "milestones.json"
    if not path.exists():
        sys.exit(f"No {path}; write one first, see sth-replay/README.md")
    data = json.loads(path.read_text())
    ids = [m["id"] for m in data["milestones"]]
    if len(set(ids)) != len(ids) or "final" in ids:
        sys.exit("Milestone ids must be unique and not 'final'")
    times = [parse_time(m["at"]) for m in data["milestones"]]
    if times != sorted(times):
        sys.exit("Milestones must be in time order")
    if any(not m.get("page", "/").startswith("/") for m in data["milestones"]):
        sys.exit("A milestone's page must be a path in the frontend, such as /issue")
    return data


# --- docker and the databases ---------------------------------------------------------------


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, **kwargs)


def sql(statement: str) -> list[list[str]]:
    done = subprocess.run(
        ["docker", "exec", "-i", DB_CONTAINER, *DB_CLIENT, "-N", "-B", "app"],
        input=statement.encode(),
        capture_output=True,
    )
    if done.returncode:
        sys.exit(f"SQL failed: {done.stderr.decode().strip()}\n{statement[:500]}")
    out = done.stdout.decode()
    return [line.split("\t") for line in out.splitlines()]


def quote(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def in_list(values) -> str:
    return "(" + ",".join(quote(v) for v in values) + ")" if values else "(NULL)"


def check_stack(commit: str) -> None:
    for name in (DB_CONTAINER, STH_CONTAINER):
        state = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", name], capture_output=True, text=True
        )
        if state.stdout.strip() != "true":
            sys.exit(f"{name} is not running; start the replay stack, see sth-replay/README.md")
    label = subprocess.run(
        ["docker", "inspect", "-f", '{{index .Config.Labels "sth.commit"}}', STH_CONTAINER],
        capture_output=True,
        text=True,
    ).stdout.strip()
    if not commit.startswith(label) or not label:
        sys.exit(
            f"The replay STH is built from {label or 'an unknown commit'}, the run used {commit}"
        )


def dump_source(container: str, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    dump = run(
        [
            "docker",
            "exec",
            container,
            "sh",
            "-c",
            'mariadb-dump -uroot -p"$MARIADB_ROOT_PASSWORD" --single-transaction app',
        ],
        capture_output=True,
    ).stdout
    out.write_bytes(gzip.compress(dump))


def load_state(path: Path) -> None:
    sql("DROP DATABASE IF EXISTS app; CREATE DATABASE app;")
    run(
        ["docker", "exec", "-i", DB_CONTAINER, *DB_CLIENT, "app"],
        input=gzip.decompress(path.read_bytes()),
    )


def dump_state(out: Path) -> None:
    dump = run(
        [
            "docker",
            "exec",
            DB_CONTAINER,
            "mariadb-dump",
            "-uroot",
            "-preplay",
            "--single-transaction",
            "app",
        ],
        capture_output=True,
    ).stdout
    out.write_bytes(gzip.compress(dump))


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The server finds a response again by the same key as it was recorded under.
request_key = load("sth_replay_server", REPO / "sth-replay" / "server.py").request_key


@functools.cache
def sth_project():
    """scripts/sth-project.py, for its STH client and seed manifests."""
    return load("sth_project", REPO / "scripts" / "sth-project.py")


def sth_admin():
    return sth_project().Sth(STH_URL, "admin"), sth_project().SthError


# --- reconstruct ----------------------------------------------------------------------------


def project_id(slug: str) -> str:
    rows = sql(f"SELECT id FROM project WHERE slug = {quote(slug)}")
    if not rows:
        sys.exit(f"No project {slug} in the database")
    return rows[0][0]


def remove_other_projects(sth, sth_error, keep: str) -> list[str]:
    """Returns the slugs and names of the removed projects, which record checks for."""
    keep_id = project_id(keep)
    removed = [
        t
        for row in sql(f"SELECT slug, name FROM project WHERE id <> {quote(keep_id)}")
        for t in row
    ]
    specs = sql(f"SELECT id FROM specification WHERE projectId <> {quote(keep_id)}")
    pending = [s[0] for s in specs]
    # Specifications can refer to each other; delete what can be deleted until nothing changes.
    while pending:
        failed = []
        for spec in pending:
            try:
                sth.call("DELETE", f"/api/specification/{urllib.parse.quote(spec)}")
            except sth_error:
                failed.append(spec)
        if len(failed) == len(pending):
            break
        pending = failed
    # What STH cannot delete goes by force. Rows left pointing at it belong to other projects,
    # which no page of the kept project reaches, and the leak check in record catches the rest.
    leftover = [
        s[0] for s in sql(f"SELECT id FROM specification WHERE projectId <> {quote(keep_id)}")
    ]
    if leftover:
        print(
            f"  deleting {len(leftover)} specifications STH would not delete, with SQL: {leftover}"
        )
        versions = f"(SELECT id FROM specversion WHERE versionOfId IN {in_list(leftover)})"
        sql(
            "SET FOREIGN_KEY_CHECKS = 0;"
            f"DELETE FROM artefact WHERE specVersionId IN {versions};"
            f"DELETE FROM specversion WHERE versionOfId IN {in_list(leftover)};"
            f"DELETE FROM specification WHERE id IN {in_list(leftover)};"
        )
    for (issue,) in sql(
        f"SELECT id FROM issue WHERE projectId IS NULL OR projectId <> {quote(keep_id)}"
    ):
        sth.call("DELETE", f"/api/issue/{urllib.parse.quote(issue)}")
    for (project,) in sql(f"SELECT id FROM project WHERE id <> {quote(keep_id)}"):
        sth.call("DELETE", f"/api/project/{urllib.parse.quote(project)}")
    sql("DELETE FROM oauthtoken; DELETE FROM oauthauthcode;")
    sql(
        "DELETE g FROM `group` g"
        " WHERE g.id NOT IN (SELECT groupId FROM project WHERE groupId IS NOT NULL)"
    )
    return removed


VIEWER = "replay-viewer"


def add_viewer() -> None:
    """The account the replay is recorded as: issues are only shown to a logged-in user. A
    plain user, so the frontend offers no editing. Made as scripts/gateway-participant.py does."""
    a, config, channel = quote(VIEWER), quote(VIEWER + "_config"), quote(VIEWER + "_channel")
    sql(
        "SET FOREIGN_KEY_CHECKS = 0;"
        "INSERT IGNORE INTO account"
        " (id, username, displayName, defaultNotificationConfigId, updatedAt)"
        f" VALUES ({a}, {a}, 'Replay viewer', {config}, NOW());"
        "INSERT IGNORE INTO notificationChannel (id, accountId, type, email, updatedAt)"
        f" VALUES ({channel}, {a}, 'email', {quote(VIEWER + '@replay.invalid')}, NOW());"
        "INSERT IGNORE INTO notificationConfig (id, channelId, digest, accountId, level, updatedAt)"
        f" VALUES ({config}, {channel}, 'never', {a}, 'none', NOW());"
        f"INSERT IGNORE INTO allowedRole (accountId, roleId) VALUES ({a}, 'User');"
        "SET FOREIGN_KEY_CHECKS = 1;"
    )


def publish_versions(project: str) -> None:
    """The agents' versions are drafts, which STH only lists to their maintainers. The replay
    shows them as published instead."""
    pid = quote(project_id(project))
    sql(
        "UPDATE specversion SET isPublished = 1"
        f" WHERE versionOfId IN (SELECT id FROM specification WHERE projectId = {pid})"
    )


def resolve_entries(writes: list[Write]) -> None:
    for w in writes:
        if w.kind != "entries":
            continue
        version = w.args["versionId"]
        codes = [e["code"] for e in w.args["entries"]]
        rows = sql(
            f"SELECT id, code FROM codelistentry WHERE codelistId = {quote(version)}"
            f" AND code IN {in_list(codes)}"
        )
        found = {code: ident for ident, code in rows}
        missing = [c for c in codes if c not in found]
        if missing:
            sys.exit(
                f"Entries {missing} of {version} (log line {w.index + 1}) are not in the database"
            )
        w.entries = [(found[c], version) for c in codes]


def check_explained(writes: list[Write], project: str, seed_slugs: set[str]) -> None:
    """Everything in the project must be seed or created by a logged write."""
    pid = quote(project_id(project))
    logged = {kind: {w.id for w in writes if w.kind == kind} for kind in CREATES_KINDS}
    logged["entry"] = {e for w in writes for e, _ in w.entries}
    problems = []

    specs = dict(sql(f"SELECT id, slug FROM specification WHERE projectId = {pid}"))
    problems += [f"specification {i} is missing" for i in logged["specification"] - specs.keys()]
    seed = {i for i, slug in specs.items() if i not in logged["specification"]}
    problems += [
        f"specification {specs[i]} is neither seed nor logged"
        for i in seed
        if specs[i] not in seed_slugs
    ]

    versions = dict(
        sql(
            "SELECT v.id, v.versionOfId FROM specversion v"
            f" JOIN specification s ON s.id = v.versionOfId WHERE s.projectId = {pid}"
        )
    )
    problems += [f"version {i} is missing" for i in logged["version"] - versions.keys()]
    copied_into = {w.id for w in writes if w.tool == "sth_create_spec_version"}
    seed_versions = {v for v, s in versions.items() if s in seed}
    for v, s in versions.items():
        if v not in logged["version"] and s in logged["specification"]:
            continue  # the first version, made with its specification
        if v not in logged["version"] and v not in seed_versions:
            problems.append(f"version {v} is neither seed nor logged")

    mappings = dict(
        sql(f"SELECT m.id, m.partOfId FROM mapping m WHERE m.partOfId IN {in_list(versions)}")
    )
    problems += [f"mapping {i} is missing" for i in logged["mapping"] - mappings.keys()]
    problems += [
        f"mapping {i} is not logged"
        for i, v in mappings.items()
        if i not in logged["mapping"] and v not in copied_into
    ]

    entries = dict(
        sql(f"SELECT id, codelistId FROM codelistentry WHERE codelistId IN {in_list(versions)}")
    )
    problems += [
        f"code list entry {i} is not logged"
        for i, v in entries.items()
        if i not in logged["entry"] and v not in seed_versions
    ]

    issues = {r[0] for r in sql(f"SELECT id FROM issue WHERE projectId = {pid}")}
    problems += [f"issue {i} is missing" for i in logged["issue"] - issues]
    problems += [f"issue {i} is not logged" for i in issues - logged["issue"]]
    comments = {r[0] for r in sql(f"SELECT id FROM commentpost WHERE issueId IN {in_list(issues)}")}
    problems += [f"comment {i} is missing" for i in logged["comment"] - comments]
    problems += [f"comment {i} is not logged" for i in comments - logged["comment"]]

    if problems:
        sys.exit("The log does not explain the database:\n  " + "\n  ".join(problems))


CREATES_KINDS = ["specification", "version", "mapping", "issue", "comment"]


def delete_version(sth, version: str) -> None:
    """STH has no endpoint to delete a version; only mapping versions, without elements, are
    deleted here. Their mappings go through the API first."""
    rows = sql(f"SELECT type FROM specversion WHERE id = {quote(version)}")
    if not rows:
        return
    if rows[0][0] != "mappingVersion":
        sys.exit(
            f"Cannot delete {rows[0][0]} {version} on its own; move the milestone so its "
            "specification is created after it as well"
        )
    for (mapping,) in sql(f"SELECT id FROM mapping WHERE partOfId = {quote(version)}"):
        sth.call("DELETE", f"/api/mapping/{urllib.parse.quote(mapping)}")
    v = quote(version)
    artefact = f"(SELECT id FROM (SELECT id FROM artefact WHERE specVersionId = {v}) a)"
    sql(
        f"DELETE FROM metadata WHERE artefactId IN {artefact};"
        f"DELETE FROM artefact_labelobject WHERE artefactId IN {artefact};"
        f"DELETE FROM issue_artefact WHERE artefactId IN {artefact};"
        f"DELETE FROM artefact WHERE specVersionId = {v};"
        f"DELETE FROM specversionauthor WHERE specVersionId = {v};"
        f"DELETE FROM specversioncontributor WHERE specVersionId = {v};"
        f"DELETE FROM specversiondocumentation WHERE specVersionId = {v};"
        f"DELETE FROM relatedspecversion WHERE sourceId = {v} OR targetId = {v};"
        f"UPDATE specversion SET predecessorId = NULL WHERE predecessorId = {v};"
        f"DELETE FROM specversion WHERE id = {v};"
    )


def undo(sth, plan: list[tuple[str, str, str | None]], spec_of_version: dict[str, str]) -> None:
    deleted_specs = {ident for kind, ident, _ in plan if kind == "specification"}
    for kind, ident, parent in plan:
        version = ident if kind == "version" else parent
        if (
            kind in ("mapping", "entry", "version")
            and spec_of_version.get(version) in deleted_specs
        ):
            continue  # goes with its specification
        q = urllib.parse.quote(ident)
        if kind == "comment":
            sql(f"DELETE FROM commentpost WHERE id = {quote(ident)}")
        elif kind == "issue":
            sth.call("DELETE", f"/api/issue/{q}")
        elif kind == "mapping":
            sth.call("DELETE", f"/api/mapping/{q}")
        elif kind == "entry":
            sth.call("DELETE", f"/api/codelist/{urllib.parse.quote(parent)}/entry/{q}")
        elif kind == "version":
            delete_version(sth, ident)
        elif kind == "specification":
            sth.call("DELETE", f"/api/specification/{q}")


def counts(project: str) -> dict[str, int]:
    pid = quote(project_id(project))
    specs = f"(SELECT id FROM specification WHERE projectId = {pid})"
    versions = f"(SELECT id FROM specversion WHERE versionOfId IN {specs})"
    issues = f"(SELECT id FROM issue WHERE projectId = {pid})"
    queries = {
        "specifications": f"SELECT COUNT(*) FROM specification WHERE projectId = {pid}",
        "versions": f"SELECT COUNT(*) FROM specversion WHERE versionOfId IN {specs}",
        "mappings": f"SELECT COUNT(*) FROM mapping WHERE partOfId IN {versions}",
        "entries": f"SELECT COUNT(*) FROM codelistentry WHERE codelistId IN {versions}",
        "issues": f"SELECT COUNT(*) FROM issue WHERE projectId = {pid}",
        "comments": f"SELECT COUNT(*) FROM commentpost WHERE issueId IN {issues}",
    }
    return {name: int(sql(q)[0][0]) for name, q in queries.items()}


def check_export(run_folder: Path, final: dict[str, int]) -> None:
    readme = run_folder / "sth" / "README.md"
    if not readme.exists():
        print("No sth/README.md in the run export; skipping the comparison with it.")
        return
    found = re.search(r"(\d+) specifications, (\d+) issues", readme.read_text())
    expected = (int(found.group(1)), int(found.group(2))) if found else None
    if expected != (final["specifications"], final["issues"]):
        sys.exit(
            f"The final state has {final}, the export says {expected} (specifications, issues)"
        )


def cmd_reconstruct(args) -> None:
    run_folder = Path(args.run).resolve()
    out = run_folder / "sth-replay"
    milestones = load_milestones(out)
    project = milestones["project"]
    check_stack(milestones["sthCommit"])
    run_info = json.loads((run_folder / "run.json").read_text())
    states = out / "states"

    print(f"Copying the database from {args.source_db} ...")
    dump_source(args.source_db, states / "source.sql.gz")
    load_state(states / "source.sql.gz")
    (states / "source.sql.gz").unlink()
    sth, sth_error = sth_admin()
    print(f"Removing everything but project {project} ...")
    removed = remove_other_projects(sth, sth_error, project)
    add_viewer()
    publish_versions(project)
    dump_state(states / "final.sql.gz")

    writes = read_writes((run_folder / "gateway-calls.jsonl").read_text().splitlines())
    resolve_entries(writes)
    seed_slugs = {f"{project}-{s['slug']}" for s in seed_specs(run_info["scenario"])}
    check_explained(writes, project, seed_slugs)
    print(f"{len(writes)} writes in the log explain the project; walking back ...")

    spec_types = dict(sql("SELECT id, type FROM specification"))
    spec_of_version = dict(sql("SELECT id, versionOfId FROM specversion"))
    report = {"final": counts(project)}
    undone = set()
    for milestone in reversed(milestones["milestones"]):
        todo = [w for w in after(writes, parse_time(milestone["at"])) if w.index not in undone]
        undo(sth, deletion_plan(todo, spec_types), spec_of_version)
        undone |= {w.index for w in todo}
        dump_state(states / f"{milestone['id']}.sql.gz")
        report[milestone["id"]] = counts(project)
        print(f"  {milestone['id']}: {len(todo)} writes undone")

    (out / "reconstruct-report.json").write_text(
        json.dumps({"removedProjects": removed, "counts": report}, indent=2) + "\n"
    )
    names = list(report["final"])
    print("\n" + "\t".join(["state", *names]))
    for state, row in report.items():
        print("\t".join([state, *(str(row[n]) for n in names)]))
    check_export(run_folder, report["final"])


def seed_specs(scenario: str) -> list[dict]:
    _, manifest = sth_project().seed_manifest(scenario)
    return manifest["specifications"]


# --- record ---------------------------------------------------------------------------------

# Routes worth visiting: views only, nothing that edits. The *canvas-redirect routes open
# STH's canvas (the tree views) on one version, element, entry or mapping.
CRAWL_ROUTES = re.compile(
    r"^/(project(/[^/]+(/discussion-posts)?)?|specifications|specification/[^/]+|issue(/[^/]+)?"
    r"|(codelist-spec|codelist-version|mapping-spec|message-model|message-model-tree"
    r"|element-canvas-redirect|spec-version-canvas-redirect|codelist-entry/canvas-redirect"
    r"|mapping-canvas)/[^/]+)$"
)
SKIP_WORDS = ("/edit", "/new", "wizard", "/import")
NOT_RECORDED = ("/api/security/dev_login", "/api/security/logout")
# A .invalid address is fake by definition (the agents' and the viewer's).
# Addresses of a local STH, plain and as STH's JSON writes them (escaped slashes).
LOCAL_ORIGIN = re.compile(
    r"https?:(?://|\\/\\/)(?:localhost|127\.0\.0\.1|host\.docker\.internal)(?::\d+)?"
)
EMAIL = re.compile(rb"[A-Za-z0-9._%+-]+@(?![A-Za-z0-9.-]*\.invalid\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def crawl_seeds(project: str) -> tuple[list[str], list[str]]:
    """Every page of the project, and its exports, from the final state: links alone do not
    reach the items in a tree."""
    pid = quote(project_id(project))
    specs = f"(SELECT id FROM specification WHERE projectId = {pid})"
    versions = f"(SELECT id FROM specversion WHERE versionOfId IN {specs})"
    roots = f"(SELECT rootNodeId FROM specversion WHERE versionOfId IN {specs})"
    pages = [f"/project/{project}", "/specifications", "/issue"]
    pages += [
        f"/specification/{s}"
        for (s,) in sql(f"SELECT slug FROM specification WHERE id IN {specs} ORDER BY slug")
    ]
    exports = []
    rows = sql(
        f"SELECT id, type, COALESCE(rootNodeId, '') FROM specversion WHERE id IN {versions}"
        " ORDER BY id"
    )
    for version, kind, root in rows:
        pages.append(f"/spec-version-canvas-redirect/{version}")
        if kind == "codelistVersion":
            pages.append(f"/codelist-version/{version}")
            exports += [
                f"/api/codelist/-/version/{version}/export/spreadsheet",
                f"/api/codelist/-/version/{version}/export/skos?format=ttl",
            ]
        elif kind == "mappingVersion":
            exports += [
                f"/api/mapping/-/version/{version}/export/sssom?format=ttl",
                f"/api/mapping/-/version/{version}/export/spreadsheet",
            ]
        elif kind == "messageModelVersion" and root:
            exports.append(f"/api/element/{root}/export/spreadsheet")
    elements = f"SELECT id FROM element WHERE partOfId IN {roots} OR id IN {roots} ORDER BY id"
    pages += [f"/element-canvas-redirect/{i}" for (i,) in sql(elements)]
    entries = f"SELECT id FROM codelistentry WHERE codelistId IN {versions} ORDER BY id"
    pages += [f"/codelist-entry/canvas-redirect/{i}" for (i,) in sql(entries)]
    pages += [
        f"/mapping-canvas/{i}"
        for (i,) in sql(f"SELECT id FROM mapping WHERE partOfId IN {versions} ORDER BY id")
    ]
    pages += [
        f"/issue/{i}"
        for (i,) in sql(f"SELECT id FROM issue WHERE projectId = {pid} ORDER BY humanId")
    ]
    return pages, exports


def crawl(project: str, max_pages: int) -> list[dict]:
    from playwright.sync_api import sync_playwright

    requests: dict[str, dict] = {}

    def add(method, url, body=None, body_text=None):
        if not url.startswith(NOT_RECORDED):
            requests.setdefault(
                request_key(method, url, body), {"method": method, "url": url, "body": body_text}
            )

    def keep(request):
        if request.url.startswith(STH_URL):
            url = request.url[len(STH_URL) :]
            if url.startswith(("/api/", "/id/")):
                add(request.method, url, request.post_data_buffer, request.post_data)

    queue, exports = crawl_seeds(project)
    for url in exports:
        add("GET", url)
    seen = set()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context().new_page()
        page.goto(f"{STH_URL}/api/security/dev_login/{VIEWER}")
        page.on("request", keep)
        while queue and len(seen) < max_pages:
            path = queue.pop(0)
            if path in seen:
                continue
            seen.add(path)
            print(f"  [{len(seen)}/{len(seen) + len(queue)}] {path}", flush=True)
            page.goto(STH_URL + path, wait_until="networkidle")
            for tab in page.locator("[role=tab]").all():
                try:
                    tab.click(timeout=2000)
                    page.wait_for_load_state("networkidle")
                except Exception:
                    pass
            for _ in range(20):
                next_page = page.locator(".p-paginator-next:not(.p-disabled)").first
                if not next_page.count():
                    break
                next_page.click()
                page.wait_for_load_state("networkidle")
            for href in page.eval_on_selector_all(
                "a[href]", "els => els.map(e => e.getAttribute('href'))"
            ):
                link = urllib.parse.urlsplit(urllib.parse.urljoin(STH_URL + path, href))
                if link.netloc != urllib.parse.urlsplit(STH_URL).netloc:
                    continue
                if link.path.startswith(("/api/", "/id/")):
                    add("GET", link.path + (f"?{link.query}" if link.query else ""))
                elif CRAWL_ROUTES.match(link.path) and not any(w in link.path for w in SKIP_WORDS):
                    queue.append(link.path)
        browser.close()
    print(f"  {len(seen)} pages, {len(requests)} distinct requests")
    return sorted(requests.values(), key=lambda r: request_key(r["method"], r["url"], r["body"]))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@functools.cache
def viewer_session():
    """An opener logged in as the viewer, that does not follow redirects: a permalink answers
    with one, and the replay answers with the same."""
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), NoRedirect()
    )
    try:
        opener.open(f"{STH_URL}/api/security/dev_login/{VIEWER}")
    except urllib.error.HTTPError as err:
        if err.code != 302:
            raise
    return opener


def fetch(request: dict) -> tuple[int, dict, bytes]:
    body = request["body"].encode() if request["body"] else None
    req = urllib.request.Request(STH_URL + request["url"], data=body, method=request["method"])
    req.add_header("Accept", "application/json, text/plain, */*")
    if body:
        req.add_header("Content-Type", "application/json")
    try:
        with viewer_session().open(req, timeout=120) as res:
            status, headers, raw = res.status, res.headers, res.read()
    except urllib.error.HTTPError as err:
        status, headers, raw = err.code, err.headers, err.read()
    kept = {
        h: headers[h] for h in ("Content-Type", "Content-Disposition", "Location") if headers.get(h)
    }
    return status, kept, raw


def leaks(body: bytes, content_type: str, forbidden: list[str]) -> list[str]:
    """E-mail addresses and forbidden words in a text response. Binary ones (spreadsheets are
    zipped) cannot be read this way, and would match short words by chance."""
    if not content_type.startswith(
        ("text/", "application/json", "application/ld+json", "application/rdf")
    ):
        return []
    found = [m.decode() for m in EMAIL.findall(body)]
    text = body.decode(errors="replace")
    return found + [f for f in forbidden if re.search(rf"\b{re.escape(f)}\b", text)]


def cmd_record(args) -> None:
    run_folder = Path(args.run).resolve()
    out = run_folder / "sth-replay"
    milestones = load_milestones(out)
    check_stack(milestones["sthCommit"])
    states = out / "states"
    if not (states / "final.sql.gz").exists():
        sys.exit("No states/final.sql.gz; run reconstruct first")

    requests_file = out / "requests.json"
    if args.skip_crawl and requests_file.exists():
        requests = json.loads(requests_file.read_text())
    else:
        print("Browsing the final state ...")
        load_state(states / "final.sql.gz")
        requests = crawl(milestones["project"], args.max_pages)
        requests_file.write_text(json.dumps(requests, indent=1) + "\n")

    removed = json.loads((out / "reconstruct-report.json").read_text())["removedProjects"]
    forbidden = [*removed, *args.forbid]
    # The addresses the server replaces by its own: the STH the responses come from, and the
    # one the run used, which the agents copied into their texts.
    origins = [STH_URL, *milestones.get("sthOrigins", [])]
    (out / "origins.json").write_text(json.dumps(origins) + "\n")
    responses, index_dir = out / "responses", out / "index"
    responses.mkdir(exist_ok=True)
    index_dir.mkdir(exist_ok=True)
    problems, unknown = [], set()
    for milestone in milestones["milestones"]:
        load_state(states / f"{milestone['id']}.sql.gz")
        viewer_session.cache_clear()  # STH keeps its sessions in the database just replaced
        index, statuses = {}, Counter()
        for request in requests:
            status, headers, raw = fetch(request)
            digest = hashlib.sha256(raw).hexdigest()
            if not (responses / digest).exists():
                (responses / digest).write_bytes(raw)
            index[request_key(request["method"], request["url"], request["body"])] = {
                "status": status,
                "headers": headers,
                "body": digest,
            }
            statuses[status] += 1
            found = leaks(raw, headers.get("Content-Type", ""), forbidden)
            problems += [f"{milestone['id']} {request['url']}: {leak}" for leak in found]
            text = raw.decode(errors="replace")
            unknown |= {o.replace("\\/", "/") for o in LOCAL_ORIGIN.findall(text)}
        (index_dir / f"{milestone['id']}.json").write_text(
            json.dumps(index, indent=1, sort_keys=True) + "\n"
        )
        print(f"  {milestone['id']}: {dict(sorted(statuses.items()))}")

    used = {e["body"] for i in index_dir.glob("*.json") for e in json.loads(i.read_text()).values()}
    for stale in [f for f in responses.iterdir() if f.name not in used]:
        stale.unlink()
    files = list(responses.iterdir())
    size = sum(f.stat().st_size for f in files)
    print(f"{len(requests)} requests, {len(files)} distinct bodies, {size / 1e6:.1f} MB")
    unknown -= set(origins)
    if unknown:
        print(f"Links to {sorted(unknown)} stay as they are; add them to sthOrigins")
    if problems:
        sys.exit("Possible leaks, check before deploying:\n  " + "\n  ".join(sorted(set(problems))))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("reconstruct", help="dump the project's state at each milestone")
    s.add_argument("run", help="the run folder, e.g. .local/runs/<run>")
    s.add_argument(
        "--source-db", default="sth-db2", help="container of the STH database the run used"
    )
    s.set_defaults(func=cmd_reconstruct)
    s = sub.add_parser("record", help="record the API responses at each milestone")
    s.add_argument("run", help="the run folder, e.g. .local/runs/<run>")
    s.add_argument(
        "--max-pages", type=int, default=2000, help="stop browsing after this many pages"
    )
    s.add_argument("--skip-crawl", action="store_true", help="reuse requests.json")
    s.add_argument(
        "--forbid",
        action="append",
        default=[],
        metavar="TEXT",
        help="also fail if a response holds this text (repeatable); "
        "the removed projects' slugs and names always do",
    )
    s.set_defaults(func=cmd_record)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
