# Simulator Technical Documentation

This document describes the technical design and runtime behavior of the Dataspace Simulator.

## 1) System overview

The simulator consists of four containers:

| Service | Tech | Responsibility | Port in its container |
|---|---|---|---|
| `sim-frontend` | React + Framer Motion | UI, interaction, visual workflow rendering | 3000 |
| `sim-backend` | Node.js + Express | API, persistence orchestration, policy checks, state machine | 3001 |
| `sim-fuseki` | Apache Jena Fuseki | RDF graph storage, SPARQL queries | 3030 |
| `sim-validator` | Python, pyshacl | SHACL validation of catalog entries (Semantic Treehouse's json-ld-validator) | 8000 |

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

## 3) Frontend modules

### `frontend/src/components/MacroView.jsx`

Root visualization surface:
- nodes/connector positioning
- beams and pulses for discovery, negotiation and transfer, so people can follow each step
- node assets loading and local updates
- polls the dataspace's assets every 4 seconds while the tab is visible, so an asset another
  program publishes through the API, or one published in another tab, appears without a reload,
  runs the Metadata Validator again and gets an activity log line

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
- the metadata fields of the catalog's profile: mandatory ones are there from the start, others can be
  added

### `frontend/src/components/hooks/useViewState.js`

Canvas pan/zoom logic.

Implementation detail:
- middle-mouse pan uses immediate x/y updates for direct control
- zoom remains eased

## 4) API reference (key endpoints)

Base URL: `http://localhost:4001/api`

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
- `providerNodeIds` (optional): search only these providers
- `fieldFilters: [{ path, value }]` (optional): `path` is a list of property IRIs from the
  catalog's profile
- `schemaProfiles` (optional): IRIs of data standards; an entry must name one of them
- `useAlignments`, `minCoverage` (optional): also accept data standards with an alignment to one of
  these (see section 7)
- `limit`

### Vocabulary Hub
Answers 409 while the dataspace's hub is off. All take `?dataspaceId=<id>`.
- `GET /vocabhub/profiles`, `GET /vocabhub/profiles/:id`
- `GET /vocabhub/alignments?target=<profile>&minCoverage=<0..1>`
- `GET /vocabhub/catalog-profiles`
- `POST /vocabhub/profiles`, `DELETE /vocabhub/profiles/:id`: upload and remove a catalog profile

### Scenarios
- `GET /scenarios`: the built-in ones and those in `EXTRA_SCENARIOS_DIR`

### Negotiation/Transfer
- `POST /negotiate`
- `GET /negotiate/:id`
- `POST /transfer`

### Dataspaces
- `GET /dataspaces`: each with its scenario and its participant and asset counts
- `POST /dataspaces` with `{ name, scenarioId? }`: creates it and loads the scenario
- `PATCH /dataspaces/:id` with `{ name }`
- `POST /dataspaces/:id/reset`: back to its scenario, or empty without one
- `DELETE /dataspaces/:id`: removes it with everything it holds, in SQLite and Fuseki

### Dataspace settings and validation
- `GET /dataspaces/:id/settings`
- `PATCH /dataspaces/:id/settings` with `{ vocabHub }`, `{ validator: { enabled } }` or
  `{ catalog: { profileId } }`
- `GET /dataspaces/:id/catalog-model`: the fields of the catalog's profile, with how many entries
  fill each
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
- each entry is a `dcat:Dataset` with the fields of the catalog's profile
- nested parts, such as distributions, get IRIs under the dataset's own IRI, so a dataset and
  everything it owns are replaced or deleted together
- named graphs per publisher and dataspace

## 6) Semantic pipeline details

The semantic endpoint is catalog-first:

1. Load all assets from SQLite.
2. Apply policy visibility against `consumerNodeId` claims.
3. Build visible dataset ID set.
4. Execute SPARQL limited to visible IDs.
5. Read the matching entries back from Fuseki, so a result has every field of its entry.

This prevents semantic search from exposing non-visible datasets.

### SPARQL filtering dimensions

- Free text matches the top-level fields of the catalog's profile.
- Field filters match any field path that the profile defines, nested ones included. Other paths are
  ignored. The UI shows how many entries fill each field.
- Data standards match the field that the profile names for them, `dct:conformsTo` by default.

## 7) Vocabulary Hub

Each dataspace can run a Vocabulary Hub: a dataspace service that joins the ring through its
own connector. It is drawn as a circle where participants are cards. Switch it on in the
Dataspace services panel; it only answers while it sits on the ring.

It holds:
- **profiles and alignments** from a scenario's catalogue export, used to widen semantic
  search along alignments;
- **catalog profiles:** SHACL shapes that define catalog entries (e.g. mobilityDCAT-AP,
  DCAT-AP), shipped with a scenario or uploaded in the hub dialog.

In the hub's Catalog profiles tab a dataspace chooses which profile its catalog uses. The
publish form, the entry view and the semantic search then follow that profile's fields. Without a
hub, or with nothing chosen, the catalog falls back to the simulator's default profile. Each profile
also names the field in which an entry gives its data standard; it defaults to `dct:conformsTo` and
can be changed per profile.

### Alignments in the Vocabulary Hub

A consumer that can use data in profile X can also use data in any profile with an alignment to X.
A search on X alone misses those datasets; the hub reveals them. With `useAlignments`, the backend
first asks the hub which profiles align to the chosen ones, then searches for all of them.

The rules:
- **Alignments have a direction.** One that turns Y into X says nothing about turning X into Y. The
  search looks for alignments with X as the target: profiles whose data can be expressed as X.
- **Alignments are partial.** Each has a coverage: how much of the target profile the source can
  fill. It travels with every result, next to the alignment that reached it (`reachableVia`), and
  `minCoverage` leaves out alignments that are too thin. A plain "reachable" would overstate what a
  consumer gets.
- **Alignments are not chained.** With Z to Y and Y to X, a search on X does not find Z. Two
  alignments compose to the fields both cover, not to a product of their percentages, so two of 70%
  can leave almost nothing.

### Metadata Validator

The Metadata Validator is a service of the Vocabulary Hub: switch it on under the Vocabulary
Service in the Dataspace services panel. It checks every catalog entry against the shapes of
the catalog's profile with real SHACL validation, and only reports; it never blocks a publish
from the UI. A program that publishes with `requireValid` is refused while its entry has violations.

It is drawn as a small disc on the hub's rim, showing how many entries have no violations.
The disc opens the hub dialog's Validation tab, which lists the violations by field, with
warnings and every entry folded below. Each entry view shows a badge with the entry's
findings. The validator runs again after a publish, edit or delete, and after the catalog
changes profile.

Entries refer to code-list concepts by IRI, and the shapes check those concepts' schemes and
classes. A profile therefore carries the concepts its entries use as a vocabulary file, which
the validator adds to the data it checks, together with what the hub knows about resources
the entries point at, such as the profile a distribution conforms to.

## 8) Policy evaluation model

Each participant (node) has claims, and can be a provider, a consumer or both. A policy is a set of
constraints on those claims, for example that `industry` is one of a list of values.

Example claim keys used in simulator flows:
- `industry`
- `orgRole`
- participant identifier / DID-like values

Policy effects:
- catalog inclusion/exclusion
- negotiation acceptance/termination

## 9) Negotiation and transfer sequence

Sequence (auto mode):
1. Consumer sends `POST /negotiate`.
2. Backend creates negotiation, checks the policy again and advances state asynchronously.
3. Frontend polls `GET /negotiate/:id`.
4. On `AGREED`, frontend triggers `POST /transfer`.
5. Backend records transfer and copies payload to consumer received store. That copy is the whole
   transfer: there is no data plane.
6. Frontend updates consumer storage view.

Semantic-result action path:
- `Request Contract` can run with auto-transfer option.

## 10) File payload handling

Publish accepts `JSON`, `CSV`, `TXT`.

Behavior:
- `JSON`: parsed if valid, otherwise treated as text
- `CSV/TXT`: stored as text payload

Payload is persisted in:
- `assets.asset_content`
- `received_data.asset_content` (after transfer)

## 11) Configuration

Relevant environment variables:
- `PORT` (backend)
- `DB_PATH`
- `FUSEKI_URL`
- `FUSEKI_DATASET`
- `FUSEKI_USERNAME`
- `FUSEKI_PASSWORD`
- `VALIDATOR_URL`
- `EXTRA_SCENARIOS_DIR`: a folder with more scenarios (see `scenarios/README.md`). In `.env` it is the folder
  on your machine; the container sees it as `/extra-scenarios`.
- `AUTO_ACCEPT_NEGOTIATIONS`

## 12) Known limitations

- single local deployment simulates multiple participants
- no full DSP/EDC connector runtime path
- simplified transfer semantics vs. production data plane
- no cryptographic identity/trust infrastructure

## 13) Developer operations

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

## 14) Suggested paper positioning

When citing this artifact in a paper, position it as:
- an executable reference implementation of policy-constrained semantic discovery,
- a controlled experimentation environment,
- and a communication tool for complex dataspace workflows.
