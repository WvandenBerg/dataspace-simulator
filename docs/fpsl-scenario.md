# FPSL scenario: realistic data and a planner-driven loop

Background for the FPSL scenario (`backend/scenarios/fpsl.json`, #29): where it comes from, how to give
it the faults of real data without pointing at real companies, and how a planner agent could drive
it.

## The use case in brief

**FPSL** (*Future-Proof Smart Logistics*) is a TNO Early Research Program on how logistics companies,
competitors included, can share assets without sharing their sensitive data with each other. One of
its use cases is a group of container hauliers in a seaport's hinterland. When a haulier has
unloaded an import container at a customer, it usually drives the empty box back to the terminal,
while another haulier drives an empty box out to an exporter nearby. Matching the two (container
reuse, or "street turns") saves empty kilometres. It only works if both boxes belong to the same
shipping line, are of a compatible type, and the times and places fit.

The hauliers compete, so they do not want others to see their customers, volumes or performance.
An earlier reuse platform in the same region stopped after a few years largely for that reason:
partial contribution, fear of losing customers, and too few matches.

FPSL took two steps, each with its own components (TNO GitLab, *erp-future-proof-smart-logistics*):

| Step | What | Components |
|---|---|---|
| Quick assessment | On a few weeks of historical orders per haulier: how many imports and exports could have been matched, and how many empty km would that save? | `quick-assesment-tool` (batch script), `matching-service` (as a library) |
| 1st prototype | Live orders arrive daily, are translated to one **universal order** model and matched | Ingress workflows, `message-translator`, `matching-service` (as a service), a database of raw orders with their outcome |
| Side track | Turn a mapping documented in a vocabulary hub into an executable translation | `sssom-to-jsonata` |

- **`message-translator`** takes `{mapping, message}` (JSON, XML, CSV or YAML) and returns translated,
  failed and filtered messages. Failures have codes such as `LOOKUP_KEY_NOT_FOUND`
  (`Key "x" not found in table "locations_lat"`), `SOURCE_FIELD_MISSING` and
  `EXPRESSION_EVALUATION_ERROR`; filtered messages have the filter's reason. A mapping is JSONata
  plus inline JavaScript functions, inline lookup `tables` (`$lookup(table, key)`), and pre- and
  post-transform filters. The simulator's FPSL reference mappings (`reference/fpsl/`) use this
  format. Semantic Treehouse can run it as a transformer of type *message translator*.
- **`matching-service`** takes universal orders and returns matches, empty km before and after, and a
  summary that counts corrupted orders (with the reason) and unmatchable ones. An unknown container
  type or shipping line makes an order corrupted. It runs offline, estimating distances when no
  routing key is configured.
- **`sssom-to-jsonata`** uses a language model to turn an SSSOM mapping set, which Semantic Treehouse
  exports, plus schemas and examples, into a candidate translator mapping.

## What the real data looks like

The real data was shared under an NDA and never enters this repository. What can be said about it
without pointing at anyone:

- **Two generations of formats.** The quick assessment ran on one-off exports straight from the
  hauliers' systems: CSV and spreadsheets in several styles, and EDIFACT IFTMIN from one haulier. The
  prototype receives daily JSON (and XML) feeds: from a TMS, an ERP, a planning feed, and a
  track-and-trace platform's API. The same haulier's fields changed between the two.
- **Source-level faults** (2025 exports): decimal commas, byte-order marks, `;` versus `,`, three date
  styles (`d-m-yyyy`, `dd-Mon-yy`, ISO), an obvious year typo, trailing spaces in codes, free-text
  container types, container numbers in varying notations, and terminals as in-house abbreviations.
- **Translation outcomes** (prototype, one month): per haulier, 35% to 95% of the raw orders became
  universal orders. The rest:

| Fault class | Examples (generalised) | Who fixes it |
|---|---|---|
| Out of the planner's scope | Reefers, tanks and flat racks; leased boxes or unknown owner | Nobody: correct behaviour, but it must be recognised |
| The haulier's own rules | Orders already combined internally, part loads, address still pending, decoupled exports, one order number for several containers | The haulier's expert explains; the mapping encodes it |
| Missing source values | No shipping line, no customer town, no booked date or time | The haulier (data quality) or a mapping default |
| Code-list gaps | A town missing from the location list; placeholders ("unknown", "follows"); truncated names; a company name used as a place; container type codes such as `#hq` | The code list or the mapping |
| Inconsistent times | Pick-up window ending after the delivery window starts | The haulier, or a rule about which time is meant |
| Mapping bugs | A lower-case function called on an empty value | The mapping |

Several of these are semantic, not technical. Is a time local or UTC? Does an empty time mean "any
time" or "the morning"? Is `oocl` the same shipping line as `cos`? Is `4510` a `45G1`? A rule such
as "OOCL counts as COSCO" lives in a code list, not in the matching algorithm. These are exactly the
alignment questions a vocabulary hub should make explicit.

## Realistic faults, without pointing at a haulier

### What makes data traceable

With only a handful of companies, little is needed to recognise one:

1. **Identity:** names, order numbers, container numbers, references, contact codes.
2. **System fingerprint:** field names, structure, date style, a platform's API shape.
3. **Business fingerprint:** customer towns, lanes, volumes per day, shipping-line mix, timing
   patterns.
4. **Rare values:** a single customer site, an unusual container type, an odd depot code.

The NDA also counts a *combination* of individually harmless facts as confidential. Removing names
(1) is not enough.

### Options

| | Option | Realism | Traceability risk | Effort |
|---|---|---|---|---|
| A | **Hand-crafted samples** in each format, one per quirk (the current scenario) | Quirks yes, rates and messiness no | Low; system fingerprint remains | Low |
| B | **Fault catalogue** mined from the real outcomes (classes and rates only), injected into synthetic orders | Real fault mix and rates | Low; rates are aggregates | Medium |
| C | **Pseudonymised real records** (names and IDs replaced) | Highest | **High**: business fingerprint intact | Low, but not acceptable here |
| D | **Synthesis from distributions** (per field, values and frequencies), with rare values suppressed below a threshold | Realistic volumes and mixes | Medium: distributions are still a fingerprint | Medium |
| E | **Decouple format from profile:** give each fictional haulier a different real format than its business profile (volumes, region, fault rates) | Keeps both | Lowers linkage between the two fingerprints | Low on top of B/D |
| F | **Public value pools only:** terminals, towns, ISO 6346 types, SMDG/SCAC codes, fictional customers | Plausible values | Lowest for values | Low |
| G | **Let faults emerge:** run synthetic orders (B/D/F) through the real `message-translator` with the anonymised mappings and code lists, then through `matching-service`; compare the outcome rates with the real ones and tune | Real engines, real messages, calibrated rates | As B; nothing real leaves | Medium; needs the services |

**Recommendation:**
- G, fed by B for the fault mix and F for the values, with E on top. Keep A for small, readable
  teaching cases.
- Skip C. Use D only with coarse distributions (per day or week, rounded) and suppressed rare values.

### Volume and the generator

Matching depends on **density**: enough trips on the same day, with the same shipping line and a
compatible container type, close to each other. With fewer orders, the share matched drops faster
than the volume. The current samples (a handful per haulier) produce no matches at all.

- **Target volume:** one to two weeks at real volume. That is a few hundred orders per working day
  across all hauliers, with clearly more imports than exports: about 2,000–4,000 orders, or
  400–800 per haulier.
- **Two sizes:** a small set (tens of orders, option A) for quick tests and readable examples, and a
  full set for the loop and its numbers.
- **A generator, separate from the scenario.** A script generates the content files with a fixed
  seed, so every run gets the same data. `fpsl.json` refers to the generated files and doesn't
  contain them.
- **Calibration targets** (from the project's outcomes, rounded):
  - the import/export ratio;
  - the share of matchable orders (about two thirds);
  - a match rate between what each haulier reaches alone and an upper bound together (roughly 10%
    to 25% of exports);
  - empty km saved in the order of a few percent;
  - clear differences between days.

**Residual risk:**
- The formats themselves, field names included, still resemble real systems. With so few companies,
  someone who knows the market might recognise one.
- Options: keep field names but rename the most distinctive ones; or describe formats as "TMS
  export", "ERP XML" and so on without saying which real party uses which. Decide this together with
  the project.

## A scenario driven by the planner

In `fpsl`, the planner and each haulier have an agent: the planner maps the hauliers' formats to
its model with their help, until each mapping is sufficient. In the real project the work goes
further: the **party that needs the data** (the shared planner) receives orders, finds out what
does not translate, and goes back to the hauliers. A scenario that tests the mappings on the
orders demonstrates that loop (#62).

### Actors

- **Planner agent** (participant *Shared Container Planner*). It owns the universal order model and the
  code lists in Semantic Treehouse. It uses an assessment app (matching) that needs orders to
  calculate potential savings.
- **Haulier participants.** Each publishes its order data product in its own format and has an
  agent. The agent is its own domain expert: what its data does not tell, it estimates and says
  so. (`ask_domain_expert`, #33, would let a person answer instead.)
- **Semantic Treehouse.** It holds the universal model and its description, the code lists (container
  types, shipping lines, locations), per haulier a message model, a mapping to the universal model and
  a transformer config, and issues for open questions.

### The loop

```mermaid
flowchart LR
  A[Get orders from a haulier's data product] --> B[Map: STH mapping + transformer config]
  B --> C[Translate: message-translator]
  C -->|failed / filtered| T[Triage]
  C -->|universal orders| D[Assess: matching-service]
  D -->|corrupted / unmatchable| T
  D -->|matches, empty km saved| R[Report]
  T -->|mapping fault| B
  T -->|code-list gap| L[Add or map entries in STH code lists]
  T -->|source data / meaning unclear| Q[Ask the haulier: expert or STH issue]
  L --> C
  Q --> B
```

Triage sorts each message into one of these:
- **mapping fault:** fix the expression;
- **code-list gap:** add an entry, or map the haulier's code to the planner's;
- **haulier's own rule:** ask the expert, then encode it as a filter;
- **source data quality:** report it to the haulier through an issue;
- **out of scope:** accept it.

Each round is measured: the share of raw orders translated, the share of universal orders that can
be matched, the number of open issues, and the empty km saved. The demonstrator shows these
numbers rise round by round.

### What runs in the scenario

![FPSL scenario: what runs, and how the agents interact](fpsl-scenario.drawio.svg)

Six OpenCode agents, one per participant, reach the dataspace and Semantic Treehouse only through
`sim-gateway`, each with its own token and STH account. They never talk to each other directly:
the planner opens an issue in the STH project `fpsl`, the gateway pushes it as an event to the
haulier it concerns, and that haulier answers with a message model, code lists and a new issue.
The planner maps the model to UniversalOrder and asks the haulier to check it. `sim-agent`,
message-translator and matching-service are not part of this run.

### Building blocks and gaps

| Needed | Exists | Gap |
|---|---|---|
| The planner reads the hauliers' orders | Data products with content in the scenario | A gateway tool to read a data product's content (own, or received under a policy) (#25) |
| Mapping and code lists in the hub | STH MCP tools through the gateway: `save_mapping`, `add_codelist_entries`, `get_mapping_version_sssom` (#32) | An MCP tool to read, write and run a mapping's transformer config |
| Translate | `message-translator`, or STH's transformer | A gateway tool `translate`, or the STH tool above, working by reference (see below) |
| Assess | `matching-service` | A gateway tool `run_assessment`, working by reference; a full-size data set (see *Volume and the generator*) |
| Ask a haulier | `ask_domain_expert` (#33), STH issues | Expert knowledge per haulier written for the planner's questions |
| Realistic faults | Anonymised mappings and code lists (`reference/fpsl/`), samples (`content/fpsl/`) | Generator per option G; fault rates from the real outcomes |

**Tools work by reference.** An agent can't read thousands of orders in its context. `translate` and
`run_assessment` take references ("haulier X's orders, with mapping Y") and run on the full data in
the backend. They return counts, reasons grouped by kind, and a few examples of each, not every
record. The full results stay in the backend, so the agent can ask for more examples of one reason.

### Open questions

- **Engines:** run the FPSL services (`message-translator`, `matching-service`) locally next to the
  simulator, or build minimal equivalents with the same mapping format and messages?
  - The FPSL services give real behaviour and reuse, but make the public simulator depend on
    internal code; licensing needs checking.
  - Equivalents are self-contained but can drift from the real behaviour.
  - Either way, no data goes to the project's hosted services.
- **Where the translation rules come from:**
  - the agent writes the transformer config directly;
  - `sssom-to-jsonata` generates it from the STH mapping;
  - or both, compared: does an explicit mapping in the hub give better configs?
- **Code lists versus lookup tables:** the translator keeps lookups inline in each mapping. If STH
  code lists and code-list mappings are the source of truth, the lookup tables must be generated
  from them after each change.
- **Agents:** one planner agent with human experts for the hauliers (fits milestone 2), or a planner
  and haulier agents working through STH issues (milestone 4's two-agent test).
- **Scale:** is one week enough to show the loop and its effect, or are two needed for the
  differences between days? Data products may need to hold a period of orders, rather than one
  file each.
