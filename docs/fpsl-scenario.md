# FPSL scenario: realistic data and a planner-driven loop

Background for the FPSL scenarios (`backend/scenarios/fpsl.json` and `fpsl-pipeline.json`, #29):
where they come from, how to give them the faults of real data without pointing at real companies,
and how the planner agent drives them.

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

## Two runs driven by the planner

In the real project, the **party that needs the data** (the shared planner) receives orders,
finds out what does not translate, and goes back to the hauliers. Two scenarios demonstrate
that, with the same participants, data and STH seed:

- **`fpsl`**: the planner maps the hauliers' formats to its model with their help, until each
  mapping is *sufficient*: every required field mapped or marked as having no equivalent, the
  code lists mapped, the orders not to share recorded, the questions answered or recorded as
  open, and the mapping confirmed by the haulier.
- **`fpsl-pipeline`**: the planner then puts each mapping to work. A mapping made for its own
  sake proves little; gaps show when it drives a real translation whose result feeds the
  matching application. The planner generates a translation from its STH mappings, translates
  the haulier's orders and runs the matching, and resolves what fails with the haulier.

How to run them: `.github/skills/scenario-run/fpsl.md`.

### Actors

- **Planner agent** (participant *Shared Container Planner*). It owns the universal order model and the
  code lists in Semantic Treehouse. In `fpsl-pipeline` it also has the gateway's pipeline tools:
  sssom-to-jsonata to generate a translation, message-translator to translate, and its matching
  application (`matching-service`) to assess.
- **Haulier participants.** Each publishes its order data product in its own format and has an
  agent. The agent is its own domain expert: what its data does not tell, it estimates and says
  so. (`ask_domain_expert`, #33, would let a person answer instead.) In `fpsl-pipeline` it decides
  when its orders may enter the planner's pipeline.
- **Semantic Treehouse.** It holds the universal model and its description, the code lists (container
  types, shipping lines, locations), per haulier a message model and a mapping to the universal
  model, and issues for open questions. The mappings in STH are the source of truth; the
  translation is generated from them.

### The loop

```mermaid
flowchart LR
  M[Map in STH: model and code lists] --> H{Haulier confirms and releases}
  H --> G[Generate: sssom-to-jsonata]
  G -->|questions| M
  G --> C[Translate: message-translator]
  C -->|failed / filtered| T[Triage]
  C -->|universal orders| D[Assess: matching-service]
  D -->|corrupted / unmatchable| T
  D -->|matches, empty km saved| R[Report]
  T -->|mapping fault| M
  T -->|code-list gap| L[Add or map entries in STH code lists]
  T -->|meaning unclear, haulier rule, data quality| Q[Ask the haulier: STH issue]
  L --> G
  Q --> M
```

Triage sorts each failed or filtered order into one of these:
- **mapping fault:** fix the mapping in STH and generate again (or, for the translation alone, change
  it with a reference to an STH issue);
- **code-list gap:** add an entry, or map the haulier's code to the planner's;
- **haulier's own rule:** ask the haulier, then record it in the mapping as a filter;
- **source data quality:** report it to the haulier through an issue, which it acknowledges;
- **out of scope:** accept it.

Each round is measured: the share of raw orders translated, the share of universal orders that can
be matched, the number of open issues, and the empty km saved. The planner records each round in an
STH issue; the numbers should rise round by round.

### The data boundary

The planner never reads a haulier's orders. If it could, it would work around the hauliers instead
of asking them, which is what the demonstrator is about. The gateway's pipeline tools work by
reference: they take a data product's id, fetch the orders themselves, and return counts, failures
grouped by kind and short excerpts (the order's position in the data product, the field and the
error), as a platform operator would see them.

A haulier releases its orders to the pipeline, typically once it has confirmed the mapping, and can
withdraw them. Before that, no pipeline tool touches them, so the planner cannot learn a haulier's
values from the errors of a mapping nobody agreed to. After release, a few orders also go to
sssom-to-jsonata as examples, but not to the planner.

Every change the planner makes to the translation directly, rather than through STH, must cite an STH
issue, so the hauliers can see every deviation from the agreed mapping.

### What runs in the scenario

![FPSL scenario: what runs, and how the agents interact](fpsl-scenario.drawio.svg)

Six OpenCode agents, one per participant, reach the dataspace and Semantic Treehouse only through
`sim-gateway`, each with its own token and STH account. They never talk to each other directly:
the planner opens an issue in the STH project `fpsl`, the gateway pushes it as an event to the
haulier it concerns, and that haulier answers with a message model, code lists and a new issue.
The planner maps the model to UniversalOrder and asks the haulier to check it. The figure
shows `fpsl`. In `fpsl-pipeline` the planner also reaches sssom-to-jsonata, message-translator
and matching-service, which run on the host, through the gateway's pipeline tools. `sim-agent`
is not part of either run.

### Building blocks and gaps

| Needed | Exists | Gap |
|---|---|---|
| Mapping and code lists in the hub | STH MCP tools through the gateway: `save_mapping`, `add_codelist_entries`, `get_mapping_version_sssom` (#32) | STH's SSSOM gives a code list entry by its code only: a lookup from code to code can be generated, a place's coordinates cannot (#51) |
| A haulier releases its orders | `release_orders_to_pipeline` (#60) | |
| Generate the translation | sssom-to-jsonata, through `generate_translation_mapping` and the session tools (#61) | Not yet tried in an agent run |
| Translate | message-translator, through `translate_orders` and `get_translation_run` (#60) | |
| Assess | matching-service, through `run_matching` (#60) | A full-size data set (see *Volume and the generator*) |
| Ask a haulier | STH issues; the haulier agents answer, with flagged estimates | A person as expert: `ask_domain_expert` (#33) |
| Realistic faults | Anonymised mappings and code lists (`reference/fpsl/`), samples (`content/fpsl/`) | Generator per option G; fault rates from the real outcomes |

The three services run on the host from their own repositories; the gateway only knows their URLs.
Its pipeline state (releases, translation mapping versions, runs) is kept per dataspace in the
gateway. Details: `DOCUMENTATION.md`, `pipeline.py`.

### Open questions

- **Engines:** decided: the FPSL services themselves run locally next to the simulator, not minimal
  equivalents, and no data goes to the project's hosted services. Whether the public simulator may
  point to them (licensing) still needs checking.
- **Where the translation rules come from:** decided: sssom-to-jsonata generates them from the STH
  mappings; the planner may change the result directly, citing an issue. How often it needs to is
  itself a measure of how complete the mapping in the hub is.
- **Code lists versus lookup tables:** the lookup tables are generated from the STH code list
  mappings at each generation. Values that SSSOM does not carry, such as coordinates, are not
  (#51).
- **Agents:** decided: a planner and five haulier agents working through STH issues; the haulier
  agents are their own experts.
- **Scale:** is one week enough to show the loop and its effect, or are two needed for the
  differences between days? Data products may need to hold a period of orders, rather than one
  file each.
