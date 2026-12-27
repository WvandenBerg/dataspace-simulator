# Simulator Technical Documentation

This document describes the technical design and runtime behavior of the standalone
`simulator/` application.

## 1) System overview

The simulator consists of six containers:

| Service | Tech | Responsibility | Port |
|---|---|---|---|
| `sim-frontend` | React + Framer Motion | UI, interaction, visual workflow rendering | 3000 |
| `sim-backend` | Node.js + Express | API, persistence orchestration, policy checks, state machine | 3001 |
| `sim-fuseki` | Apache Jena Fuseki | RDF graph storage, SPARQL queries | 3030 |
| `sim-validator` | Python, pyshacl | SHACL validation of catalog entries (Semantic Treehouse's json-ld-validator) | 8000 |
| `sim-agent` | Python, FastAPI | Runs the scenario's agent participant with an OpenAI-compatible LLM | 8000 |
| `sim-gateway` | Python, FastMCP | The MCP endpoint agent clients use: the dataspace and Semantic Treehouse as one participant | 8000 |

High-level data flow:
1. Frontend triggers backend APIs.
2. Backend persists operational state in SQLite.
3. Backend maps metadata to RDF and writes/queries Fuseki.
4. Frontend visualizes process states (discovery, catalog fan-out, negotiation, transfer).

## 2) Backend modules

### `backend/server.js`

Main HTTP API and orchestration layer.

Responsibilities:
- node, asset, policy, catalog endpoints
- semantic search endpoint (`/api/semantic/search`)
- negotiation/transfer endpoints
- dataspace endpoints: list, create from a scenario, rename, reset, delete

### `backend/db.js`

SQLite schema and data access layer (better-sqlite3).

Core tables:
- `dataspaces`: the list in the sidebar, with the scenario each came from
- `nodes`
- `assets`
- `policies`
- `negotiations`
- `transfers`
- `received_data`

Notes:
- Uses `WAL` journal mode.
- Includes schema migration helper (`ensureColumn`) for additive columns.

### `backend/semantic.js`

Fuseki integration and SPARQL logic.

Responsibilities:
- map published assets to RDF/DCAT triples
- upsert/delete datasets in Fuseki
- execute semantic search query with filter composition
- support optional Fuseki Basic Auth via env vars

### `backend/validator.js`

Checks a dataspace's catalog against its catalog profile.

Responsibilities:
- build the data graph: the entries' triples, the profile's vocabulary files, and the hub's
  types of resources the entries point at
- send it with the profile's shapes to `sim-validator`
- map each finding back to its entry and to a field path from the dataset

### `backend/policy.js`

Policy evaluation against participant claims.

Used in:
- catalog visibility filtering
- negotiation acceptance/denial

### `backend/state-machine.js`

Negotiation and transfer lifecycle.

Negotiation states:
- `REQUESTED -> OFFERED -> AGREED`
- `TERMINATED` on denial/error

Transfer states:
- `STARTED -> COMPLETED`
- `TERMINATED` on failure

### `agent/` (`sim-agent`)

A Python service, managed with uv, that runs the scenario's agent participant. It calls
the dataspace only through `sim-backend`'s API.

- `config.py`: settings from the `AGENT_LLM_*` variables and `BACKEND_URL`
- `llm.py`: client for `/v1/chat/completions` with native tool calling. Sends the API key
  in the configured header. Raises `LLMError` with a readable message when the LLM is
  unreachable or answers with an error; nothing retries, so a run stops on it.
- `backend.py`: HTTP client for `sim-backend`. Raises `BackendError` when it is unreachable
  or answers with an error.
- `app.py`: the HTTP API.
  - `GET /health`: 200 when the LLM offers the configured model and `sim-backend` answers,
    503 with the reason otherwise. Never includes the API key.
  - `GET /run`: `{ run }`, the active run or the last one that ended, `null` before the
    first. A run has `id`, `status`, `dataspaceId`, `participant { id, name }`, `mission`,
    `steps` (model calls), `startedAt`, `endedAt`, `answer`, `error` and `stopReason`.
  - `POST /run` with `{ dataspaceId }`: starts that dataspace's agent on its mission. 201,
    or 409 while a run is active or when the dataspace has no agent, 404 for an unknown
    dataspace, and 503 until `sim-backend` and the LLM answer.
  - `POST /run/pause` and `POST /run/resume`: 409 when the run is not in a state to.
  - `POST /run/stop` with an optional `{ dataspaceId, reason }`: ends the active run, only
    if it is in that dataspace when one is given. `{ run, stopped }`, where `stopped` says
    whether a run ended.
- `runner.py`: the run. A loop of model calls with the messages in memory: each step calls
  the model with the tools, runs the tool calls it asks for in order, and feeds back the
  results. A reply without tool calls is answered with a reminder to continue or finish.
  - Status: `running`, `pausing` (until the current step ends), `paused`, then `finished`
    (the agent called `finish`), `stopped` or `failed` (the LLM failed, with `error`).
  - Stop cancels the loop, including a model call in flight. There is no step or time
    budget, so stop is the only way to end a run that does not finish.
  - One run at a time. Nothing is persisted: restarting `sim-agent` ends the run, and
    nothing resumes it.
  - Each step is logged: what the model says, and each tool call with its arguments.
- `tools/`: what the model may call, as the agent's participant.
  - `registry.py`: a `Tool` gives its JSON-schema definition and runs a call. A `Toolbox`
    holds the agent's tools; a new capability is a `Tool` registered there. `call()` turns
    bad JSON, unknown tools or arguments, `ToolError` and `BackendError` into
    `{"error": ...}`, so the model can correct itself.
  - `browse.py`: the browse tools, the same data the UI shows for each action.
    `list_participants` returns the other participants on the ring of the agent's
    dataspace. `get_catalog` returns one provider's catalog from `GET /api/catalog`, which
    accepts an id, the id without its dataspace prefix, or a name; given the agent's own id
    it points to `get_own_catalog`. `get_own_catalog` returns every entry the agent's
    participant published, from `GET /api/catalog` without a consumer, so no policy filters
    it; an entry without a policy is reported as open to every participant.
    `semantic_search` searches all connected providers and leaves out the agent's own entries.
    - Its filter fields come from the catalog profile, as fields some entry fills. Its data
      standards come from the hub's profiles, only while the hub runs and the profile names a
      data-standard field. Its definition is rebuilt for every request.
    - Free text matches as one phrase.
  - `publish.py`: `publish_asset`, which publishes a data product as the agent's own
    participant, if it is a provider. Only the gateway offers it.
    - `metadata` is keyed by CURIEs, as `get_catalog` shows them, and nested as in the
      catalog profile: one object per `dcat:distribution`, for example. The schema spells out
      the profile's mandatory and recommended fields, lists the optional ones by name, and
      names the data-standard field with the hub's profile IRIs. Title, description and
      publisher have their own place and are refused in `metadata`. Keys outside the profile
      are kept and reported back as `outside_profile`.
    - Values become a record the way the publish form builds one: an IRI for an IRI field, a
      node for an object, a literal with the field's datatype or the dataspace's language.
    - `policy` is `{ type: open | did_group | industry | role, values }`; the asset gets a
      policy of its own (see `POST /assets`). `payload` is the data itself, at most 32 kB.
    - The entry is checked before it is stored. With violations nothing is published and
      the result is `{ published: false, findings, hint }`, each finding with its field as a
      CURIE path; warnings come back with a published entry. Without the hub or the
      validator the entry is published unchecked, with `validated: false`.
  - `finish.py`: `finish` with the agent's `answer`, which ends its run.
  - `compact.py`: keeps output small for the model. Record keys become CURIEs, text is cut to
    300 characters, and IRIs stay whole so a filter can match them. A catalog shows at most
    15 entries and a search at most 10 results, each with the total.

  The catalog is whatever `GET /api/catalog` returns, which does not check access policy
  (ISSUE-03).

### `agent/src/sim_agent/gateway/` (`sim-gateway`)

The MCP server agent clients such as OpenCode connect to, at `/mcp` (Streamable HTTP). It is
the agents' only way into the dataspace and Semantic Treehouse (STH): a bearer token pins
every call to one participant, and every call is logged. It shares the `agent/` project and
image with `sim-agent`, but runs as its own process (`uv run sim-gateway`).

Outside Docker, from `agent/`: `STH_MCP_URL=http://localhost:8014/mcp GATEWAY_PORT=4060 uv run
sim-gateway`. It then reaches `sim-backend` at `http://localhost:4001`, reads
`../secrets/gateway-participants.json` and logs to `gateway-calls.jsonl`.

- `participants.py`: who may connect. The participants file (`GATEWAY_PARTICIPANTS_FILE`,
  `secrets/gateway-participants.json`) lists each participant as `{ dataspaceId,
  participantId, tokenSha256, sth?: { account, token }, pipeline? }`. It holds only the SHA-256 of a
  gateway token; the token itself stays with the agent client. The STH token is the one
  secret in it. The file is read again when it changes. An unknown or missing token gets 401.
- `dataspace.py`: `list_participants`, `get_catalog`, `get_own_catalog`, `semantic_search` and
  `publish_asset`
  from `tools/`, unchanged in behaviour, run as the token's participant. Their descriptions and schemas are
  built for the caller on every `tools/list`, since they depend on its dataspace.
  - The enums in `semantic_search`, and the fields in `publish_asset`, change with the
    dataspace: a new catalog profile, the hub
    going on or off, or an entry that fills a field for the first time. Every
    `GATEWAY_TOOLS_POLL_S` seconds (default 10, 0 turns it off) the gateway builds each
    participant's definitions again and, if any changed, sends
    `notifications/tools/list_changed`. Clients on the 2026-07-28 protocol, such as OpenCode by
    default, receive it on their `subscriptions/listen` stream and list their tools again.
    Clients on the handshake-era protocol (`"protocol": "legacy"`) are not told; they see the
    change at their next `tools/list`. Either way, a call is checked against the current options.
- `events.py`: the MCP Events extension (SEP-3415, `fastmcp[events]`), only with
  `STH_MCP_URL`. Two events, both about issues the participant's STH account can see:
  `sth_issue_created`, an issue another account opened, and `sth_issue_commented`, a comment
  another account added.
  - STH pushes nothing. Each subscriber's stream (`events/stream`) or poll (`events/poll`)
    reads STH's `list_issues` as that participant every `GATEWAY_EVENTS_POLL_S` seconds
    (default 30, 0 turns events off), up to five pages: newest first by `createdAt` for
    issues, by `lastComment` for comments.
  - `sth_issue_created` carries `{ issue_id, number }`, with the issue's id as the event id;
    `sth_issue_commented` carries `{ issue_id, number, comment_id }`, with the comment's id as
    the event id. The agent reads the rest with `sth_get_issue`. Edited comments do not count.
  - `list_issues` names no comment's author, so for each issue with a new comment the reader
    calls `get_issue` once to skip the participant's own comments.
  - The cursor is the newest creation time seen, of an issue or a comment, with the ids
    created at that moment, built from STH alone: a client that resumes after a gateway restart
    misses and repeats nothing. A new subscription starts from now.
  - Deliveries are logged (`sth_issue_commented: 1 new for <participant>`), not written to the
    call log. A participant without an STH account is refused.
- `sth.py`: STH's MCP tools (`STH_MCP_URL`), offered as `sth_*`.
  - Only the allow-listed tools exist (`DEFAULT_STH_TOOLS` in `config.py`, or `STH_TOOLS`);
    STH's resources and prompts are not offered. The default has read tools, including
    `list_specifications`, `search_specifications`, `get_specification` and
    `get_spec_version`, which give the specification and version ids the write tools take
    (a mapping needs its source and target version ids). It also has the write
    tools of the STH build for the simulator (`dataspace-simulator-demo` branch):
    `create_specification` (message model, code list or mapping), `create_spec_version`,
    `import_linkml_message_model`, `add_codelist_entries`, `save_mapping`, `create_issue` and
    `add_issue_comment`. An allow-listed tool that STH does not have is not offered.
  - The LinkML import needs STH's LinkML web service (`STH_LINKML_SERVICE_ENDPOINT` in STH).
  - Each call opens its own connection to STH with the participant's own STH token and
    forwards none of the agent's headers. The agent never sees an STH token, STH never sees
    the gateway token, and STH's own permissions apply to the participant's account.
  - A participant without an STH account, or a gateway without `STH_MCP_URL`, has no
    `sth_*` tools. While STH is unreachable its tools drop out of the list and the dataspace
    tools keep working.
  - `sth_add_issue_comment` is refused on an issue that already has
    `GATEWAY_MAX_ISSUE_COMMENTS` comments (default 25, 0 turns the limit off), so agents that
    wake on each other's comments (`sth_issue_commented`) cannot fill an issue without end.
    Every comment counts, by agents and people alike; people commenting in STH itself are
    never stopped. The gateway reads the issue with `get_issue` as the participant before
    each comment; two agents commenting at the same moment can both pass one under the
    limit. A refusal is a tool error in the call log.
- `pipeline.py`: the planner's pipeline, only with `MESSAGE_TRANSLATOR_URL` and
  `MATCHING_SERVICE_URL`. It translates a haulier's orders with a mapping (message-translator)
  and matches them (matching-service), by reference: the planner never reads the orders.
  - `release_orders_to_pipeline(asset_id, released, note)`, for every participant, on its own
    data products only. No pipeline tool touches an asset's orders until its owner releases
    them; it can withdraw.
  - The other tools only for participants with `pipeline: true`:
    `get_pipeline_status`; `get_translation_mapping` and `update_translation_mapping` (a
    message-translator mapping per asset, in versions; each change must name an STH issue
    that the participant can see, checked with `list_issues` as its STH account);
    `translate_orders`; `get_translation_run`; `run_matching`.
  - `translate_orders` fetches the asset's content from `sim-backend` and splits it into
    orders: a JSON array, or a document whose root holds one element per order (an XML
    document is parsed by message-translator itself, so its typing is the translator's). It
    sends them in one `POST /translate`, with `onError` `skip` unless the mapping sets
    `fallback`, so a failing field fails only its order, as FPSL's one-order-per-call ingress
    did. It returns counts, failures grouped by code and field, and filters grouped by
    reason, each with three examples: the order's position (from 1) and the error's message.
    Never a raw order; the stored run holds none either.
  - `get_translation_run` pages through a run's failures, filtered orders or translated
    universal orders (at most 20 at a time).
  - `run_matching` sends the universal orders of the chosen runs (default: the latest run of
    each released asset) to `POST /matching` and returns the counts, the corrupted orders
    grouped by reason, matchable orders per category, the matches and the empty km of the
    matched pairs before and after. Runs of withdrawn assets are left out.
  - With `SSSOM_TO_JSONATA_URL` (and `STH_MCP_URL`), four more planner tools generate the
    translation mapping from the planner's mappings in STH with sssom-to-jsonata:
    `generate_translation_mapping(asset_id, mapping_version_ids)` reads, as the planner's STH
    account, each mapping version's SSSOM (`get_mapping_version_sssom`, concatenated) and,
    for the first one between two message models, both JSON schemas
    (`get_message_model_json_schema`). If the owner released the orders, the first five go
    to sssom-to-jsonata as reference documents, never back to the planner. It starts a
    session and returns its id. `get_translation_mapping_session` gives the branches' status,
    the unanswered question rounds, the last assessment and the candidates with their test
    results; `answer_translation_mapping_questions` answers a round;
    `select_translation_mapping` makes a candidate the asset's next mapping version, recording
    the session, the result and the STH mapping versions.
  - STH's SSSOM gives a code list entry by its code only, so lookups from code to code can be
    generated; values from other columns, such as a location's coordinates, cannot. The
    planner supplies those in an answer, or as a mapping change with an issue.
  - Releases, mapping versions, runs and matchings are kept per dataspace in
    `GATEWAY_PIPELINE_DIR` (`/data/pipeline` in the `gateway-data` volume). Resetting a
    dataspace does not clear them; a new dataspace starts empty.
- `calllog.py`: one JSON line per tool call in `GATEWAY_CALL_LOG` (`/data/gateway-calls.jsonl`
  in the `gateway-data` volume): `time`, `dataspaceId`, `participantId`, `tool`, `arguments`,
  `session` (the client's `Mcp-Session-Id`, if it sends one; clients on the 2026-07-28
  protocol have none), `sthAccount` for `sth_*` tools, `result` or `error` cut to 300
  characters, and `ms`.
- `server.py`: `GET /health`: `participants` (how many), `backend` and `sth` (`ok`, `off`, or
  why not). 503 while `sim-backend` does not answer.

#### Giving a participant access

`scripts/gateway-participant.py` (Python, standard library only) does both steps:

```bash
python3 scripts/gateway-participant.py --participant fuse4ccam-mwxb5q95::tno --sth
```

- It checks the participant exists in `sim-backend` (`--backend`, default
  `http://localhost:4001`) and takes its dataspace from there.
- It writes a new gateway token to `~/.secrets/participant-<id>-token` (`--token-dir`), for
  the agent client to read with `{file:...}`, and records its hash in the participants file.
  Running it again replaces the token and keeps the STH account.
- With `--sth`, it creates the STH account `agent-<id>` with the role `User`, if it does not
  exist yet, and a new STH token named `sim-gateway`, revoking the one it made before. The
  token does not expire unless `--sth-expires-days` is given. It does this with SQL in the
  MariaDB container of a local STH dev stack (compose project `semantic-treehouse`, or
  `--sth-db-container`), so it is for a local STH only. The account belongs to no project:
  what it may see and edit is up to STH's own permissions. It may open and comment on
  issues, but not create specifications or mappings.
- With `--sth-maintainer-of <project slug>`, the STH account also becomes a maintainer of that
  STH project, so the write tools work in it: creating specifications, code list entries and
  mappings. It fails if STH has no such project.
- With `--pipeline`, the participant gets the planner's pipeline tools (`pipeline.py`). Give
  it only to the planner. Running the script again without it keeps it.

## 3) Frontend modules

### `frontend/src/components/MacroView.jsx`

Root visualization surface:
- nodes/connector positioning
- beams and pulses for control/data plane
- node assets loading and local updates
- polls the dataspace's assets every 4 seconds while the tab is visible, so an asset an
  agent publishes, or one published in another tab, appears without a reload, runs the
  Metadata Validator again and gets an activity log line

### `frontend/src/components/BalloonGroup/*`

Participant interaction UI:
- browse dataspace
- semantic search popup
- negotiation/transfer hooks
- data storage section

### `frontend/src/components/PublishAssetDialog.jsx`

Asset publish form with:
- file upload (`JSON`, `CSV`, `TXT`)
- policy selection and constraint values
- dynamic DCAT field selection

### `frontend/src/components/hooks/useViewState.js`

Canvas pan/zoom logic.

Implementation detail:
- middle-mouse pan uses immediate x/y updates for direct control
- zoom remains eased

## 4) API reference (key endpoints)

Base URL: `http://localhost:3001/api`

### Nodes
- `GET /nodes`
- `GET /nodes/:id`
- `POST /nodes`
- `PATCH /nodes/:id`
- `PATCH /nodes/:id/position`
- `DELETE /nodes/:id`

### Assets
- `GET /assets?nodeId=<id>`
- `GET /assets/:id`
- `POST /assets`
- `DELETE /assets/:id`

`POST /assets` stores:
- name/description
- file metadata
- payload content (`content`)
- policy reference (`policyId`), or a policy of the asset's own (`policy`)
- DCAT fields

`policy: { type, values }`, with `type` one of `open`, `did_group`, `industry` or `role`,
creates the policy `asset:<assetId>` for this asset alone, instead of pointing at a shared
`sys-*` policy; `open` stores none. It is deleted with its asset. Giving both `policy` and
`policyId` is a 400.

`requireValid: true` checks the entry against the catalog profile before storing it, while
the dataspace runs the hub and the Metadata Validator. The candidate is written to a scratch
named graph (`urn:graph:validation:<uuid>`) that catalog and search never read, validated, and
dropped again. Violations answer 422 `{ error, validation }` and store nothing; an
unreachable validator answers 502 and stores nothing. Otherwise the response carries
`validation: { status, findings }`, or `null` when nothing was checked.

### Policies
- `GET /policies`
- `POST /policies`
- `DELETE /policies/:id`

### Catalog
- `GET /catalog?consumerNodeId=<id>&providerNodeId=<id>`

Behavior:
- applies policy visibility filtering for consumer
- optional provider-scoping for fan-out simulation

### Semantic
- `POST /semantic/search`

Request body fields:
- `searchText` (optional)
- `consumerNodeId` (optional but recommended)
- `dcatFieldFilters: [{ key, value }]` (optional)
- `limit`

### Negotiation/Transfer
- `POST /negotiate`
- `GET /negotiate/:id`
- `POST /transfer`

### Dataspaces
- `GET /dataspaces`: each with its scenario, its participant and asset counts, and its
  scenario's agent participant (`agent: { participantId, name, mission }`, or `null`).
  `participantId` is the node id in that dataspace. No LLM setting is ever included.
- `POST /dataspaces` with `{ name, scenarioId? }`: creates it and loads the scenario
- `PATCH /dataspaces/:id` with `{ name }`
- `POST /dataspaces/:id/reset`: back to its scenario, or empty without one
- `DELETE /dataspaces/:id`: removes it with everything it holds, in SQLite and Fuseki

Reset and delete first ask `sim-agent` (`AGENT_URL`) to stop a run in that dataspace. When
it cannot be reached they log a warning and go ahead.

### Dataspace settings and validation
- `GET /dataspaces/:id/settings`
- `PATCH /dataspaces/:id/settings` with `{ vocabHub }`, `{ validator: { enabled } }` or
  `{ catalog: { profileId } }`
- `GET /dataspaces/:id/validation`: every entry checked against the catalog profile, with
  findings per entry. Answers 409 unless both the Vocabulary Hub and the validator are on.

## 5) Persistence model

## 5.1 SQLite

Operational state and payload persistence:
- published assets and payload content
- policy definitions
- negotiation/transfer records
- received-data entries for consumers

## 5.2 Fuseki

Semantic metadata persistence:
- RDF/DCAT graph data
- named graph grouping by publisher/session
- queried by SPARQL for semantic refinement

## 6) Semantic pipeline details

The semantic endpoint is catalog-first:

1. Load all assets from SQLite.
2. Apply policy visibility against `consumerNodeId` claims.
3. Build visible dataset ID set.
4. Execute SPARQL limited to visible IDs.
5. Return enriched semantic result list.

This prevents semantic search from exposing non-visible datasets.

### SPARQL filtering dimensions

Free text may target title/description/keywords/themes.

Structured field filters are mapped to predicates including:
- `dcat:keyword`
- `dcat:theme`
- `dct:spatial`
- `dct:temporal`
- `dct:language`
- `dct:format`
- `dct:license`
- `dct:creator`
- `dct:conformsTo`
- `dct:accrualPeriodicity`
- `dcat:landingPage`
- `dcat:contactPoint`

## 7) Policy evaluation model

Policy constraints are evaluated against node claims in metadata.

Example claim keys used in simulator flows:
- `industry`
- `orgRole`
- participant identifier / DID-like values

Policy effects:
- catalog inclusion/exclusion
- negotiation acceptance/termination

## 8) Negotiation and transfer sequence

Sequence (auto mode):
1. Consumer sends `POST /negotiate`.
2. Backend creates negotiation and advances state asynchronously.
3. Frontend polls `GET /negotiate/:id`.
4. On `AGREED`, frontend triggers `POST /transfer`.
5. Backend records transfer and copies payload to consumer received store.
6. Frontend updates consumer storage view.

Semantic-result action path:
- `Request Contract` can run with auto-transfer option.

## 9) File payload handling

Publish accepts `JSON`, `CSV`, `TXT`.

Behavior:
- `JSON`: parsed if valid, otherwise treated as text
- `CSV/TXT`: stored as text payload

Payload is persisted in:
- `assets.asset_content`
- `received_data.asset_content` (after transfer)

## 10) Configuration

Relevant environment variables:
- `PORT` (backend)
- `DB_PATH`
- `FUSEKI_URL`
- `FUSEKI_DATASET`
- `FUSEKI_USERNAME`
- `FUSEKI_PASSWORD`
- `VALIDATOR_URL`
- `AGENT_URL` (backend): where `sim-agent` listens, to stop its run when a dataspace is
  reset or deleted. Unset, nothing is told.
- `AUTO_ACCEPT_NEGOTIATIONS`
- `GATEWAY_PARTICIPANTS_FILE`, `GATEWAY_CALL_LOG`, `GATEWAY_HOST`, `GATEWAY_PORT`,
  `GATEWAY_TOOLS_POLL_S`, `GATEWAY_EVENTS_POLL_S`, `GATEWAY_MAX_ISSUE_COMMENTS`
  (`sim-gateway`): see its section above.
- `STH_MCP_URL` (`sim-gateway`): STH's MCP endpoint, e.g.
  `http://host.docker.internal:8014/mcp` for a local STH. Empty: no `sth_*` tools.
- `STH_TOOLS` (`sim-gateway`): a comma-separated list of STH tool names, without `sth_`,
  that replaces the default allow-list.
- `MESSAGE_TRANSLATOR_URL`, `MATCHING_SERVICE_URL` (`sim-gateway`): the pipeline's services,
  e.g. `http://host.docker.internal:3000` and `http://host.docker.internal:8001` when they run
  on the host from their own repositories. Either empty: no pipeline tools.
  `MESSAGE_TRANSLATOR_API_KEY`: only if message-translator has `API_KEYS` set.
  `GATEWAY_PIPELINE_DIR`: where the pipeline's state is kept.
- `SSSOM_TO_JSONATA_URL` (`sim-gateway`): sssom-to-jsonata, e.g.
  `http://host.docker.internal:3100`. Empty, or without `STH_MCP_URL`: no tools to generate
  translation mappings.

## 11) Known limitations

- single local deployment simulates multiple participants
- no full DSP/EDC connector runtime path
- simplified transfer semantics vs. production data plane
- no cryptographic identity/trust infrastructure

## 12) Developer operations

Start:
```bash
docker compose up -d --build
```

Rebuild frontend only:
```bash
docker compose build sim-frontend && docker compose up -d sim-frontend
```

Rebuild backend only:
```bash
docker compose build sim-backend && docker compose up -d sim-backend
```

Tail backend logs:
```bash
docker compose logs -f sim-backend
```

## 13) Suggested paper positioning

When citing this artifact in a paper, position it as:
- an executable reference implementation of policy-constrained semantic discovery,
- a controlled experimentation environment,
- and a communication tool for complex dataspace workflows.
