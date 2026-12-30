#!/usr/bin/env python3
"""Prepare, stop and save the OpenCode agents of one scenario run.

    python3 scripts/agent-run.py setup fpsl-run-3 --dataspace <id> --scenario fpsl \
        --project fpsl-run-3 \
        container-planner=.github/skills/scenario-run/fpsl/planner.AGENTS.md \
        altrava=.github/skills/scenario-run/fpsl/haulier.AGENTS.md
    python3 scripts/agent-run.py status fpsl-run-3
    python3 scripts/agent-run.py stop fpsl-run-3            # pauses the run's automations
    python3 scripts/agent-run.py stop fpsl-run-3 --delete   # deletes them
    python3 scripts/agent-run.py export fpsl-run-3

- setup: makes one folder per participant, <sandbox>/<run>/<participant>, each its own `git
  init` (never a copy: OpenCode treats folders with one git history as one project, in which
  agents can reach each other's sessions). In it: AGENTS.md from the participant's template,
  opencode.jsonc from .github/skills/scenario-run/templates/, and, if the participant owns a
  data product with content in the scenario, that content in data/, the only file it may
  read. Templates use {{name}}, {{project}}, {{data_file}}, {{participant}} and
  {{dataspace}}. Records the run in .local/runs/<run>/run.json. Refuses a folder that exists.
  The participant's gateway token is made by scripts/gateway-participant.py, which a person
  runs; setup only warns if it is missing.
- status: the run's automations and sessions.
- stop: pauses (or, with --delete, deletes) every OpenCode automation in the run's folders.
- export: saves every OpenCode session of the run's folders, as JSON and as a readable
  transcript, with the folders' AGENTS.md and opencode.jsonc, the gateway's call log for
  the run's dataspace, and the run's STH project (sth-project.py export, in sth/), in
  .local/runs/<run>/. Run it again to refresh.

Needs `opencode` on the PATH and, for export, a running sim-gateway and a local dev STH. Only
the standard library.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCENARIOS = REPO / "backend" / "scenarios"
RUNS = REPO / ".local" / "runs"
CONFIG_TEMPLATE = REPO / ".github" / "skills" / "scenario-run" / "templates" / "opencode.jsonc"
MAX_TOOL_OUTPUT = 6000


def cmd_setup(args) -> None:
    run_file = RUNS / args.run / "run.json"
    if run_file.exists():
        sys.exit(
            f"Run {args.run} exists already ({run_file.relative_to(REPO)}). Choose another name."
        )
    scenario = json.loads((SCENARIOS / f"{args.scenario}.json").read_text())
    nodes = {p["id"]: p for p in scenario["participants"]}
    assets = {a["ownerId"]: a for a in scenario.get("assets", []) if a.get("contentFile")}
    # The real path: OpenCode does not find the config of a folder reached through a symlink.
    sandbox = args.sandbox.expanduser().resolve() / args.run

    plan = []
    for item in args.participants:
        pid, _, template = item.partition("=")
        if pid not in nodes:
            sys.exit(
                f"No participant {pid} in scenario {args.scenario}. There are: {', '.join(nodes)}"
            )
        if not template or not Path(template).is_file():
            sys.exit(f"{item}: give the participant's AGENTS.md template as {pid}=<file>")
        if (sandbox / pid).exists():
            sys.exit(f"{sandbox / pid} exists already.")
        plan.append((pid, Path(template)))

    participants = []
    for pid, template in plan:
        folder = sandbox / pid
        folder.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(folder)], check=True)
        asset = assets.get(pid)
        data_file = asset["fileName"] if asset else ""
        if asset:
            (folder / "data").mkdir()
            shutil.copy2(SCENARIOS / asset["contentFile"], folder / "data" / data_file)
        slug = re.sub(r"[^a-z0-9]+", "-", f"{args.dataspace}::{pid}".lower()).strip("-")
        token_file = f"~/.secrets/participant-{slug}-token"
        values = {
            "name": nodes[pid]["name"],
            "participant": pid,
            "project": args.project,
            "dataspace": args.dataspace,
            "data_file": data_file,
            "gateway": args.gateway,
            "token_file": token_file,
            "read_rule": (
                ",\n    // Only its own data: glob, grep and edit stay denied.\n"
                f'    {{ "action": "read", "resource": "data/{data_file}", "effect": "allow" }}'
                if data_file
                else ""
            ),
        }
        (folder / "AGENTS.md").write_text(fill(template.read_text(), values))
        (folder / "opencode.jsonc").write_text(fill(CONFIG_TEMPLATE.read_text(), values))
        token_ok = Path(token_file).expanduser().exists()
        participants.append(
            {
                "id": pid,
                "name": nodes[pid]["name"],
                "folder": str(folder),
                "template": str(template),
            }
        )
        print(f"{pid:20} {folder}" + ("" if token_ok else f"   (no token yet: {token_file})"))

    run_file.parent.mkdir(parents=True, exist_ok=True)
    run = {
        "run": args.run,
        "created": now(),
        "dataspace": args.dataspace,
        "scenario": args.scenario,
        "sthProject": args.project,
        "sandbox": str(sandbox),
        "participants": participants,
    }
    run_file.write_text(json.dumps(run, indent=2, ensure_ascii=False) + "\n")
    print(f"Run recorded in {run_file.relative_to(REPO)}")


def cmd_status(args) -> None:
    run = load_run(args.run)
    for a in run_automations(run):
        print(
            f"automation {a['name']:22} {a['status']:8} runs {a.get('runCount', 0):<4} "
            f"{a['directory']}"
        )
    for p in run["participants"]:
        sessions = list_sessions(Path(p["folder"]))
        print(
            f"{p['id']:20} {len(sessions)} session(s)"
            + "".join(f"\n  {sid} {title}" for sid, title in sessions)
        )


def cmd_stop(args) -> None:
    run = load_run(args.run)
    automations = run_automations(run)
    if not automations:
        print("No automations in this run's folders.")
    for a in automations:
        if args.delete:
            opencode_api("DELETE", f"/api/experimental/automation/{a['id']}")
            print(f"deleted {a['name']} in {a['directory']}")
        elif a["status"] != "paused":
            opencode_api("POST", f"/api/experimental/automation/{a['id']}/pause")
            print(f"paused  {a['name']} in {a['directory']}")
        else:
            print(f"paused already: {a['name']} in {a['directory']}")
    left = [a for a in run_automations(run) if args.delete or a["status"] != "paused"]
    if left:
        sys.exit(
            f"{len(left)} automation(s) still {'there' if args.delete else 'active'}: "
            f"{[a['name'] for a in left]}"
        )


def cmd_export(args) -> None:
    run = load_run(args.run)
    out = RUNS / args.run
    index = [
        f"# Run {args.run}\n",
        f"Dataspace `{run['dataspace']}`, scenario `{run['scenario']}`, "
        f"STH project `{run['sthProject']}`. Exported {now()}.\n",
    ]

    for p in run["participants"]:
        pid, folder = p["id"], Path(p["folder"])
        dest = out / pid
        dest.mkdir(parents=True, exist_ok=True)
        for f in ("AGENTS.md", "opencode.jsonc"):
            if (folder / f).exists():
                shutil.copy2(folder / f, dest / f)
        index.append(
            f"\n## {pid}\n\n| Session | Title | Created | Messages | Cost |\n|---|---|---|---|---|"
        )
        for sid, title in list_sessions(folder):
            data = json.loads(run_cmd(["opencode", "session", "export", sid], folder))
            info = data["info"]
            created = stamp(info["time"]["created"])
            base = f"{created.replace(':', '').replace(' ', '_')}_{sid}"
            (dest / f"{base}.json").write_text(json.dumps(data, indent=2, ensure_ascii=False))
            (dest / f"{base}.md").write_text(transcript(pid, title, data))
            index.append(
                f"| [{sid}]({pid}/{base}.md) | {title} | {created} | "
                f"{len(data['messages'])} | {info.get('cost', 0):.2f} |"
            )

    log = gateway_log(run["dataspace"])
    (out / "gateway-calls.jsonl").write_text(log)
    index.append(
        f"\n## Gateway\n\n`gateway-calls.jsonl`: {log.count(chr(10))} calls in this dataspace.\n"
    )

    sth = subprocess.run(
        [
            sys.executable,
            str(REPO / "scripts" / "sth-project.py"),
            "export",
            run["sthProject"],
            str(out / "sth"),
        ],
        capture_output=True,
        text=True,
    )
    if sth.returncode == 0:
        index.append(
            f"\n## Semantic Treehouse\n\n[`sth/`](sth/README.md): the specifications and issues "
            f"in STH project `{run['sthProject']}` at the time of this export.\n"
        )
    else:
        problem = (sth.stderr or sth.stdout).strip()
        print(f"STH project not exported: {problem}", file=sys.stderr)
        index.append(f"\n## Semantic Treehouse\n\nNot exported: {problem}\n")
    (out / "README.md").write_text("\n".join(index) + "\n")
    print(out)


def load_run(name: str) -> dict:
    path = RUNS / name / "run.json"
    if not path.exists():
        known = sorted(p.parent.name for p in RUNS.glob("*/run.json"))
        sys.exit(f"No run {name}. Known runs: {', '.join(known) or 'none'}")
    return json.loads(path.read_text())


def run_automations(run: dict) -> list[dict]:
    folders = {str(Path(p["folder"]).resolve()) for p in run["participants"]}
    data = opencode_api("GET", "/api/experimental/automation")
    items = data.get("data", data) if isinstance(data, dict) else data
    return [a for a in items if str(Path(a.get("directory", "")).resolve()) in folders]


def opencode_api(method: str, path: str):
    raw = run_cmd(["opencode", "api", method, path], REPO)
    return json.loads(raw) if raw.strip() else {}


def list_sessions(folder: Path) -> list[tuple[str, str]]:
    rows = [
        line.split("\t") for line in run_cmd(["opencode", "session", "list"], folder).splitlines()
    ]
    return [(r[0], r[1] if len(r) > 1 else "") for r in rows if r and r[0].startswith("ses_")]


def transcript(pid: str, title: str, data: dict) -> str:
    info = data["info"]
    model = info.get("model", {})
    lines = [
        f"# {pid}: {title}\n",
        f"Session `{info['id']}`, created {stamp(info['time']['created'])}, "
        f"model {model.get('providerID')}/{model.get('id')}, cost {info.get('cost', 0):.2f}, "
        f"outcome {info.get('outcome')}.\n",
    ]
    for m in data["messages"]:
        t = stamp(m.get("time", {}).get("created"))
        kind = m["type"]
        if kind == "user":
            src = " (automation)" if m.get("metadata") else ""
            lines.append(f"\n---\n\n## User{src} · {t}\n\n{m.get('text', '').strip()}\n")
        elif kind == "system":
            lines.append(
                f"\n> **System** · {t}: {m.get('description') or ''} {m.get('text', '')}".rstrip()
                + "\n"
            )
        elif kind == "compaction":
            lines.append(f"\n> **Compaction** · {t}\n>\n> {m.get('summary', '')}\n")
        elif kind == "assistant":
            for c in m.get("content") or []:
                if c["type"] == "text" and c.get("text", "").strip():
                    lines.append(f"\n### Assistant · {t}\n\n{c['text'].strip()}\n")
                elif c["type"] == "reasoning" and c.get("text", "").strip():
                    lines.append(
                        f"\n<details><summary>Reasoning</summary>\n\n{c['text'].strip()}\n\n</details>\n"
                    )
                elif c["type"] == "tool":
                    lines.append(tool_block(c))
    return "\n".join(lines)


def tool_block(c: dict) -> str:
    state = c.get("state", {})
    status = state.get("status")
    args = json.dumps(state.get("input", {}), indent=2, ensure_ascii=False)
    if status == "error":
        result = state.get("error", "")
    else:
        result = "\n".join(
            x.get("text", "") for x in state.get("content", []) if isinstance(x, dict)
        )
    if len(result) > MAX_TOOL_OUTPUT:
        result = (
            result[:MAX_TOOL_OUTPUT]
            + f"\n… ({len(result) - MAX_TOOL_OUTPUT} more characters in the .json)"
        )
    return (
        f"\n**Tool `{c.get('name')}`** ({status})\n\n```json\n{args}\n```\n\n"
        f"<details><summary>Result</summary>\n\n```\n{result}\n```\n\n</details>\n"
    )


def gateway_log(dataspace: str) -> str:
    # By label, not `docker compose exec`, which only finds the stack of the folder it runs in.
    names = run_cmd(
        [
            "docker",
            "ps",
            "--filter",
            "label=com.docker.compose.service=sim-gateway",
            "--format",
            "{{.Names}}",
        ],
        REPO,
    ).split()
    if len(names) != 1:
        sys.exit(f"Expected one running sim-gateway container, found {names or 'none'}")
    raw = run_cmd(["docker", "exec", names[0], "cat", "/data/gateway-calls.jsonl"], REPO)
    return "".join(
        line + "\n" for line in raw.splitlines() if json_field(line, "dataspaceId") == dataspace
    )


def json_field(line: str, key: str):
    try:
        return json.loads(line).get(key)
    except ValueError:
        return None


def fill(template: str, values: dict) -> str:
    text = re.sub(
        r"\{\{(\w+)\}\}",
        lambda m: values[m.group(1)] if m.group(1) in values else m.group(0),
        template,
    )
    left = sorted(set(re.findall(r"\{\{(\w+)\}\}", text)))
    if left:
        sys.exit(f"Unknown placeholder(s) in a template: {', '.join(left)}")
    return text


def run_cmd(cmd: list[str], cwd: Path) -> str:
    try:
        return subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, check=True).stdout
    except FileNotFoundError:
        sys.exit(f"{cmd[0]} is not on the PATH")
    except subprocess.CalledProcessError as err:
        sys.exit(f"{' '.join(cmd)} failed in {cwd}: {err.stderr.strip()[:500]}")


def stamp(ms) -> str:
    return datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d %H:%M:%S") if ms else ""


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("setup", help="make the participants' agent folders")
    s.add_argument("run", help="name of the run, e.g. fpsl-2026-12-23")
    s.add_argument("participants", nargs="+", help="<participant id>=<AGENTS.md template>")
    s.add_argument("--dataspace", required=True, help="dataspace id")
    s.add_argument("--scenario", required=True, help="the dataspace's scenario id")
    s.add_argument("--project", required=True, help="slug of the run's STH project")
    s.add_argument(
        "--sandbox", type=Path, default=Path("~/agent-sandbox"), help="parent of the run's folders"
    )
    s.add_argument("--gateway", default="http://localhost:4060/mcp", help="the gateway's MCP URL")
    for name, text in (
        ("status", "list the run's automations and sessions"),
        ("stop", "pause the run's automations"),
        ("export", "save the run's sessions and gateway log"),
    ):
        s = sub.add_parser(name, help=text)
        s.add_argument("run", help="name of the run")
        if name == "stop":
            s.add_argument("--delete", action="store_true", help="delete them instead of pausing")
    args = p.parse_args()
    {"setup": cmd_setup, "status": cmd_status, "stop": cmd_stop, "export": cmd_export}[
        args.command
    ](args)


if __name__ == "__main__":
    main()
