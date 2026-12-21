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
| 2 | Get and configure | Agent (clone, `.env`), Manual (LLM access and keys) |
| 3 | Start and check | Agent |
| 4 | Participant for an agent client | Manual |
| 5 | Connect the agent client | Manual |
| 6 | Run a scenario | Agent |
| 7 | Reset and troubleshoot | Agent |

## 1. Prerequisites (Manual)

You install these yourself: they need admin rights or accounts.

- Docker with Compose (Docker Desktop, or Docker Engine plus the Compose plugin).
- git.
- Python 3 and [`uv`](https://docs.astral.sh/uv/). Needed for `scripts/gateway-participant.py`
  (standard library only) and for the agent's lint (`uv run ruff`).
- Node, only for the frontend lint and build.
- An LLM for the agent participant: a local Ollama (the default), or any OpenAI-compatible
  server. You need access to it, and an API key for a shared server.
- OpenCode v2, the agent client, logged in with a Copilot licence. See
  `docs/dev-setup-opencode-sth-mcp.md`, steps 3 to 5.
- Optional: a local Semantic Treehouse (STH) dev stack with `STH_MCP_ENABLED=1`. See that
  guide's step 1 and the STH documentation.

## 2. Get and configure

**Agent** (clone and `.env`). Prompt:

> Clone `WvandenBerg/dataspace-simulator`, copy `.env.example` to `.env`, and set
> `AGENT_LLM_BASE_URL` and `AGENT_LLM_MODEL` to the values I give you. Do not write any API key.

```bash
git clone git@github.com:WvandenBerg/dataspace-simulator.git
cd dataspace-simulator
cp .env.example .env
```

**Manual** (LLM and keys). Edit `.env`:

| Variable | Set to |
|---|---|
| `AGENT_LLM_BASE_URL` | The LLM's `/v1` URL. Default `http://host.docker.internal:11434/v1` is Ollama on the host. |
| `AGENT_LLM_MODEL` | A model the server offers. With Ollama, `ollama pull <model>` first. |
| `AGENT_LLM_API_KEY_HEADER`, `AGENT_LLM_API_KEY` | For a shared server only, e.g. `Authorization` and `Bearer <key>`. Leave both empty locally. |
| `STH_MCP_URL` | Only for `sth_*` tools: `http://host.docker.internal:8014/mcp` for a local STH. Empty means no `sth_*` tools. |

The API key is a secret: put it in `.env` yourself and do not let an agent read the file.

## 3. Start and check (Agent)

Prompt:

> In the repo, run `docker compose up -d --build`, then check the three health endpoints and
> report their output. Wait for them; do not change any files.

```bash
docker compose up -d --build
curl -s localhost:4001/api/health   # backend
curl -s localhost:4050/health       # agent: 503 until the LLM offers the model and the backend answers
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
python3 scripts/gateway-participant.py --participant <dataspace>::<node> [--sth]
```

- The token ends up in `~/.secrets/participant-<id>-token`. The participant is recorded in
  `secrets/gateway-participants.json`, with only the token's SHA-256.
- `--sth` also creates an STH account and token for the participant in a local STH dev stack.
  Add `--sth-maintainer-of <project slug>` to let it write specifications and mappings there.
- `secrets/` is mounted by `sim-gateway` alone. Anything that can read it can act as any
  participant in STH, so never mount it elsewhere, serve it, or hand it to an agent.
- No restart is needed: the gateway reads the file again when it changes. If you changed
  `STH_MCP_URL`, run `docker compose up -d --build sim-gateway`.

## 5. Connect the agent client (Manual)

Make an empty folder for the agent, a git repository, with an `opencode.jsonc` that adds the
gateway as a remote MCP server, denies every built-in tool, and allows only the gateway's tools:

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
    { "action": "gateway_*", "resource": "*", "effect": "allow" }
  ]
}
```

Start `opencode` in that folder, choose a Copilot model, and ask which tools it has: only
`gateway_*` tools (plus `gateway_sth_*` if the participant has an STH account). The checks and
pitfalls are in `docs/dev-setup-opencode-sth-mcp.md`.

## 6. Run a scenario (Agent)

Two ways. Prompt for the first:

> Start the agent run for dataspace `<id>` with `POST localhost:4050/run`, then follow it with
> `GET /run` and the sim-agent logs, and report the status and answer.

**Through the sim-agent** (the built-in agent, using the LLM from `.env`):

```bash
curl -s -X POST localhost:4050/run -H 'Content-Type: application/json' \
  -d '{"dataspaceId":"<id>"}'
curl -s localhost:4050/run                 # status, steps, answer
docker compose logs -f sim-agent
```

409 means a run is active or the dataspace has no agent. Stop with `POST :4050/run/stop`.

**Through OpenCode** (Manual: you drive it): start `opencode` in the agent folder from step 5
and give it its mission. Follow what it did through the gateway:

```bash
docker compose exec sim-gateway tail -f /data/gateway-calls.jsonl   # every tool call
```

## 7. Reset and troubleshoot (Agent)

- Reset one dataspace to its scenario: its menu in the sidebar, or
  `curl -s -X POST localhost:4001/api/dataspaces/<id>/reset`.
- Back to a clean first run: `docker compose down -v && docker compose up -d --build`. This
  deletes all data, but not `secrets/` or `~/.secrets`.

| Symptom | Cause and fix |
|---|---|
| `:4050/health` is 503 | The LLM or the backend does not answer, or the model is not offered. The response says which. Check `AGENT_LLM_*` in `.env`, that Ollama runs, and `docker compose ps`. |
| `:4060/health` is 503 | `sim-backend` does not answer yet; wait for startup. |
| 401 from the gateway | Missing or unknown token. Run step 4 again (it replaces the token) and check the `{file:...}` path in `opencode.jsonc`. Restart OpenCode after changing its config. |
| No `sth_*` tools | `STH_MCP_URL` is empty, or the participant was made without `--sth`, or STH has MCP off (`curl -i http://localhost:8014/mcp` must answer 401, not 404). Fix, then rebuild `sim-gateway`. |
| Creating or resetting a dataspace is very slow | Startup reindexing is still running; wait a few minutes. |
| A run ends after a restart | A run lives in `sim-agent`'s memory only; start it again. |
