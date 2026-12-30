---
name: scenario-run
description: Talk a user through running an agent scenario of the dataspace simulator with OpenCode agents and Semantic Treehouse (STH), such as the FPSL scenario. Use when the user wants to set up, start, watch, stop, export or reset a scenario run, seed or clean an STH project for one, or give participants an OpenCode agent.
---

# Run an agent scenario

You guide the user through one run: participants of a simulator dataspace, each driven by an
OpenCode agent, working together in a Semantic Treehouse (STH) project. You do the steps you
can, and tell the user exactly what to do for the rest. Go phase by phase. At each phase,
say what you are about to do, do it or hand it over, check the result, and only then go on.

Scenario guides, read the one for the user's scenario before you start:

| Scenario | Guide |
|---|---|
| `fpsl`, `fpsl-pipeline` | [`fpsl.md`](fpsl.md) |

A scenario without a guide can still be run with this file, but has no `AGENTS.md`
templates: write them with the user first, after the FPSL ones.

## Rules

- **Never read `secrets/` or `~/.secrets`, and never run `scripts/gateway-participant.py`.**
  It writes the participants' tokens; the user runs it. You may check that a token file
  exists (`test -f`), nothing more.
- **Deleting needs the user's yes for that exact list.** Run `scripts/sth-project.py clean`
  without `--yes` first, show the user what it would delete, and ask. The same for deleting
  a dataspace, automations or folders. Never clean an STH project the user did not name for
  this, and never one that holds work of others.
- The model turns are the user's: starting OpenCode and choosing a model is theirs.
- Keep `.local/runs/<run>/run.json` (written by `scripts/agent-run.py setup`) as the record
  of the run: dataspace, scenario, STH project, participants and folders. Read it when the
  user comes back to finish or reset a run.
- Prefer the scripts over hand-made API calls. If one fails, show its message and stop.

## The tools

| What | How |
|---|---|
| Inventory of STH | `python3 scripts/sth-project.py list` and `show <project>` |
| New STH project | `python3 scripts/sth-project.py create <slug> --name "<name>"` |
| Seed it | `python3 scripts/sth-project.py seed <slug> --scenario <scenario id>` |
| Save its content | `python3 scripts/sth-project.py export <slug> <folder>` (`agent-run.py export` does it for the run) |
| Empty it | `python3 scripts/sth-project.py clean <slug>`, then with `--yes` |
| Agent folders | `python3 scripts/agent-run.py setup <run> ...` |
| Automations, sessions | `python3 scripts/agent-run.py status <run>` |
| Stop | `python3 scripts/agent-run.py stop <run>` (pauses; `--delete` deletes) |
| Save the run | `python3 scripts/agent-run.py export <run>` |
| Replay its STH for others | `scripts/sth-replay.py`, see `sth-replay/README.md` |
| Participant tokens | `scripts/gateway-participant.py`: **the user** runs it |

`sth-project.py` logs in to a *local dev* STH as `admin` through its dev login; it does not
work against another STH. Each script's docstring explains it in full.

## Phase 0: what does the user want?

Ask: set up a new run, finish a running one, or reset after one. List the known runs with
`ls .local/runs/*/run.json`. For finish or reset, go to phase 6 or 7.

For a new run, agree on:

- the scenario (`curl -s localhost:4001/api/scenarios`), and read its guide;
- a run name, e.g. `fpsl-2027-01-12`: it names the agent folders and the export;
- which participants get an agent (the guide proposes line-ups).

## Phase 1: services

Check, and fix what fails before going on:

```bash
docker compose ps                                  # simulator containers
curl -s localhost:4001/api/health                  # backend
curl -s localhost:4060/health                      # gateway: "sth":"ok" is needed
curl -s -o /dev/null -w '%{http_code}\n' localhost:8014/mcp   # STH MCP: 401 is right
curl -s localhost:8015/health                      # STH's LinkML service, for message models
curl -s -o /dev/null -w '%{http_code}\n' localhost:4200       # STH UI
opencode --version                                 # v2 with automations
```

- Simulator down: `docker compose up -d --build`. `sim-agent` (4050) is not needed for
  OpenCode agents. After a restart, startup work runs for minutes; creating a dataspace is
  slow until it ends.
- STH, its LinkML service or MCP down: the user starts them from the `semantic-treehouse`
  checkout (see `docs/dev-setup-opencode-sth-mcp.md`). `STH_MCP_URL` in `.env` must reach it.
- Gateway `"sth"` not ok: see the troubleshooting table in `docs/setup.md`, section 7.

## Phase 2: dataspace

Ask: a new dataspace, or reset an existing one of this scenario?

- **New**: `curl -s -X POST localhost:4001/api/dataspaces -H 'Content-Type: application/json'
  -d '{"name":"<name>","scenarioId":"<scenario>"}'`. Note the returned `dataspace.id`.
  Participants need new tokens, as tokens belong to one dataspace.
- **Reset**: `curl -s -X POST localhost:4001/api/dataspaces/<id>/reset` puts its assets back
  as the scenario has them. Tokens stay valid; the user may still run phase 4's commands
  again to be sure.

Check with `curl -s localhost:4001/api/dataspaces`. The UI shows it at `localhost:4000`.

## Phase 3: STH project

Show the user `sth-project.py list` and ask: a **fresh project** or **clean an old one**?

| | Fresh project | Clean an old one |
|---|---|---|
| What | `create <new slug>`, then `seed` | `clean <slug>` (dry run, then `--yes`), then `seed` |
| Keeps | Earlier runs' work, for comparison | Nothing: every specification and issue goes |
| Costs | A new slug in every command and in the agents' `AGENTS.md`; tokens must name it | The earlier run's STH work, unless exported |
| Choose when | You want to compare runs, or the old project has work of others | The project is a scratch project of earlier runs |

Specification slugs are unique across all of STH, so `seed` names each seed specification
`<project>-<name>` (for example `fpsl-run-3-universal-order`), and the agents are told to
prefix theirs the same way. Seeding twice is safe; specifications already there are kept. If a seed stopped halfway, for
example because the LinkML service was down, the next seed says which specification is
incomplete: clean the project (with the user's go-ahead) and seed again.

After seeding, `show <project>` must list the scenario's seed (the guide says what), and no
issues.

## Phase 4: participants and their folders

1. For each participant with an agent, the **user** runs, in the repository:

   ```bash
   python3 scripts/gateway-participant.py --participant <dataspace>::<participant> \
     --sth --sth-maintainer-of <project>
   ```

   Give them the exact commands, one per participant. It makes the gateway token, the STH
   account `agent-<dataspace>-<participant>` and makes it maintainer of the project.
2. You run `scripts/agent-run.py setup` with the run name, dataspace, scenario, project, and
   per participant `<id>=<AGENTS.md template>` from the guide. It makes
   `~/agent-sandbox/<run>/<participant>/` with `AGENTS.md`, `opencode.jsonc`, the
   participant's own data in `data/`, and its own `git init`. It warns about a token that is
   missing: then step 1 was not done for that participant.
3. Read one generated `AGENTS.md` back to the user, so they know what the agents are told.

## Phase 5: start the agents

The user does this, one terminal per agent, in the order the guide gives (agents that wait
for issues first, the one that opens them last):

1. `cd ~/agent-sandbox/<run>/<participant> && opencode`, and choose the model.
2. Check: ask the agent which tools it has. It must have `gateway_*` and `gateway_sth_*`
   tools, and no shell or edit. If not, see `docs/setup.md`, section 7.
3. Paste the starting prompt from the guide, in that same session.
4. **Keep that session.** Its automations prompt this session; a new session in the folder
   is not woken. To talk to the agent later, use this session.

Then check with `python3 scripts/agent-run.py status <run>` that each agent has its
automations, active.

## Phase 6: watch, then finish

Tell the user where to look:

| Where | What you see |
|---|---|
| Each agent's OpenCode terminal | Its reasoning and tool calls; a prompt "A new issue was created…" or "Someone commented…" when an automation wakes it |
| STH UI `localhost:4200`, the project | Specifications appearing, with their versions; mappings |
| STH UI, Issues, filtered on the project | The conversation between the agents: who asks what, who answers |
| `docker compose exec sim-gateway tail -f /data/gateway-calls.jsonl` | Every tool call any agent makes: participant, tool, arguments and result; refusals show here first |
| Simulator UI `localhost:4000`, the dataspace | The participants and their data products; agents that consume data show here |
| `scripts/agent-run.py status <run>` | Automations: active or paused, how often each fired |

Signs that something is stuck: no gateway calls for minutes while an issue waits; an agent
answering an issue that is not addressed to it, again and again; an agent that asks the user
a question in its terminal (answer it, or tell it to decide itself, as its `AGENTS.md` says);
repeated refusals in the gateway log.

When the user says the run is done:

1. `python3 scripts/agent-run.py stop <run>`: pauses every automation of the run's folders,
   so no new issue wakes them. Check that `status` shows them all paused.
2. The user closes the OpenCode terminals.
3. `python3 scripts/agent-run.py export <run>`: saves every session as JSON and a readable
   transcript, the folders' `AGENTS.md` and `opencode.jsonc`, the gateway's calls in the
   dataspace, and the STH project's specifications and issues (in `sth/`), in
   `.local/runs/<run>/`. Export before cleaning the STH project. Show the user its `README.md`. `.local/` is not
   committed; zip it to share.
4. If others should browse the run's STH project as it was during the run, offer a replay:
   `sth-replay/README.md`. It needs the project as the run left it, so make it before phase 7.

## Phase 7: reset

Ask which parts the user wants, and confirm each:

1. **Automations**: `agent-run.py stop <run> --delete`, so a later run's issues never wake
   an old session. Export first if that is still wanted.
2. **STH project**: if a replay is wanted and not made yet (phase 6), make it first. Then
   `sth-project.py clean <project>`, show the list, and on yes run it with `--yes`. Then `seed` again if the next run uses the same project. A fresh project for the
   next run leaves this one as it is.
3. **Dataspace**: `curl -s -X POST localhost:4001/api/dataspaces/<id>/reset`, or delete it
   with `curl -s -X DELETE localhost:4001/api/dataspaces/<id>`.
4. **Agent folders**: `~/agent-sandbox/<run>/`. Delete them only after the export, and only
   on the user's yes. The OpenCode sessions stay in OpenCode's own store.
5. **Tokens**: a participant's gateway token stays valid until phase 4's command runs again
   for it, or the user removes its entry from `secrets/gateway-participants.json`. Tell the
   user; do not edit that file yourself.
