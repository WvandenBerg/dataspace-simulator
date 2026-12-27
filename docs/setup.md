# Setup: from a clean machine to a running demo

This guide takes you in order from a clean machine to a running simulator with an agent run.
`README.md` stays the reference; this guide only says what to do, in which order, and who does it.

Each step is marked:

- **Agent**: you can give it to a coding agent, with the prompt shown. Never give an agent
  `secrets/` or `~/.secrets`; it must not read them.
- **Manual**: a person does it, because it involves an account, a token, a secret, an install
  with admin rights, or model access.

| # | Step | Who |
|---|---|---|
| 1 | Prerequisites | Manual |
| 2 | Get and configure | Agent (clone, `.env`), Manual (STH URL) |
| 3 | Start and check | Agent |
| 4 | Participant for an agent client | Manual |
| 5 | Connect the agent client | Manual |
| 6 | Run a scenario | Manual (an agent can read the log) |
| 7 | Reset and troubleshoot | Agent |

## 1. Prerequisites (Manual)

You install these yourself: they need admin rights or accounts.

- Docker with Compose (Docker Desktop, or Docker Engine plus the Compose plugin).
- git.
- Python 3 and [`uv`](https://docs.astral.sh/uv/). Needed for `scripts/gateway-participant.py`
  (standard library only) and for the agent's lint (`uv run ruff`).
- Node, only for the frontend lint and build.
- OpenCode v2, the agent client, logged in with a Copilot licence. See
  `docs/dev-setup-opencode-sth-mcp.md`, steps 3 to 5.
- A Semantic Treehouse (STH) with MCP enabled: a local dev stack with `STH_MCP_ENABLED=1`, or
  another STH instance you can reach. See that guide's step 1 and the STH documentation.
  For the write tools (`create_specification`, `import_linkml_message_model`,
  `add_codelist_entries`, `save_mapping`) it must be the STH build for the simulator
  (`dataspace-simulator-demo` branch) and have a project the participant can maintain.
- STH's LinkML web service, for `import_linkml_message_model`: STH reaches it through
  `STH_LINKML_SERVICE_ENDPOINT` in STH's own configuration. Without it that tool fails; see the
  STH documentation for starting the service.
- Only for the planner's pipeline (scenario `fpsl-pipeline`): message-translator,
  matching-service and sssom-to-jsonata, each from its own repository and running on the host.
  sssom-to-jsonata needs Node with pnpm and, with `LLM_PROVIDER=copilot`, a logged-in Copilot
  user. How to start them: `.github/skills/scenario-run/fpsl.md`, *The pipeline run*.

## 2. Get and configure

**Agent** (clone and `.env`). Prompt:

> Clone `WvandenBerg/dataspace-simulator` and copy `.env.example` to `.env`.

```bash
git clone git@github.com:WvandenBerg/dataspace-simulator.git
cd dataspace-simulator
cp .env.example .env
```

**Manual** (STH). Set `STH_MCP_URL` in `.env` to STH's MCP endpoint as the container sees it:
`http://host.docker.internal:8014/mcp` for a local STH, or the URL of another instance. The
agents need it for their `sth_*` tools.

**Manual** (pipeline, only for `fpsl-pipeline`). Set `MESSAGE_TRANSLATOR_URL`,
`MATCHING_SERVICE_URL` and `SSSOM_TO_JSONATA_URL` in `.env` to the three services as the
container sees them, e.g. `http://host.docker.internal:3000`, `:8001` and `:3100`. Empty: the
gateway offers no pipeline tools. Give the pipeline tools only to the planner
(`--pipeline` in step 4).

## 3. Start and check (Agent)

Prompt:

> In the repo, run `docker compose up -d --build`, then check the health endpoints and
> report their output. Wait for them; do not change any files.

```bash
docker compose up -d --build
curl -s localhost:4001/api/health   # backend
curl -s localhost:4060/health       # gateway: participants, backend, sth
```

Ports: 4000 UI, 4001 backend, 4030 Fuseki, 4040 validator, 4050 agent, 4060 gateway. Open
`http://localhost:4000` for the UI.

Startup work (reindexing the semantic store, refreshing the scenario hubs) keeps running for
minutes after every restart. Until it ends, creating or resetting a dataspace from a scenario is
slow. This is normal; wait.

## 4. Participant for an agent client (Manual)

This creates a token for one participant, which the agent client uses at the gateway. A person
runs it because it writes secrets:

```bash
python3 scripts/gateway-participant.py --participant <dataspace>::<node> --sth \
  --sth-maintainer-of <project slug>
```

- The token ends up in `~/.secrets/participant-<id>-token`. The participant is recorded in
  `secrets/gateway-participants.json`, with only the token's SHA-256.
- `--sth` also creates an STH account and token for the participant in a local STH dev stack.
  (For another STH instance, create the account and token there and put the token in the
  participant's entry in `secrets/gateway-participants.json` by hand.)
- `--sth-maintainer-of <project slug>` makes the account a maintainer of that STH project (it
  fails if the project does not exist). Without it the participant can read and open and
  comment on issues, but not create specifications, code list entries or mappings. Use a
  project that exists in your STH, e.g. `demo-playground`.
- `--pipeline` gives the participant the planner's pipeline tools: translating and matching
  other participants' released orders. Only for the planner in `fpsl-pipeline`.
- `secrets/` is mounted by `sim-gateway` alone. Anything that can read it can act as any
  participant in STH, so never mount it elsewhere, serve it, or hand it to an agent.
- No restart is needed: the gateway reads the file again when it changes. If you changed
  `STH_MCP_URL`, run `docker compose up -d --build sim-gateway`.

## 5. Connect the agent client (Manual)

Make an empty folder for the agent with `git init`, one per participant. Never clone or copy
another participant's folder: OpenCode groups folders with the same git history into one
project, and within a project one agent can prompt another's session and change its
automations. Add an `opencode.jsonc` that adds the gateway as a remote MCP server, denies
every built-in tool, and allows only the gateway's tools, OpenCode's automation tools, and
watching the gateway's events:

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "gateway": {
        "type": "remote",
        "url": "http://localhost:4060/mcp",
        "headers": { "Authorization": "Bearer {file:~/.secrets/participant-<id>-token}" }
      }
    }
  },
  "permissions": [
    { "action": "*", "resource": "*", "effect": "deny" },
    { "action": "gateway_*", "resource": "*", "effect": "allow" },
    // Lets the agent schedule prompts to itself. Shell and code automations stay refused,
    // since they need the denied shell and execute permissions.
    { "action": "automation_*", "resource": "*", "effect": "allow" },
    // Lets the agent list and watch the gateway's events (sth_issue_created,
    // sth_issue_commented), and nothing from another MCP server.
    { "action": "opencode_list_mcp_events", "resource": "gateway", "effect": "allow" },
    { "action": "opencode_watch_mcp_event", "resource": "gateway", "effect": "allow" }
  ]
}
```

Start `opencode` in that folder, choose a Copilot model, and ask which tools it has: only
`gateway_*` tools, `gateway_sth_*` and `automation_*`. The checks and
pitfalls are in `docs/dev-setup-opencode-sth-mcp.md`.

## 6. Run a scenario

**With the skill**: for a whole run with several agents, ask your coding agent to use the skill
in `.github/skills/scenario-run/`. It walks you through steps 4 to 7 for every participant:
an STH project, fresh or cleaned and seeded (`scripts/sth-project.py`), the agent folders
(`scripts/agent-run.py setup`), the starting prompts, what to watch, and stopping the
automations and exporting the sessions (`agent-run.py stop` and `export`). The rest of this
section is what it does, by hand.

**Manual**: you drive the agent. Start `opencode` in the agent folder from step 5
and give it its mission. Follow what it did through the gateway (an **Agent** can read this log):

```bash
docker compose exec sim-gateway tail -f /data/gateway-calls.jsonl   # every tool call
```

**Scheduled work**: the agent can wake itself later. Put it in the mission, e.g. *"Every 30
minutes until 17:00, check Semantic Treehouse for new issues on our specifications and respond
to them."* The agent creates an automation that sends that prompt to its own session (it may try a code
automation first; that is refused and it falls back to a prompt); ask it
to list, pause or delete what it scheduled. Automations live in OpenCode's background service,
so they fire with the TUI closed and after a restart, but not while the service is stopped or
the machine sleeps. Each run is a full model turn on your Copilot licence: prefer long
intervals and an end time. List them all with `opencode api GET /api/experimental/automation`.

**Reacting to new issues**: instead of checking on a timer, the agent can be woken when an
issue is opened in STH. Tell it, once: *"Create an automation named new-sth-issues, triggered
by the gateway event sth_issue_created, that prompts this session: A new issue was created in
Semantic Treehouse. Handle it as AGENTS.md says."* Put in the folder's `AGENTS.md` what
handling means, e.g. read the issue with `gateway_sth_get_issue`, decide whether this
participant has something to add, and if so comment once with `gateway_sth_add_issue_comment`.
The event names only the issue (`issue_id`, `number`), never its text, and only issues another
account opened and the participant's STH account can see. It arrives within
`GATEWAY_EVENTS_POLL_S` (30 s). Each issue costs every watching agent one model turn.

**Reacting to replies**: to carry on a conversation, add a second automation, *"named
sth-issue-comments, triggered by the gateway event sth_issue_commented, that prompts this
session: Someone commented on an issue in Semantic Treehouse. Handle it as AGENTS.md says."*
The event adds the comment's id (`comment_id`); the agent reads the issue and its comments
with `gateway_sth_get_issue`. Its own comments do not wake it, but another agent's reply does,
so two watching agents can answer each other. The gateway refuses an agent's comment once an
issue has 25 comments (`GATEWAY_MAX_ISSUE_COMMENTS`); well before that, say in `AGENTS.md`
when to stop, e.g. reply only with something new, never only to thank or agree, and at most a
few times per issue without a person's comment in between.

The mission is in the scenario file, under `agents` (e.g. `backend/scenarios/fpsl.json`): copy it
into OpenCode as your first message, so every run starts from the same text. Nothing reads that
list for you: the gateway only knows which participant a token belongs to, so step 4 works for any
participant, with or without an agent in the scenario. If participants have an `expertKnowledge`
file, keep those at hand: when the agent asks something only a participant's people would know, you
answer as that participant's expert, from its file.

## 7. Reset and troubleshoot (Agent)

- Reset one dataspace to its scenario: its menu in the sidebar, or
  `curl -s -X POST localhost:4001/api/dataspaces/<id>/reset`.
- Empty an STH project after a run, keeping the project: `python3 scripts/sth-project.py clean
  <slug>` lists what it would delete; add `--yes` to delete it. Then `seed <slug> --scenario
  <id>` puts the scenario's STH seed back. It works only against a local dev STH.
- Stop a run's automations: `python3 scripts/agent-run.py stop <run>` (pauses them;
  `--delete` deletes them), or `opencode api GET /api/experimental/automation` to see them all.
- Back to a clean first run: `docker compose down -v && docker compose up -d --build`. This
  deletes all data, but not `secrets/` or `~/.secrets`.

| Symptom | Cause and fix |
|---|---|
| `:4060/health` is 503 | `sim-backend` does not answer yet; wait for startup. |
| 401 from the gateway | Missing or unknown token. Run step 4 again (it replaces the token) and check the `{file:...}` path in `opencode.jsonc`. Restart OpenCode after changing its config. |
| STH write tools are refused or missing | The participant is not a maintainer of the project (run step 4 again with `--sth-maintainer-of`), or STH is not the simulator build. |
| `import_linkml_message_model` fails | STH's LinkML web service is not running or `STH_LINKML_SERVICE_ENDPOINT` is not set in STH. |
| No `sth_*` tools | `STH_MCP_URL` is empty or wrong, the participant was made without `--sth`, or STH has MCP off (`curl -i http://localhost:8014/mcp` must answer 401, not 404). Fix, then rebuild `sim-gateway`. |
| Creating or resetting a dataspace is very slow | Startup reindexing is still running; wait a few minutes. |
