# Agent architecture

How AI agents act as dataspace participants in the simulator. This is the target for the KIP demonstrator (December 2026). 

![Architecture: agents reach the dataspace through a participant MCP gateway](architecture.drawio.svg)


## Components

| Component                                        | Responsibility                                                                                                                                                              | 
| ------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | 
| `sim-frontend`, `sim-backend`, Fuseki, validator | The simulated dataspace: participants, catalogs, policies, semantic search, the vocabulary hub                                                                              | 
| `sim-gateway`                                    | The only way agents get into the dataspace. An MCP endpoint `/mcp`; a token per participant pins every call to that participant; every tool call is logged to `gateway-calls.jsonl`. Dataspace tools: `list_participants`, `get_catalog`, `get_own_catalog`, `semantic_search`, `publish_asset` |
| STH proxy in `sim-gateway`                       | Offers an allow-list of Semantic Treehouse's MCP tools as `sth_*` (read, and writes such as `create_specification`, `save_mapping`, `create_issue`, `add_issue_comment`), with an STH account per participant, so edits are attributed to it |
| Events in `sim-gateway`                          | Reads STH every 30 s as each participant and pushes `sth_issue_created` and `sth_issue_commented` to its agent client, skipping its own posts; at most 25 comments per issue |
| Pipeline in `sim-gateway`                        | For the planner: generates a translation mapping from its STH mappings (`sssom-to-jsonata`), translates a haulier's released orders (`message-translator`) and matches them (`matching-service`), by reference; returns counts and grouped failures, never the orders. Hauliers release their own orders to it |
| `ask_domain_expert` in `sim-gateway`             | Planned: lets an agent ask the human expert of its own organisation; questions and answers are logged |
| OpenCode v2                                      | The agent client for December: you type the mission, OpenCode runs the agent loop on a GitHub Copilot model. A folder per participant; only the gateway's tools, automations and events are allowed |
| `sim-agent` (runner)                             | Our own runner and agent loop for open models. **Parked until after the KIP** |
| Semantic Treehouse                               | The vocabulary hub: profiles, mappings, issues. Agents describe and align profiles here, and collaborate through its issues |
| LinkML web service                               | Runs next to STH; turns a LinkML schema into a message model for `import_linkml_message_model` |

Both diagrams in `docs/` are draw.io files: open the `.drawio.svg` in draw.io to edit them. For the
components of one concrete run, see [the FPSL scenario diagram](fpsl-scenario.md#what-runs-in-the-scenario).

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
  MCP servers, synthetic data, and all of OpenCode's built-in tools switched off except
  scheduling prompts (below).
- **Deny all built-in tools, allow only MCP tools.** Denying only shell, read and web is not
  enough: in a test the agent read a file with `grep` and listed its folder with `glob`.
- **Scheduling through OpenCode automations, prompts only.** The one built-in exception is
  `automation_*`, so an agent can wake itself later, e.g. to check for new STH issues on a
  timer. Its shell and code actions stay refused through the denied `shell` and `execute`
  permissions, so a scheduled run can do nothing a prompted one cannot. Unattended agents run
  in OpenCode; `sim-runner` gets no scheduler while it is parked.
- **Events from the gateway wake agents instead of polling.** The gateway offers the MCP Events
  extension (`fastmcp[events]`, 4.2.11 or later; 4.2.10 omits `inputSchema` and OpenCode
  skips the event) with two events, `sth_issue_created` and `sth_issue_commented`, which an
  OpenCode automation can watch, so agents can hold a conversation in an issue. STH pushes
  nothing, so the gateway reads STH's newest issues and comments for each subscriber, as that
  participant, on an interval; the agent spends a model turn only when one appears.
  An event carries only ids and the issue's number: the agent reads the issue itself through
  `sth_get_issue`, so nothing another account wrote reaches it unchecked through the event.
  Issues and comments the participant wrote itself are skipped, so agents do not wake
  themselves; two agents can still wake each other, so the gateway refuses an agent's comment
  on an issue that already has 25 comments, and their instructions should stop them sooner.
- **Semantic Treehouse through the gateway, not directly.** One endpoint per agent, STH
  credentials stay in the gateway, a smaller tool list, and one log for everything.
- **Agents collaborate through Semantic Treehouse issues**, not a separate inbox. That keeps the
  alignment work where it belongs and visible in the hub. An inbox can follow later.
- **The planner's pipeline runs in the gateway, by reference.** The pipeline's services are
  stateless HTTP APIs that take the orders in the request. A pass-through proxy, as for STH,
  would make the agent send the orders, so it would have to read them first; a separate server
  would need its own way into the dataspace, without the gateway's participant check and log.
  So the gateway fetches the orders itself and the agent passes only ids. The services stay in
  their own repositories; the gateway only knows their URLs.
- **The planner never reads a haulier's orders.** If it could, it would work around the
  hauliers instead of asking them, which is what the demonstrator is about. It sees counts,
  failures grouped by kind, and short excerpts (the order's position, the field, the error),
  as a platform operator would. A haulier releases its orders to the pipeline, typically after
  checking the mapping, and can withdraw them, so the planner cannot learn a haulier's values
  from the excerpts of a mapping nobody agreed to.
- **A change to the executable mapping names an STH issue.** The planner may edit the JSONata
  directly, but the gateway refuses unless the change refers to an STH issue it can see, so
  every deviation from the mapping in the hub is recorded where the hauliers see it.
