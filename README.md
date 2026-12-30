# Dataspace Simulator

The simulator is a standalone, interactive dataspace environment for research and teaching.
It lets users experience end-to-end dataspace behavior visually, including participant
discovery, catalog visibility, policy-based access control, semantic search, contract
negotiation, and data transfer.

The focus is not protocol compliance, but conceptual correctness and reproducibility.
This makes the simulator suitable as the primary artifact for a semantics-focused paper.

## Purpose

- Demonstrate dataspace fundamentals in an interactive and explainable way
- Provide a controllable testbed for semantic discovery with DCAT and SPARQL
- Show how credential-based policies affect visibility and access decisions
- Offer a reproducible local environment with no external dependencies

## Scope and non-goals

What it includes:
- Interactive UI for participants, catalogs, semantic search, negotiation, and transfer
- Policy engine that evaluates access constraints against participant claims
- RDF/DCAT metadata indexing in Apache Fuseki with SPARQL querying
- SHACL validation of catalog entries against the catalog's profile
- Persistent local state via SQLite and Docker volumes

What it does not include:
- Full DSP/EDC interoperability
- Production-grade trust infrastructure and identity federation
- Real network-level data plane implementation

## Quick start

New machine, or want an agent to run it? `docs/setup.md` goes from a clean machine to a running
demo, step by step, marking what an agent can do and what you must do by hand.

```bash
docker compose up -d --build
```

On first startup, the backend creates one Demo dataspace from the construction demo scenario,
with preset participants and sample assets (including multiple product passports for
NordBeton).

The sidebar lists the dataspaces grouped by the scenario they came from. New dataspace offers
each scenario as a card. A dataspace's menu renames it, resets it to its scenario (or clears
one without a scenario), and deletes it with everything it holds.

Open:
- Simulator UI: `http://localhost:4000`
- Backend API: `http://localhost:4001`
- Fuseki UI: `http://localhost:4030`
- SHACL validator API: `http://localhost:4040/docs`
- Agent service health: `http://localhost:4050/health`
- Participant gateway (MCP): `http://localhost:4060/mcp`, health at `http://localhost:4060/health`

To reset to a clean first-run state (and re-apply demo seed data):

```bash
docker compose down -v
docker compose up -d --build
```

## Runtime architecture

| Component | Role | Port |
|---|---|---|
| `sim-frontend` | React-based interactive simulator UI | 3000 |
| `sim-backend` | Node.js API, policy checks, state machine, persistence | 3001 |
| `sim-fuseki` | RDF store and SPARQL endpoint for semantic metadata | 3030 |
| `sim-validator` | Semantic Treehouse's SHACL validator (pyshacl), a published image | 8000 |
| `sim-agent` | Runs the scenario's agent participant with an OpenAI-compatible LLM | 8000 |
| `sim-gateway` | MCP endpoint for agent clients: the dataspace and Semantic Treehouse as one participant | 8000 |

Persistence:
- SQLite database inside backend container (`/data/simulator.db`), including dataspace
  settings and catalog profile files
- Fuseki dataset in Docker volume (`fuseki-data`)

## Functional model

### 1) Participants and credentials

Participants (nodes) represent organizations in a dataspace. Each node can carry claims
such as `industry` and `orgRole` and role capabilities (`provider`, `consumer`).

These claims are evaluated by policies during catalog and negotiation phases.

### 2) Publish

A provider publishes an asset with:
- Base fields: title, description, filename
- Optional policy template
- Metadata fields from the catalog's profile: the mandatory ones are in the form from the
  start, the others can be added
- File payload (`JSON`, `CSV`, or `TXT`)

On publish:
- Asset and payload are persisted in SQLite
- Semantic metadata is converted to RDF/DCAT and indexed in Fuseki

An agent publishes through the gateway's `publish_asset` tool, as its own participant. Its
entry is checked against the catalog profile first and only published without violations.
The UI picks it up within a few seconds, without a reload.

### 3) Discovery and catalog access

The consumer discovers available providers and requests catalogs.
Catalog responses are policy-filtered first, based on the consumer's claims.

This is intentional: semantic ranking is only applied within policy-visible assets.

### 4) Semantic search

Semantic search follows a catalog-first strategy:
1. Determine visible assets using policy checks
2. Restrict semantic query scope to those visible dataset IDs
3. Run SPARQL in Fuseki for semantic refinement

Supported query styles:
- Free-text search over the top-level fields of the catalog's profile
- Filters on any field of that profile, nested ones included, each showing how many entries
  fill it
- A data-standard filter on the field the profile names, optionally widened along the
  Vocabulary Hub's alignments
- Combinations of the above

### 5) Negotiation

The negotiation state machine models:
- `REQUESTED -> OFFERED -> AGREED`
- or `TERMINATED` on policy denial

Policy is checked again at negotiation time to model access enforcement at contract phase.

### 6) Transfer

After `AGREED`, transfer is initiated and completed through the backend state machine.

In this simulator, transfer means:
- provider asset payload is copied to the consumer-side received store
- transfer lifecycle is persisted and visualized

This models functional transfer semantics, not low-level data-plane transport.

### 7) Vocabulary Hub

Each dataspace can run a Vocabulary Hub: a dataspace service that joins the ring through its
own connector. It is drawn as a circle where participants are cards. Switch it on in the
Dataspace services panel; it only answers while it sits on the ring.

It holds:
- **profiles and alignments** from a scenario's catalogue export, used to widen semantic
  search along alignments;
- **catalog profiles:** SHACL shapes that define catalog entries (e.g. mobilityDCAT-AP,
  DCAT-AP), shipped with a scenario or uploaded in the hub dialog.

In the hub's Catalog profiles tab a dataspace chooses which profile its catalog uses. The
publish form, the entry view and the semantic search then follow that profile's fields. Without a hub, or with nothing chosen, the
catalog falls back to the simulator's default profile. Each profile also names the field in
which an entry gives its data standard; it defaults to `dct:conformsTo` and can be changed per
profile.

`demo-files/ccam-dcat-ap-draft` holds an illustrative CCAM-DCAT-AP: mobilityDCAT-AP 3.0.0 plus
one mandatory field, the SAE J3016 automation level. Upload all nine files to the FUSE4CCAM
dataspace's hub, set the data standard field to the one mobilityDCAT-AP uses, and use the
profile for the catalog. The search then offers automation level, filled by none of the
existing entries until someone publishes one with it, and the Metadata Validator counts
every existing entry as failing until then.

### 8) Metadata Validator

The Metadata Validator is a service of the Vocabulary Hub: switch it on under the Vocabulary
Service in the Dataspace services panel. It checks every catalog entry against the shapes of
the catalog's profile with real SHACL validation, and only reports; it never blocks a publish
from the UI. An agent's publish through the gateway is checked first and refused while it has
violations.

It is drawn as a small disc on the hub's rim, showing how many entries have no violations.
The disc opens the hub dialog's Validation tab, which lists the violations by field, with
warnings and every entry folded below. Each entry view shows a badge with the entry's
findings. The validator runs again after a publish, edit or delete, and after the catalog
changes profile.

Entries refer to code-list concepts by IRI, and the shapes check those concepts' schemes and
classes. A profile therefore carries the concepts its entries use as a vocabulary file, which
the validator adds to the data it checks, together with what the hub knows about resources
the entries point at, such as the profile a distribution conforms to.

## Scenarios

A scenario in `backend/scenarios/` populates a new dataspace with participants and entries.
The dataspace remembers its scenario and can be reset to it.
Besides those it can declare:
- `catalogProfiles`: profiles it installs in the hub. The first becomes the catalog's
  profile in a dataspace that has not chosen one. Each has its files, and optionally the
  data-standard field (`dataStandardPath`).
- `metadataLanguage`: the language tag the title, description and other free text of
  entries are written in, e.g. `en`.
- `catalogExport`: a Semantic Treehouse catalogue export with profiles and alignments.
- `agent`: `{ participantId, mission }`, the one participant an agent runs, and its task in
  plain language. The construction demo has one.

The agent's LLM is not scenario data, since it differs per machine and needs a key. Set it in
`.env` (see `.env.example`): `AGENT_LLM_BASE_URL` and `AGENT_LLM_MODEL` default to Ollama on
the host with `qwen3.8:27b`. For a shared server, also set `AGENT_LLM_API_KEY_HEADER` and
`AGENT_LLM_API_KEY`. Only the agent service receives these.

The agent service, `sim-agent`, speaks only the OpenAI-compatible `/v1/chat/completions`
API with native tool calling, so Ollama, llama.cpp and vLLM on the host work, and so does a
remote server. `GET /health` on port 4050 reports whether the LLM answers and offers the
model, and whether `sim-backend` answers. An LLM that fails is reported, never retried.

Until the UI has controls for it, run the agent through the service's API:

```bash
curl -s -X POST localhost:4050/run -H 'Content-Type: application/json' -d '{"dataspaceId":"demo"}'
curl -s localhost:4050/run                    # status, steps, and the answer once finished
curl -s -X POST localhost:4050/run/pause      # or /run/resume, /run/stop
docker compose logs -f sim-agent              # each step: what the model says and calls
```

The run ends when the agent calls `finish` with its answer, or when it is stopped. Resetting
or deleting the dataspace stops it too. There is no step or time limit.

To run it outside Docker, with [uv](https://docs.astral.sh/uv/):

```bash
cd agent
uv sync
AGENT_LLM_BASE_URL=http://localhost:11434/v1 uv run sim-agent   # http://localhost:8000/health
uv run ruff check && uv run ruff format --check
```

Outside Docker it reaches `sim-backend` at `http://localhost:4001`; set `BACKEND_URL`,
`AGENT_HOST` or `AGENT_PORT` to change that.

### Agents through the participant gateway

An agent client such as OpenCode connects to `sim-gateway` at `http://localhost:4060/mcp`
with one participant's token, and gets that participant's view: `list_participants`,
`get_catalog`, `get_own_catalog`, `semantic_search`, `publish_asset`, and, if the participant has a Semantic Treehouse account,
an allow-list of STH's tools as `sth_*`. Every call is logged.

```bash
# A gateway token in ~/.secrets, and with --sth an account and token in a local STH dev stack;
# --sth-maintainer-of lets it create specifications and mappings in that STH project
python3 scripts/gateway-participant.py --participant fuse4ccam-mwxb5q95::tno --sth \
  --sth-maintainer-of demo-playground
# Offer STH's tools: a local STH with STH_MCP_ENABLED=1, reached from the container
STH_MCP_URL=http://host.docker.internal:8014/mcp docker compose up -d --build sim-gateway
curl -s localhost:4060/health
docker compose exec sim-gateway tail -f /data/gateway-calls.jsonl   # every tool call
```

In OpenCode, add the gateway as a remote MCP server with
`"headers": { "Authorization": "Bearer {file:~/.secrets/participant-<id>-token}" }`, and allow
only its tools, `automation_*`, and watching its events, so the agent can schedule prompts to
itself and be woken when an STH issue is opened or commented on (`docs/setup.md`).
Details, and running it with `uv run sim-gateway`, are in `DOCUMENTATION.md`.

Entries can give their metadata as a record (`dcatFields.record`), with CURIEs as keys.

An entry's content lives in its own file, named by `contentFile` relative to
`backend/scenarios/`; the scenarios keep theirs in `content/<scenario id>/<asset id>.json`.
The file is stored as text exactly as written, so any text format works; binary files do
not. Inline `content` still works too: a JSON value, stored with two-space indentation. Since
the backend reads scenarios when it starts and the image contains them, rebuild `sim-backend`
after editing a content file, then reset the dataspace to its scenario to see the change.

A scenario for agents run from outside, such as in OpenCode, lists them in `agents`: per agent its
`participantId` and its `mission`. `sthSeed` lists the files Semantic Treehouse should start from.
Its `seed.json` says what `scripts/sth-project.py seed` puts in an STH project: code lists with
their entries, message models from LinkML, and which elements link to which code list. Slugs
are unique across STH, so each seeded slug gets the project's slug as prefix.
A participant can also have:
- `declaredModel`: the message model and code lists it would put in STH when asked, which may be
  incomplete on purpose;
- `expertKnowledge`: what its domain expert knows, for the person playing that expert;
- `expectedOutcome`: what a good run produces, for checking it.

Files are relative to `backend/scenarios/`, in `sth-seed/`, `declared/`, `experts/` and `expected/`,
each with a folder per scenario. The backend checks they exist but serves none of them, so an agent
cannot read them. `reference/` holds the source schemas the expected outcomes are based on.

FPSL is based on the Future-Proof Small Logistics project: five container hauliers and a shared
container planner. The companies and their data are fictional; the formats and their faults follow
the project. `fpsl` gives the planner and each haulier an agent: the planner maps the hauliers'
order formats to its universal order model with their help, until each mapping is sufficient.
`fpsl-pipeline` goes on: the planner generates a translation from its mappings, translates the
hauliers' orders and matches them through the gateway's pipeline tools, without ever reading
the orders, and resolves what fails with the haulier. See `docs/fpsl-scenario.md`.

To run a scenario with OpenCode agents, ask a coding agent to use the skill
`.github/skills/scenario-run/`: it talks you through the STH project (fresh or cleaned, then
seeded), the participants' tokens and agent folders, starting each agent with its prompt,
what to watch, and stopping, exporting and resetting the run. Its scripts are
`scripts/sth-project.py` and `scripts/agent-run.py`; `fpsl.md` there covers FPSL.

FUSE4CCAM describes its entries in mobilityDCAT-AP 3.0.0 (draft), and also ships 1.1.0. The
3.0.0 profile's `vocabulary-subset.ttl` holds the code-list concepts its entries use. It is
generated, so regenerate it after changing the entries:

```bash
DIR=backend/scenarios/catalog-profiles/mobilitydcat-ap-3.0.0
IMG=$(docker compose config --images | grep shacl-validator)
docker run --rm -v "$PWD":/w --entrypoint sh $IMG -c \
  "cd /app && poetry run python /w/scripts/vocabulary-subset.py /w/backend/scenarios/fuse4ccam.json /w/$DIR/*shapes.ttl /w/$DIR/*range*.ttl" \
  > $DIR/vocabulary-subset.ttl
```

FUSE4CCAM UC3 (`fuse4ccam-uc3`) covers traffic management at the Helmond and Hamburg pilot
sites with the same profile, and has its own subset, `vocabulary-subset-fuse4ccam-uc3.ttl`.
Regenerate it the same way, from `fuse4ccam-uc3.json`.

The DigiLab scenario shows the same discovery outside mobility. Its records follow DCAT-AP
3.0.1 and name their data standard in `dct:conformsTo`. Switch its hub on and search for OGC
SensorThings data: with alignments, the search also returns lab, tower, air quality and flux
datasets, each saying which alignment reached it. The raw logger stream stays out, because
alignments are never chained.

FAIR2Grow (`fair2grow`) is the bottom-up case of DigiLab TK. WUR publishes the logical model
of its greenhouse data in Semantic Treehouse, and its record names that model in the dataset's
`dct:conformsTo`. The distribution's `dct:conformsTo` names the Frictionless binding: how the
CSV export packages that model. The hub holds a real STH catalogue export, with that model, a model derived
from SAREF4AGRI and SOSA, and the alignments between them. Only their coverage is hand-written.
Switch its hub on, browse as NLR and search for data conforming to "FAIR2Grow on SAREF4AGRI".
Without alignments, only TNO's illustrative dataset matches. With alignments, WUR's export
joins at 78% coverage. The 4TU publication of the same experiment never appears, because its
record names no data standard. The scenario's subset is `catalog-profiles/fair2grow/vocabulary-subset.ttl`,
generated from `fair2grow.json`.

PLIADES UC4 (`pliades-uc4`) is about finding vehicle data in the shape a consumer can use. It
uses mobilityDCAT-AP 3.0.0 with its own subset, `vocabulary-subset-pliades-uc4.ttl`, generated
from `pliades-uc4.json`. Switch its hub on, browse as AVL and search for data conforming to
"[ROS 2 profile] GNSS Fix". Without alignments only UC3M's ROS 2 recordings match. With
alignments, CERTH's GNSS fixes join at 95% coverage, and the NMEA logs of Vicomtech and
BasqueCCAM at 60%. Prague's public transport positions reach only 25%, so they appear only once
the threshold drops below its default of 50%. The 95% says that CERTH's own data model is the
ROS 2 NavSatFix message under another name. Its CSV was in fact extracted from the same UC3M
recordings.

## Semantic implementation details

### Data model

Assets are indexed as `dcat:Dataset` resources with common fields like:
- `dct:title`, `dct:description`, `dct:identifier`
- `dcat:keyword`, `dcat:theme`
- `dct:spatial`, `dct:temporal`
- any other field the catalog's profile defines

Nested parts of an entry, such as distributions, get IRIs under the dataset's own IRI, so a
dataset and everything it owns are replaced or deleted together.

### Named graphs

RDF is stored in named graphs grouped by publisher and session context.
This improves conceptual isolation and supports cleaner argumentation for multi-party data
spaces (even though runtime is simulated in a single local deployment).

### Query behavior

SPARQL queries are generated by backend code and include:
- catalog-derived dataset ID restrictions
- optional text matching across the top-level fields of the catalog's profile
- optional constraints on any field path that profile defines

The query only decides which datasets match. Their contents are then read back from Fuseki
as records, so a result carries every field it has.

## Policy model

Policies are represented as constraint sets and evaluated against consumer claims.
The evaluator supports practical claim checks (for example `In` over values like industry,
role, or participant identifier).

Policy effects appear in two places:
- Catalog visibility (what can be discovered)
- Negotiation decision (what can be contracted)

## Visual simulation model

The UI intentionally visualizes control flow:
- discovery pulses
- control plane request/response beams
- negotiation states
- data transfer states

This is used as explanatory instrumentation for teaching and for paper figures/demo videos.

## Project structure

```text
simulator/
  backend/
    server.js            API and orchestration
    db.js                SQLite schema and persistence access
    semantic.js          RDF mapping, Fuseki IO, SPARQL search
    record.js            Catalog entries as records, independent of any profile
    policy.js            Policy evaluation
    state-machine.js     Negotiation and transfer lifecycle
    vocabhub.js          Vocabulary Hub: profiles and alignments per dataspace
    catalogprofiles.js   Catalog profile files and the fields their shapes define
    validator.js         Checks a catalog against its profile with the SHACL validator
    scenarios.js         Scenario loading
    scenarios/           Scenario presets, with catalog-exports/, catalog-profiles/ and content/
  agent/                 sim-agent: Python (uv), runs a participant with an LLM; and sim-gateway
  frontend/
    src/
      components/        visualization and interaction components
      pages/             application pages
  demo-files/            Files to upload during a demo, e.g. the CCAM-DCAT-AP draft
  scripts/               A profile's vocabulary file; gateway and STH access for a participant;
                         an STH project for a run (sth-project.py); a run's agents (agent-run.py);
                         a run's STH as a replay (sth-replay.py)
  sth-replay/            Read-only replay of a run's STH project with a timeline, for Cloud Run
  secrets/               Gateway participants and tokens, gitignored, mounted into sim-gateway
  docker-compose.yml
  README.md
  PRESENTATION.md
```

## Why this is paper-ready

The simulator is suitable as the central artifact for a semantics paper because it provides:
- Controlled experimentation under reproducible local conditions
- Clear separation of policy filtering and semantic ranking
- Explainable UI traces for each phase of discovery and access
- Explicit RDF/SPARQL implementation that can be inspected and replicated

## Limitations (to state explicitly in the paper)

- Single deployment simulates multiple participants; no real distributed trust fabric
- No full connector protocol stack (DSP/EDC) in runtime path
- No binary data-plane implementation beyond local transfer semantics

These limitations are acceptable for early-stage semantic workflow validation and
interaction-centered evaluation.

## Related documentation

- `simulator/PRESENTATION.md` for a full talk/demo script and architecture narrative
- `TEST-LOG.md` for the exploratory test record and known defects
- `USER-STORIES.md` for the stories those tests imply, including the Vocabulary Hub
  alignment extension
- `docs/fpsl-scenario.md` for the FPSL use case, realistic faults without traceable data, and a
  planner-driven scenario
