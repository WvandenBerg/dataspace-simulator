# Agent architecture

How AI agents act as dataspace participants in the simulator. This is the target for the KIP demonstrator (December 2026). 

![Architecture: agents reach the dataspace through a participant MCP gateway](architecture.drawio.svg)


## Components

| Component                                        | Responsibility                                                                                                                                                              | 
| ------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | 
| `sim-frontend`, `sim-backend`, Fuseki, validator | The simulated dataspace: participants, catalogs, policies, semantic search, the vocabulary hub                                                                              | 
| `sim-gateway`                                    | The only way agents get into the dataspace. An MCP endpoint `/mcp`; a token per participant pins every call to that participant; every tool call is logged                  | 
| STH proxy in `sim-gateway`                       | Offers a subset of Semantic Treehouse's MCP tools as `sth_*`, with an STH account per participant, so edits are attributed to it                                            | 
| `ask_domain_expert` in `sim-gateway`             | Lets an agent ask the human expert of its own organisation; questions and answers are logged                                                                                | 
| OpenCode v2                                      | The agent client for December: you type the mission, OpenCode runs the agent loop on a GitHub Copilot model. A folder per participant; only the gateway's tools are allowed | 
| `sim-runner`                                     | Our own runner and agent loop for open models. **Parked until after the KIP**                                                                                | 
| Semantic Treehouse                               | The vocabulary hub: profiles, mappings, issues. Agents describe and align profiles here, and collaborate through its issues                                                 | 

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
