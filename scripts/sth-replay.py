#!/usr/bin/env python3
"""Make a read-only replay of the Semantic Treehouse (STH) project of a scenario run.

    python3 scripts/sth-replay.py reconstruct .local/runs/fpsl-pipeline-2026-12-27

Works on a run folder exported by agent-run.py and writes only to <run>/sth-replay/. That
folder must hold a milestones.json: the moments of the run the replay can show (see
sth-replay/README.md). It needs the replay stack (sth-replay/compose.yml) running
an STH image built from the run's STH commit, and checks it.

- reconstruct: copies the run's final STH database from the STH the run used (only read, with
  mariadb-dump) into the replay stack, removes every other project and the OAuth tokens, adds
  the plain user the replay is recorded as (replay-viewer), marks the project's versions
  published, and saves it as states/final.sql.gz. It then reads the STH writes in
  gateway-calls.jsonl, which must all be creates, checks that they explain everything in the
  project apart from the seed, and walks back from the last milestone to the first: it
  deletes what was created after each milestone and dumps states/<milestone>.sql.gz. Prints
  the counts per milestone.

Needs docker.
"""

import argparse
import functools
import gzip
import importlib.util
import json
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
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
    """Returns the slugs and names of the removed projects."""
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
    # which no page of the kept project reaches.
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


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("reconstruct", help="dump the project's state at each milestone")
    s.add_argument("run", help="the run folder, e.g. .local/runs/<run>")
    s.add_argument(
        "--source-db", default="sth-db2", help="container of the STH database the run used"
    )
    s.set_defaults(func=cmd_reconstruct)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
