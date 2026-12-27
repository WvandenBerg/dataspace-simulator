# AGENTS.md

## 1) What this project is

A standalone, local dataspace simulator for research and teaching. Six containers:

| Service | Role | Host port |
|---|---|---|
| `sim-frontend` | React + Framer Motion UI | 4000 |
| `sim-backend` | Node/Express API, policy engine, state machine, SQLite | 4001 |
| `sim-fuseki` | Apache Jena Fuseki, RDF/DCAT store queried with SPARQL | 4030 |
| `sim-validator` | Semantic Treehouse's SHACL validator (pyshacl), published image | 4040 |
| `sim-agent` | Python (FastAPI) service that runs a participant with an LLM | 4050 |
| `sim-gateway` | Python (FastMCP) MCP endpoint for agent clients, as one participant | 4060 |

The semantic layer is real: metadata genuinely becomes RDF, is stored in named graphs
partitioned by publisher and dataspace, and is queried with SPARQL. It is not mocked.

Start with `docker compose up -d --build`. See `README.md` and `DOCUMENTATION.md`.

## 2) Read these first

- `TEST-LOG.md` — verified defects, with evidence. **Check before "fixing" anything**; the
  cause is often not where the symptom appears.
- `USER-STORIES.md` — what the simulator should do, including the Vocabulary Hub alignment
  extension (US-6) that the project is building toward.
- `docs/architecture.md` — how AI agents act as participants (MCP gateway, agent clients,
  Semantic Treehouse) and why. Read it before working on `agent/` or agent issues.
- `.github/skills/scenario-run/` — the skill for running a scenario with OpenCode agents and
  STH: setting it up, watching it, exporting and resetting it. Use it when a user asks for a
  run.

## 3) Project provenance — this matters

This simulator was **extracted from a Catena-X EDC participant application**. A lot of
scaffolding survived the extraction and now refers to things that do not exist here:

- `frontend/public/silent-check-sso.html` — Keycloak shim; there is no auth in this tool.
- `cx-logo-text.svg`, BPNs, `cx-policy:` constraint keys — Catena-X vocabulary.
- `HEARTBEAT_TIMEOUT_MS` in `docker-compose.yml` and `.env.example` — **nothing implements
  it**; the only source mentions are comments saying "no heartbeat".
- `dspEndpoint` and `catalogUrl` on every participant — collected by the form, `dspEndpoint`
  is even displayed, but **neither is ever used to make a request**.
- `/api/participant/:bpn/catalog` and `/api/consumer/catalog` — called by the frontend,
  **not implemented by this backend**. They 404 and the result is silently discarded.

Before assuming a field or endpoint is wired up, grep for an actual use. Several are not.

## 4) Known traps

These are verified, not suspected. Full evidence in `TEST-LOG.md`.

**Startup work runs for minutes after every restart.** `reindexAllAssetsToSemantic()` and
`vocabhub.refreshScenarioHubs()` rewrite every dataspace in Fuseki. Until they finish,
creating or resetting a dataspace from a scenario takes far longer than usual. Both skip a
dataspace deleted while they run; keep it that way, or the deleted dataspace comes back.

**`isDemo` gates editing.** A dataspace with `isDemo: false` hides Publish Asset and
replaces the participant menu with "Managed by participant". This models participants owned
by external connectors — a distinction inherited from the parent application that means
nothing here, since nothing external is ever contacted. Dataspaces no longer carry the flag,
so `MacroView`'s default of `true` always applies.

**The dataspace list lives in the `dataspaces` table**, with the scenario each dataspace came
from in `scenario_id`. A fresh database gets one Demo dataspace from `construction-demo`,
once. At startup, any dataspace id that holds data but has no row is added under its id, so
data written under an unknown id shows up in the sidebar. An empty Data Storage panel renders
as three static dots that look exactly like a loading spinner.

**The Browse Dataspace UI lives in `BalloonGroup/popups/BrowseDataspacePopup.jsx`.** An older
`BrowseDataspacePanel.jsx` was deleted once it was confirmed unreachable, along with the
`onViewCatalog` prop chain and `catalogRequestLine` that existed only to serve it. The line
you see between two control planes is `ControlPlaneBeam`, driven by `setRingLight`. Check
imports before editing a component.

**The Vocabulary Hub is per dataspace and off by default.** Whether it runs and where it
sits live in the `dataspace_settings` table, not the browser. Hub endpoints answer 409 while
it is off, and the UI shows no hub data while it is off the ring.

**Catalog profiles drive the catalog.** Each dataspace chooses its catalog
profile in the hub (`dataspace_settings` → `catalog.profileId`). With the hub off or nothing
chosen it falls back to the default scenario's profile file, never to a list in code. Search
filters, free text, the per-field counts, the publish and edit form and the entry view all
follow that profile. Field status comes from `sh:severity`; `owl:imports` is never fetched.

**The form writes records, one node per nested path.** Publish and edit send
`dcatFields.record`. The exception is a top-level field the profile allows more than once,
such as `dcat:distribution`: the form and the entry view keep each of its nodes apart. An
edit replaces only the top-level fields the user touched and keeps the rest of the stored
record, so fields outside the profile survive. Editing any field of one distribution
rewrites every distribution from the form, which drops what the form does not show, such as
an IRI given next to a nested node.

**The data-standard field belongs to the profile.** It is stored per hub profile
(`hub_profiles.data_standard_path`) and seeded by the scenario that ships the profile. Code
only knows `dct:conformsTo` as the fallback, so a profile that names its standard elsewhere
finds nothing in the data-standard filter until that field is chosen in the hub.

**The validator sees only the data graph.** pyshacl's ontology graph takes class and
property definitions, not statements about concepts, so `validator.js` puts the profile's
vocabulary files and the hub's types of referenced resources into the data graph. The hub
types are filtered to the classes the shapes expect at the referring property: the hub also
types its profiles as `dcat:Dataset`, which would otherwise be validated as entries. A shape
that wraps its paths in `sh:or` reports no path; such findings concern their focus node.

**Loading a scenario leaves existing entries alone.** A dataspace created before a scenario's
entries changed keeps the old entries. The startup hub refresh still installs the scenario's
new profiles, and a dataspace that never chose one gets the first, so old entries end up
checked against a new profile. Reset the dataspace to its scenario, from its menu in the
sidebar, to see a scenario as it now is.

**Agent-published assets have their own policy.** `POST /api/assets` with `policy` creates
`asset:<id>` for that asset alone, deleted with it. The UI's Publish dialog still writes
the shared `sys-*` policies (TEST-LOG T-09). With `requireValid`, the candidate is validated
in a scratch graph `urn:graph:validation:<uuid>` that is dropped afterwards; catalog and
search never read those graphs.

**The agent's run lives only in `sim-agent`'s memory.** Restarting or rebuilding `sim-agent`
ends it, and nothing resumes it. The backend stops it, through `stopAgentRun`, before a reset
or delete clears its dataspace. A new path that clears a dataspace must do the same, or the
agent keeps acting on data that is gone.

**`secrets/` belongs to `sim-gateway` alone.** It holds the participants file, with each
participant's Semantic Treehouse token. Only `sim-gateway` mounts it. Never mount it
elsewhere, serve it, or move it into a scenario: an agent that can read it can act as any
participant in STH. Agent clients get only their own gateway token, from `~/.secrets`.

## 5) Conventions

Code style, commits, branches, issues and pull requests are defined in
`CODING_STANDARDS.md`. Follow it. Agent commits end with a
`Co-Authored-By` trailer (either form is accepted, see its section 1).

## 6) Checks before committing

```bash
cd frontend && npx eslint src        # 59 problems is the known baseline — do not add to it
cd frontend && npx vite build        # must succeed
cd agent && uv run ruff check && uv run ruff format --check
cd agent && uv run pytest            # the gateway pipeline's data boundary
```

The backend's dependencies only exist in its Docker image, so check backend changes there
or against the running stack.

Apart from those few tests there is no test suite. Verify behaviour against the running stack:

```bash
curl -s localhost:4050/health                       # 503 unless the LLM and backend answer
curl -s localhost:4050/run                          # the agent's run, see DOCUMENTATION.md
curl -s localhost:4060/health                       # the gateway: participants, backend, sth
curl -s localhost:4001/api/health
curl -s "localhost:4001/api/catalog?consumerNodeId=<id>"
curl -s -X POST localhost:4001/api/semantic/search \
  -H 'Content-Type: application/json' -d '{"searchText":"concrete"}'
curl -s localhost:4001/api/dataspaces/<id>/validation   # 409 unless hub and validator are on
```

Rebuild a single service with
`docker compose build sim-frontend && docker compose up -d sim-frontend`.
