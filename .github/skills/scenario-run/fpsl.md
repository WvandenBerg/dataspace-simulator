# FPSL: the planner and the hauliers

The FPSL scenario (`docs/fpsl-scenario.md`) has five container hauliers, each with its own
order format, and a Shared Container Planner that needs their orders in its universal order
model. In a run, the planner asks the hauliers through STH issues to describe their formats,
maps each to its model, and has the haulier check the mapping. Read [`SKILL.md`](SKILL.md)
for the phases; this file fills in what is FPSL's.

## Scenario and dataspace

Use the scenario `fpsl` for a new dataspace. It gives all six participants an agent; the
missions under `agents` in the scenario file state each agent's goal, and the `AGENTS.md`
templates here its working rules. Change them together.

| Participant | Id | Data (`data/` in its folder) | Template |
|---|---|---|---|
| Shared Container Planner | `container-planner` | none: it has no data product | `fpsl/planner.AGENTS.md` |
| Altrava Transport | `altrava` | `altrava-orders.json` (TMS export, Dutch fields) | `fpsl/haulier.AGENTS.md` |
| Brevando Containers | `brevando` | `brevando-orders.json` | `fpsl/haulier.AGENTS.md` |
| Corvalis Logistiek | `corvalis` | `corvalis-orders.xml` (ERP XML, Dutch) | `fpsl/haulier.AGENTS.md` |
| Eskaro Transport | `eskaro` | `eskaro-orders.json` | `fpsl/haulier.AGENTS.md` |
| Fyndra Logistics | `fyndra` | `fyndra-orders.json` | `fpsl/haulier.AGENTS.md` |

The template paths are relative to this folder (`.github/skills/scenario-run/`).

## Line-ups

Propose these, and let the user choose:

| Line-up | Agents | Good for | Cost |
|---|---|---|---|
| Full | planner and all five hauliers | The whole loop, as in the run of 2026-12-22 | Highest: every issue wakes all six agents, one model turn each |
| Small | planner, `altrava` (JSON) and `corvalis` (XML) | A quick run that still shows two different formats | About half |
| Planner alone | planner; the user answers as the hauliers | Seeing how the planner asks; the user plays each haulier's expert from `backend/scenarios/experts/fpsl/<haulier>.md` | Lowest, but the user is busy |

The planner's `AGENTS.md` names all five hauliers, so it asks all five. In the small line-up,
the issues to hauliers without an agent stay open; the user may answer them in the STH UI,
as that haulier's expert, from its expert file.

## STH seed

`sth-project.py seed <project> --scenario fpsl` creates, from
`backend/scenarios/sth-seed/fpsl/seed.json`:

- code lists `<project>-container-types` (27), `<project>-carriers` (30) and
  `<project>-locations` (31), version 1.0.0;
- message model `<project>-universal-order` 1.0.0, from `universal-order.linkml.yaml`, 23
  elements, with `container_type` linked to the container types and `container_owner` to the
  carriers. Locations is deliberately not linked: the model gives places as coordinates.

The planner's `AGENTS.md` names these slugs.

## Commands

With `<ds>` the dataspace id and `<project>` the STH project; the user runs the first block,
one line per participant in the line-up:

```bash
python3 scripts/gateway-participant.py --participant <ds>::container-planner --sth --sth-maintainer-of <project>
python3 scripts/gateway-participant.py --participant <ds>::altrava --sth --sth-maintainer-of <project>
# ... and so on for each haulier with an agent
```

You run:

```bash
python3 scripts/agent-run.py setup <run> --dataspace <ds> --scenario fpsl --project <project> \
  container-planner=.github/skills/scenario-run/fpsl/planner.AGENTS.md \
  altrava=.github/skills/scenario-run/fpsl/haulier.AGENTS.md \
  corvalis=.github/skills/scenario-run/fpsl/haulier.AGENTS.md
```

## Starting the agents

Start the hauliers first, then the planner: a haulier only hears of issues opened after its
watch is set up. Wait until each haulier has said which automations it has before starting
the next.

Starting prompt, the same for every agent:

> Follow your AGENTS.md: set up your standing watch, then carry out your mission. End by
> listing your automations.

Each agent must end with two active automations, `new-sth-issues` and `sth-issue-comments`.
A haulier then finds no issue for it yet and stops; that is right. The planner opens a
"please describe your order format" issue per haulier.

## The expected loop

1. The planner opens "<haulier>: please describe your order format", once per haulier.
2. Within about 30 seconds (`GATEWAY_EVENTS_POLL_S`) every haulier is woken. The one named
   reads its data, imports a message model and code lists, comments where they are, and
   opens "<haulier>: order format described". The others decide they have nothing to add.
3. The planner is woken by that issue, maps the format to `<project>-universal-order`, saves
   the mapping, and opens "<haulier>: please check the mapping".
4. The haulier reviews the mapping against its data and comments: confirmed, or what is
   wrong.
5. The planner is woken by the comment and fixes the mapping in a new version, or asks
   further in "<haulier>: question about your order format".
6. Once a haulier has confirmed a mapping version and nothing else is open, the planner
   says in that issue that the mapping is sufficient and asks that haulier nothing more. The
   run is over when it has said so for every haulier with an agent.

What a good run finds per haulier, such as code-list gaps, time zones and orders out of
scope, is in `backend/scenarios/expected/fpsl/`. Compare at the end, with the export.

## What to watch, in FPSL

- **STH Issues**: the titles above, in that order. A haulier answering another haulier's
  request, or many "I have nothing to add" comments, means its `AGENTS.md` is not followed.
- **STH specifications**: per haulier a message model `<project>-<haulier>-...` and code
  lists; per haulier a mapping from its model to `<project>-universal-order`. A slug without
  the `<project>-` prefix means an agent ignored that rule.
- **Gateway log**: `sth_import_linkml_message_model` and `sth_save_mapping` calls and their
  results; a failing LinkML import means STH's LinkML service is down.
- **Cost**: each new issue and each comment wakes every agent that watches. Six agents and
  twenty issues are over a hundred model turns.

## Pitfalls from earlier runs

- An agent may first try a code or shell automation; it is refused and should fall back to a
  prompt automation. If it gives up instead, tell it to use a prompt automation.
- Agents cannot read large tool results that OpenCode spills to a file outside the folder
  (`read` errors on `~/.local/share/opencode/tool-output/...`). They usually recover with a
  narrower call; if one loops on it, tell it to ask for less.
- The user opening a new session in a folder (a "Greeting" session) gets no automation
  prompts: automations prompt the session in which they were made.
- The planner once overwrote mapping versions the hauliers had reviewed. The template now
  asks for a new version; check that it does.
- `carriers` lacks `lease` and `unknown`, although the universal order's description names
  them. Agents may raise it; that is a real gap, not a fault of the run.
