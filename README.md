# Dataspace Simulator

The simulator is a standalone, interactive dataspace environment for research and teaching.
It lets users experience end-to-end dataspace behavior visually, including participant
discovery, catalog visibility, policy-based access control, semantic search, contract
negotiation, and data transfer.

The focus is not protocol compliance, but conceptual correctness and reproducibility.

## Purpose

- Demonstrate dataspace fundamentals in an interactive and explainable way
- Provide a controllable testbed for semantic discovery with DCAT and SPARQL
- Show how credential-based policies affect visibility and access decisions
- Offer a reproducible local environment with no external dependencies

## Scope and non-goals

What it includes:
- **Participants** with claims, such as their industry or role, on a map you can drag around
- **Publishing** data with metadata and an access policy, from the UI or through the API
- **Discovery:** browse a provider's catalog, or search all of them by text and metadata. You only see
  what your claims allow.
- **Contracts and transfer:** negotiation checks the policy again, then the data arrives at the consumer
- **A Vocabulary Hub** per dataspace, with catalog profiles, and alignments that widen a search to data
  in related models
- **A Metadata Validator** that checks catalog entries with SHACL
- **Real semantics:** metadata is stored as RDF in Apache Fuseki and queried with SPARQL

The hub and the validator are off at first: switch them on in the Dataspace services panel.

What it does not include:
- Full DSP/EDC interoperability
- Production-grade trust infrastructure and identity federation
- Real network-level data plane implementation

## Quick start

You need git and Docker with Compose. The defaults work as they are; to change them, copy
`.env.example` to `.env`.

```bash
docker compose up -d --build
```

On first startup, the backend creates one Demo dataspace from the construction demo scenario,
with preset participants and sample assets (including multiple product passports for
NordBeton).

The sidebar lists the dataspaces grouped by the scenario they came from. New dataspace offers
each scenario as a card. A dataspace's menu renames it, resets it to its scenario (or clears
one without a scenario), and deletes it with everything it holds.

After every restart the backend indexes all entries again, which can take a few minutes. Until
it is done, creating or resetting a dataspace is slow.

Open:
- Simulator UI: `http://localhost:4000`
- Backend API: `http://localhost:4001`
- Fuseki UI: `http://localhost:4030`
- SHACL validator API: `http://localhost:4040/docs`

To reset to a clean first-run state (and re-apply demo seed data):

```bash
docker compose down -v
docker compose up -d --build
```

## Try it

In the Demo dataspace:

1. Click NordBeton AG and publish a file with **Publish Asset**, policy Open.
2. Click Stahlwerk Weber, open **Browse Dataspace** and find it, with **View Catalog** or
   **Semantic Search**.
3. Click **Request Contract**: the file arrives in Stahlwerk Weber's Data Storage.
4. Publish another file with policy Industry, `construction`: Stahlwerk Weber, a manufacturer, does
   not see it.

## Runtime architecture

| Component | Role | Port in its container |
|---|---|---|
| `sim-frontend` | React-based interactive simulator UI | 3000 |
| `sim-backend` | Node.js API, policy checks, state machine, persistence | 3001 |
| `sim-fuseki` | RDF store and SPARQL endpoint for semantic metadata | 3030 |
| `sim-validator` | Semantic Treehouse's SHACL validator (pyshacl), a published image | 8000 |

Persistence:
- SQLite database inside backend container (`/data/simulator.db`), including dataspace
  settings and catalog profile files
- Fuseki dataset in Docker volume (`fuseki-data`)

## Project structure

```text
dataspace-simulator/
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
  frontend/
    src/
      components/        visualization and interaction components
      pages/             application pages
  scenarios/             The scenarios, a folder each, and the catalog profiles they share
  demo-files/            Files to upload during a demo, e.g. the CCAM-DCAT-AP draft
  scripts/               Makes a profile's vocabulary file
  docker-compose.yml
  README.md
```

## Scenarios

A scenario fills a new dataspace with participants and entries. The built-in ones are in
`scenarios/`; its [README](scenarios/README.md) describes them, and how to write your own or load
them from another folder.

## Related documentation

- `scenarios/README.md` for the scenarios and how to make one
- `DOCUMENTATION.md` for how each part works, the technical design and the API

Earlier versions also held an agent service, a gateway for agent clients and the FPSL scenarios. The
tag `before-lab-split` still has them.
