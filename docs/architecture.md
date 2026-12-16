# Agent architecture

How AI agents act as dataspace participants in the simulator, and why it is built this way.
This is the target for the KIP demonstrator (December 2026); what is done and what is open lives
in the GitHub milestones and issues.

![Architecture: agents reach the dataspace through a participant MCP gateway](architecture.drawio.svg)

The colours follow the legend: blue exists on `main` or is in use, purple is new and needed for
the KIP 2026 scope, red is related but out of scope for this KIP. Update the diagram (and this
text) in the same pull request that changes the architecture.

The diagram is a draw.io file that is also an SVG image: GitHub shows the image, and draw.io
edits it. In VS Code, install the extension *Draw.io Integration* (`hediet.vscode-drawio`) and
open `architecture.drawio.svg`; saving updates both the drawing and the image.

## Components

| Component | Responsibility | Issues |
|---|---|---|
| `sim-frontend`, `sim-backend`, Fuseki, validator | The simulated dataspace: participants, catalogs, policies, semantic search, the vocabulary hub | — |
| `sim-gateway` | The only way agents get into the dataspace. An MCP endpoint `/mcp`; a token per participant pins every call to that participant; every tool call is logged | #23, #24, #25 |
| STH proxy in `sim-gateway` | Offers a subset of Semantic Treehouse's MCP tools as `sth_*`, with an STH account per participant, so edits are attributed to it | — |
| `ask_domain_expert` in `sim-gateway` | Lets an agent ask the human expert of its own organisation; questions and answers are logged | — |
| OpenCode v2 | The agent client for December: you type the mission, OpenCode runs the agent loop on a GitHub Copilot model. A folder per participant; only the gateway's tools are allowed | #26 |
| `sim-runner` | Our own runner and agent loop for open models (from PRs #19–#22). Parked until after the KIP | #10–#13 |
| Semantic Treehouse | The vocabulary hub: profiles, mappings, issues. Agents describe and align profiles here, and collaborate through its issues | — |

## Terms

- **Agent**: what acts for a participant: a model, a harness, its instructions and its tools.
- **Harness**: the agent loop. It sends the conversation and tool definitions to the model, runs
  the tool calls the model asks for and feeds the results back.
- **Runner**: what drives an agent from outside, in place of a user: gives the mission, starts,
  pauses and stops it, decides whose turn it is. In OpenCode that is you.

## Decisions

- **The gateway is its own component, separate from any runner.** It is trusted: it enforces the
  participant's view, holds the STH credentials and logs every call. Runners are not trusted and
  reach the dataspace only through MCP, so every runner sees the same view and runs can be
  compared fairly. The gateway may share code with `sim-runner` in `agent/`, but not its process.
- **OpenCode instead of VS Code or Copilot CLI.** Our organisation disables MCP in the GitHub
  Copilot clients. OpenCode logs in with the same Copilot licence and supports MCP. This is a
  deliberate, risk-based choice, shared with the team that manages Copilot: only our own local
  MCP servers, synthetic data, and all of OpenCode's built-in tools switched off.
- **Deny all built-in tools, allow only MCP tools.** Denying only shell, read and web is not
  enough: in a test the agent read a file with `grep` and listed its folder with `glob`.
- **Semantic Treehouse through the gateway, not directly.** One endpoint per agent, STH
  credentials stay in the gateway, a smaller tool list, and one log for everything.
- **Agents collaborate through Semantic Treehouse issues**, not a separate inbox. That keeps the
  alignment work where it belongs and visible in the hub. An inbox can follow later.
- **The domain expert answers through MCP elicitation.** The gateway's tool asks; OpenCode shows
  the question as a form. If that fails in practice, the gateway keeps an answer queue.

## Why keep our own runner

OpenCode and similar clients can do what `sim-runner` does, and with stronger models. We keep
`sim-runner` for after the KIP because:

1. **Control from the simulator**: start, pause and stop from the UI, stop on dataspace reset,
   budgets, and scheduling several agents. External clients do not do this.
2. **A transparent baseline**: how an agent behaves depends partly on its harness (system prompt,
   hidden tools, context handling). A small loop we can read behaves the same for every model.
   Harness versus model is itself a research finding.
3. **No hidden routes**: it only knows the gateway's tools.
4. **Local and cheap**: open models without a licence.

Building a good harness is a field of its own; for the demonstrator, a mature client with a strong
model is the better choice.
