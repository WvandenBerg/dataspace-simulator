#!/usr/bin/env python3
"""Prepare a Semantic Treehouse project for a scenario run: create it, seed it, show it, clean it.

    python3 scripts/sth-project.py list
    python3 scripts/sth-project.py show fpsl
    python3 scripts/sth-project.py create fpsl-2 --name "FPSL run 2"
    python3 scripts/sth-project.py seed fpsl-2 --scenario fpsl-planner
    python3 scripts/sth-project.py clean fpsl-2            # shows what it would delete
    python3 scripts/sth-project.py clean fpsl-2 --yes      # deletes it

- Talks to STH's own REST API as an STH account (default: admin), logged in through the dev-only
  /api/security/dev_login, so it only works against a *local dev* STH. No token is made.
- seed: puts the scenario's STH seed in the project, as its sth-seed/<folder>/seed.json describes:
  codelists with their entries, message models from LinkML, and links from elements to
  codelists. Specification slugs are unique across STH, so each slug gets the project's slug as
  prefix (container-types becomes fpsl-2-container-types). A specification that is already in
  the project is left alone if it is complete, so seeding twice is safe. One left incomplete by
  a seed that stopped halfway stops the seed, with the advice to clean and seed again.
- clean: deletes every specification (mappings first) and every issue in the project, and
  keeps the project and its members. Seed again afterwards to get back to the starting state.
  Without --yes it only lists what it would delete.

Only the standard library.
"""

import argparse
import http.cookiejar
import json
import string
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCENARIOS = REPO / "backend" / "scenarios"

# Mappings refer to message model versions, message models to codelists: delete in this order.
DELETE_ORDER = ["mapping", "messageModel", "codelist"]


class Sth:
    def __init__(self, url: str, account: str):
        self.url = url.rstrip("/")
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
            NoRedirect(),
        )
        status, _ = self.request("GET", f"/api/security/dev_login/{urllib.parse.quote(account)}")
        if status not in (200, 302):
            sys.exit(
                f"Could not log in to STH at {self.url} as {account} (HTTP {status}). "
                "Is it a local dev STH?"
            )
        if self.get("/api/security/account_info").get("id") != account:
            sys.exit(f"STH did not log in {account}; is the account id right?")

    def request(self, method: str, path: str, body=None) -> tuple[int, dict]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with self.opener.open(req, timeout=120) as res:
                status, raw = res.status, res.read()
        except urllib.error.HTTPError as err:
            status, raw = err.code, err.read()
        except OSError as err:
            sys.exit(f"Cannot reach STH at {self.url}: {err}")
        try:
            return status, json.loads(raw) if raw else {}
        except ValueError:
            return status, {"raw": raw.decode(errors="replace")[:500]}

    def call(self, method: str, path: str, body=None) -> dict:
        status, data = self.request(method, path, body)
        if status >= 400 or data.get("errors"):
            detail = data.get("errors") or data.get("error") or data.get("detail") or data
            raise SthError(
                f"{method} {path}: HTTP {status}: {json.dumps(detail, ensure_ascii=False)[:800]}"
            )
        return data

    def get(self, path: str) -> dict:
        return self.call("GET", path)

    def logout(self) -> None:
        self.request("POST", "/api/security/logout")

    def projects(self) -> list[dict]:
        return self.get("/api/project")["data"]

    def project(self, slug: str) -> dict:
        for p in self.projects():
            if p["slug"] == slug:
                return p
        sys.exit(
            f"No STH project with slug {slug}. "
            f"Existing: {', '.join(p['slug'] for p in self.projects())}"
        )

    def specifications(self, project_id: str) -> list[dict]:
        for p in self.get("/api/specification")["data"]:
            if p["id"] == project_id:
                return p.get("specifications") or []
        return []

    def issues(self, project_id: str) -> list[dict]:
        found, page = [], 0
        while True:
            data = self.get(f"/api/issue?filter=&orderBy=createdAt&orderDir=ASC&page={page}")
            found += [i for i in data["data"] if (i.get("project") or {}).get("id") == project_id]
            if not data["data"] or (page + 1) * data["pageSize"] >= data["numResults"]:
                return found
            page += 1


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class SthError(Exception):
    pass


def cmd_list(sth: Sth, _args) -> None:
    for p in sth.projects():
        group = (p.get("group") or {}).get("slug", "-")
        print(f"{p['slug']:30} {p['name']:30} group {group}")


def cmd_show(sth: Sth, args) -> None:
    project = sth.project(args.project)
    specs = sth.specifications(project["id"])
    issues = sth.issues(project["id"])
    print(
        f"Project {project['slug']} ({project['name']}): "
        f"{len(specs)} specifications, {len(issues)} issues"
    )
    for spec in sorted(specs, key=lambda s: (s["type"], s["slug"])):
        versions = ", ".join(v.get("version") or "?" for v in spec.get("specVersions") or [])
        print(f"  {spec['type']:13} {spec['slug']:45} {versions}")
    for issue in issues:
        state = "open" if issue["open"] else "closed"
        by = issue["submitter"]["id"]
        print(f"  issue #{issue['humanId']:<4} {state:6} {by:55} {issue['title'][:70]}")


def cmd_create(sth: Sth, args) -> None:
    if any(p["slug"] == args.project for p in sth.projects()):
        sys.exit(f"Project {args.project} exists already.")
    groups = sth.get("/api/group")["data"]
    group = next((g for g in groups if g["slug"] == args.group), None)
    if not group:
        sys.exit(f"No STH group {args.group}. Existing: {', '.join(g['slug'] for g in groups)}")
    body = {
        "name": args.name or args.project,
        "slug": args.project,
        "isPublic": True,
        "group": {"id": group["id"]},
    }
    created = sth.call("POST", "/api/project", body)["data"]
    print(f"Created project {created['slug']} ({created['id']}) in group {group['slug']}")


def cmd_seed(sth: Sth, args) -> None:
    project = sth.project(args.project)
    folder, manifest = seed_manifest(args.scenario)
    prefix = f"{project['slug']}-"
    existing = {s["slug"]: s for s in sth.specifications(project["id"])}
    codelist_versions = {}

    for item in manifest["specifications"]:
        slug = prefix + item["slug"]
        if slug in existing:
            spec = sth.get(f"/api/specification/{urllib.parse.quote(slug)}")["data"]
            missing = check_seeded(sth, folder, item, spec, codelist_versions)
            if missing:
                sys.exit(
                    f"{slug} is in the project but incomplete: {missing}. An earlier seed "
                    f"probably stopped halfway. Run clean on {project['slug']}, then seed again."
                )
            print(f"= {slug}: already in the project, left alone")
            if item["type"] == "codelist":
                codelist_versions[item["slug"]] = version_id(spec, item["version"])
            continue
        if item["type"] == "codelist":
            codelist_versions[item["slug"]] = seed_codelist(sth, project, folder, item, slug)
        elif item["type"] == "message-model":
            seed_message_model(sth, project, folder, item, slug, codelist_versions)
        else:
            sys.exit(f"Cannot seed a specification of type {item['type']}")
    print(f"Seeded project {project['slug']} from {folder.relative_to(REPO)}")


def check_seeded(sth: Sth, folder: Path, item: dict, spec: dict, codelists: dict) -> str | None:
    """Says what an existing specification lacks compared with its seed, or None if nothing."""
    vid = next(
        (v["id"] for v in spec.get("specVersions") or [] if v.get("version") == item["version"]),
        None,
    )
    if vid is None:
        return f"no version {item['version']}"
    if item["type"] == "codelist":
        rows = json.loads((folder / item["entries"]).read_text())
        found = sth.get(f"/api/codelist/{urllib.parse.quote(vid)}/entry")["numResults"]
        return None if found >= len(rows) else f"{found} of {len(rows)} entries"
    elements = sth.get(f"/api/element/{urllib.parse.quote(vid)}/tree")["elements"]
    if not elements:
        return "no elements"
    for path, codelist in (item.get("codelists") or {}).items():
        element = find_element(elements, path)
        shown = sth.get(f"/api/element/{urllib.parse.quote(element['id'])}/show")
        linked = {c["id"] for c in shown.get("data", shown).get("codelists") or []}
        if codelists.get(codelist) not in linked:
            return f"{path} is not linked to codelist {codelist}"
    return None


def seed_codelist(sth: Sth, project: dict, folder: Path, item: dict, slug: str) -> str:
    body = {
        "name": item["name"],
        "slug": slug,
        "description": item.get("description"),
        "project": {"id": project["id"]},
        "specVersions": [{"type": "codelistVersion", "version": item["version"]}],
    }
    spec = sth.call("POST", "/api/specification/new/codelist", body)["data"]
    vid = version_id(spec, item["version"])
    rows = json.loads((folder / item["entries"]).read_text())
    for row in rows:
        entry = {
            "code": str(row[item["code"]]),
            "description": describe(item.get("entryDescription"), row),
        }
        sth.call("POST", f"/api/codelist/{urllib.parse.quote(vid)}/entry", entry)
    print(f"+ {slug}: codelist {item['version']} with {len(rows)} entries")
    return vid


def seed_message_model(
    sth: Sth, project: dict, folder: Path, item: dict, slug: str, codelists: dict
) -> None:
    description = item.get("description")
    if item.get("descriptionFile"):
        description = (folder / item["descriptionFile"]).read_text()
    body = {
        "name": item["name"],
        "slug": slug,
        "description": description,
        "project": {"id": project["id"]},
    }
    spec = sth.call("POST", "/api/specification/new/messageModel", body)["data"]
    imported = sth.call(
        "POST",
        "/api/message-model/import-linkml",
        {
            "specId": spec["id"],
            "versionLabel": item["version"],
            "yamlContent": (folder / item["linkml"]).read_text(),
            "additionalSchemas": {},
        },
    )
    vid = imported["versionId"]
    print(f"+ {slug}: message model {item['version']} with {imported.get('elementCount')} elements")

    if item.get("codelists"):
        elements = sth.get(f"/api/element/{urllib.parse.quote(vid)}/tree")["elements"]
        for path, codelist in item["codelists"].items():
            if codelist not in codelists:
                sys.exit(
                    f"{slug}: {path} links to codelist {codelist}, "
                    "which the manifest does not seed before it"
                )
            element = find_element(elements, path)
            sth.call(
                "PUT",
                f"/api/element/{urllib.parse.quote(element['id'])}/edit",
                {"codelists": [{"id": codelists[codelist]}]},
            )
            print(f"  {path} -> codelist {codelist}")


def find_element(elements: list[dict], path: str) -> dict:
    by_id = {e["id"]: e for e in elements}
    for e in elements:
        names, parent = [e["name"]], by_id.get(e.get("subOfId"))
        while parent is not None and parent.get("subOfId"):
            names.insert(0, parent["name"])
            parent = by_id.get(parent["subOfId"])
        if ".".join(names) == path and parent is not None:
            return e
    sys.exit(f"No element {path} in the imported message model")


def cmd_clean(sth: Sth, args) -> None:
    project = sth.project(args.project)
    specs = sth.specifications(project["id"])
    issues = sth.issues(project["id"])
    order = {t: i for i, t in enumerate(DELETE_ORDER)}
    specs.sort(key=lambda s: (order.get(s["type"], len(order)), s["slug"]))

    print(
        f"Project {project['slug']}: {len(specs)} specifications and {len(issues)} issues to delete"
    )
    for spec in specs:
        print(f"  {spec['type']:13} {spec['slug']}")
    for issue in issues:
        print(f"  issue #{issue['humanId']:<4} {issue['title'][:80]}")
    if not args.yes:
        print("Nothing deleted. Run again with --yes to delete these.")
        return

    failed = []
    for spec in specs:
        try:
            sth.call("DELETE", f"/api/specification/{urllib.parse.quote(spec['id'])}")
        except SthError as err:
            failed.append(str(err))
    for issue in issues:
        try:
            sth.call("DELETE", f"/api/issue/{urllib.parse.quote(issue['id'])}")
        except SthError as err:
            failed.append(str(err))

    left_specs, left_issues = sth.specifications(project["id"]), sth.issues(project["id"])
    print(
        f"Deleted. Left in {project['slug']}: "
        f"{len(left_specs)} specifications, {len(left_issues)} issues"
    )
    if failed or left_specs or left_issues:
        for f in failed:
            print(f"  failed: {f}", file=sys.stderr)
        sys.exit(1)


def seed_manifest(scenario_id: str) -> tuple[Path, dict]:
    scenario_file = SCENARIOS / f"{scenario_id}.json"
    if not scenario_file.exists():
        sys.exit(f"No scenario {scenario_id} in {SCENARIOS.relative_to(REPO)}")
    seeds = [
        s
        for s in json.loads(scenario_file.read_text()).get("sthSeed", [])
        if s.endswith("/seed.json")
    ]
    if not seeds:
        sys.exit(f"Scenario {scenario_id} has no seed.json in its sthSeed")
    path = SCENARIOS / seeds[0]
    return path.parent, json.loads(path.read_text())


def version_id(spec: dict, version: str) -> str:
    for v in spec.get("specVersions") or []:
        if v.get("version") == version:
            return v["id"]
    raise SthError(f"{spec.get('slug')} has no version {version}")


class Blank(string.Formatter):
    """Formats null as '-' and booleans as ja/nee, as the seed's descriptions are in Dutch."""

    def format_field(self, value, spec):
        if value is None:
            return "-"
        if isinstance(value, bool):
            return "ja" if value else "nee"
        return super().format_field(value, spec)


def describe(template: str | None, row: dict) -> str | None:
    return Blank().format(template, **row) if template else None


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--sth", default="http://localhost:8014", help="STH backend URL")
    p.add_argument("--account", default="admin", help="STH account id to act as (dev login)")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="list the projects")
    s = sub.add_parser("show", help="list a project's specifications and issues")
    s.add_argument("project", help="project slug")
    s = sub.add_parser("create", help="create a project")
    s.add_argument("project", help="slug of the new project")
    s.add_argument("--name", help="its name (default: the slug)")
    s.add_argument("--group", default="dataspace-simulator", help="slug of the owning STH group")
    s = sub.add_parser("seed", help="put a scenario's STH seed in a project")
    s.add_argument("project", help="project slug")
    s.add_argument("--scenario", required=True, help="scenario id, e.g. fpsl-planner")
    s = sub.add_parser("clean", help="delete every specification and issue in a project")
    s.add_argument("project", help="project slug")
    s.add_argument("--yes", action="store_true", help="really delete; without it, only list")
    args = p.parse_args()

    sth = Sth(args.sth, args.account)
    try:
        {
            "list": cmd_list,
            "show": cmd_show,
            "create": cmd_create,
            "seed": cmd_seed,
            "clean": cmd_clean,
        }[args.command](sth, args)
    except SthError as err:
        sys.exit(str(err))
    finally:
        sth.logout()


if __name__ == "__main__":
    main()
