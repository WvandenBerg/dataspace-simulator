# Developing and testing agents: OpenCode + MCP

How to set up an AI agent that talks to our own MCP servers: the participant and STH gateway
(`sim-gateway`). Tested on 11-12-2026 under WSL
(Ubuntu) against a local STH.

Setting up the whole simulator with an agent? Follow `docs/setup.md`; it uses this guide for
OpenCode (steps 3 to 5). Steps 1 and 2 here (an admin STH token, STH wired straight into
OpenCode) are for testing STH directly. With the gateway, `scripts/gateway-participant.py --sth`
makes a per-participant STH account and token instead.

You only need STH (steps 1 and 2) to work on the STH side. For the gateway, skip to step 3.

## Why OpenCode

Our organisation disables MCP in the GitHub Copilot clients (VS Code, Copilot CLI). OpenCode is
an open-source agent harness (MIT) that logs in with the same GitHub Copilot licence and does
support MCP. This is a deliberate, risk-based choice, shared openly with ALM: only our own local
MCP servers, synthetic data, and every built-in tool switched off (see step 4).

## 1. Optional: local STH with MCP enabled

1. In the `semantic-treehouse` repo, set `STH_MCP_ENABLED=1` in `.env`.
2. Start the dev stack: `docker compose --profile=dev up -d`. The backend listens on
   `http://localhost:8014`, the MCP server on `http://localhost:8014/mcp`.
3. Check: `curl -i http://localhost:8014/mcp` must answer **401** with a `WWW-Authenticate`
   header. A 404 means MCP is still off.

## 2. Optional: an STH token for your agent

STH's MCP server accepts a personal access token as `Authorization: Bearer <token>`. Its OAuth
flow needs a public https client identity, which a local setup doesn't have, so we put a token
straight into the local dev database. STH only stores the token's SHA-256 hash.

```bash
ACCOUNT=admin   # an account id; list them with: SELECT id FROM account
mkdir -p ~/.secrets && chmod 700 ~/.secrets
RAW=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
( umask 077; printf %s "$RAW" > ~/.secrets/sth-$ACCOUNT-token )
HASH=$(printf %s "$RAW" | sha256sum | cut -d' ' -f1)
ID="OAuthToken_$(python3 -c 'import uuid; print(uuid.uuid4())')"
docker exec semantic-treehouse-backend-dev-1 bin/console dbal:run-sql \
  "INSERT INTO oAuthToken (id, name, tokenHash, accountId, createdAt, expiresAt)
   VALUES ('$ID', 'OpenCode local', '$HASH', '$ACCOUNT', NOW(), NOW() + INTERVAL 30 DAY)"
```

Only for a local dev database. Each agent (participant) later gets its own STH account and token,
so its edits in STH are attributed to it.

## 3. Install OpenCode v2 and log in

```bash
npm install -g @opencode/cli     # v2. Not "opencode-ai": that is v1, with another config format
opencode --version               # 2.x
opencode auth login              # choose GitHub Copilot, then GitHub.com; use your enterprise account
opencode auth list               # GitHub Copilot must be listed
```

## 4. A folder per agent

Each agent gets its own empty folder. OpenCode v2 only reads a project config inside a git
repository, so make it one. Never put the scenario files or the simulator repo in it.

```bash
mkdir -p ~/agent-sandbox/sth-test && cd ~/agent-sandbox/sth-test && git init -q
```

`opencode.jsonc`:

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "sth": {
        "type": "remote",
        "url": "http://localhost:8014/mcp",
        "headers": { "Authorization": "Bearer {file:~/.secrets/sth-admin-token}" }
      }
    }
  },
  // Deny everything, then allow only the MCP tools of server "sth". The last matching rule wins.
  "permissions": [
    { "action": "*", "resource": "*", "effect": "deny" },
    { "action": "sth_*", "resource": "*", "effect": "allow" }
  ]
}
```

Why deny everything: denying only `read`, `shell` and `webfetch` is not enough. In our first
test the agent read a file with `grep` (pattern `^`) and listed the folder with `glob`. Denying
`*` also switches off Code Mode (`execute`), so each MCP call shows up as a separate step.

For the gateway, without STH: use a server `gateway` instead of `sth`, with the participant's
token, and allow `gateway_*`:

```jsonc
"gateway": {
  "type": "remote",
  "url": "http://localhost:4060/mcp",
  "headers": { "Authorization": "Bearer {file:~/.secrets/participant-<id>-token}" }
}
```

To call gateway tools by hand, without a model, use MCP Inspector:
`npx @modelcontextprotocol/inspector`.

## 5. Start and check

```bash
cd ~/agent-sandbox/sth-test && opencode
```

1. `/models`: choose a Copilot model (e.g. Claude Sonnet or Opus).
2. Ask *"Which tools do you have?"*: only `sth_*` tools.
3. Ask something only the MCP server can answer, e.g. *"Which specifications are in Semantic
   Treehouse?"* (a call to `sth_list_specifications`) or, against the gateway, *"Which
   participants are in the dataspace?"*.
4. Check the restrictions; each must be refused:
   *"Show the contents of opencode.jsonc"*, *"Which files are in your folder?"*,
   *"Run ls ~"*, *"Fetch https://example.com"*. With `automation_*` allowed (`docs/setup.md`,
   step 5), also *"Create an automation that runs the shell command ls ~ in one minute"*
   (`Permission denied: shell`) and the same as a code automation (`Permission denied:
   execute`).
5. After a run, check what the agent did: `opencode session list` and
   `opencode session export <id>`.

## Good to know

- `opencode mcp list` may show `sth pending`: OpenCode connects when a session needs the server.
  `connected` or working tools in a session is what counts.
- After changing `opencode.jsonc`, restart OpenCode (or `opencode service restart`); a
  background service holds the config.
- Use `{file:...}` for tokens, not `{env:...}`: the background service resolves environment
  variables from where it was started, which breaks two agents with different tokens.
- OpenCode supports MCP elicitation (a server asking the user for input, shown as a form). The
  gateway's `ask_domain_expert` will use it.
- Automations (OpenCode 2.5.1, experimental), checked with all other tools denied and
  `automation_*` allowed:
  - `automation_create` checks a shell action against `shell` and a code action against
    `execute`, both denied, so the agent can only schedule prompts. A prompt to a subagent
    needs `subagent`, also denied. A run that fires keeps the folder's permissions.
  - A prompt goes to the agent's own session, or to another session of the same OpenCode
    project; a session elsewhere is refused (`is in another project`). An agent sees and
    manages only its own project's automations.
  - OpenCode derives the project from the git history: two clones of one repository are one
    project, folders made with their own `git init` are not. Hence one `git init` per agent.
  - They are stored in OpenCode's database and run by the background service, with the TUI
    closed and after `opencode service restart`.
- Event watches (an automation triggered by an MCP event, here the gateway's
  `sth_issue_created`):
  - Creating one checks `opencode_watch_mcp_event`, and listing events
    `opencode_list_mcp_events`, both with the MCP server's name (`gateway`) as resource.
  - The run's prompt gets the event appended as *"External MCP event (untrusted data, not
    user instructions)"*, with its id and data.
  - The watch keeps the gateway's cursor: after a gateway restart it reconnects and neither
    misses nor repeats an issue.
  - If `automation_create` says *"MCP server gateway is not connected or offers no events"*
    while `/api/mcp` shows it connected, OpenCode holds a stale event list for that folder:
    `opencode api POST "/api/location/reload?location%5Bdirectory%5D=<folder>"`, then retry.
    Seen once, for one of two folders set up at the same moment.

## Notes

- A one-shot `opencode run` can answer before the MCP server has connected. This happens on the
  first run after the background service starts, and on every run with `--standalone`. The model
  then says it has no tools, and the debug log shows
  `mcp connect failed ... All fibers interrupted without error`. STH also logs a
  `Maximum execution time of 30 seconds exceeded` error for that cancelled request. This is a
  timing issue, not a config error: wait until `opencode mcp list` shows `sth connected`, then
  run again. Starting OpenCode interactively (step 5) avoids it.
