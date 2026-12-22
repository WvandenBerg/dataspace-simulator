"""Browsing the dataspace: who is in it, what they offer, and searching across it.

Each tool returns what the UI shows for the same action, as the agent's participant sees it.
"""

import math
from typing import Any

from . import compact
from .registry import Tool, ToolContext, ToolError

# The frontend's test for a participant that is connected to the dataspace: on the ring.
RING_RADIUS = 610
RING_TOLERANCE = 20

MAX_CATALOG_ENTRIES = 15
MAX_SEARCH_RESULTS = 10
SEARCH_LIMIT = 30
MIN_COVERAGE = 0.5


def _dataspace_of(node: dict[str, Any]) -> str:
    return str((node.get("metadata") or {}).get("dataspaceId") or "demo")


def _on_ring(node: dict[str, Any]) -> bool:
    distance = math.hypot(node.get("x") or 0, node.get("y") or 0)
    return abs(distance - RING_RADIUS) < RING_TOLERANCE


def _is_provider(node: dict[str, Any]) -> bool:
    return bool(((node.get("metadata") or {}).get("roles") or {}).get("provider"))


async def _others(ctx: ToolContext) -> list[dict[str, Any]]:
    """The participants the agent can reach: the rest of its dataspace, on the ring."""
    return [
        node
        for node in await ctx.backend.nodes()
        if _dataspace_of(node) == ctx.dataspace_id
        and node.get("node_id") != ctx.participant_id
        and _on_ring(node)
    ]


def _is(node: dict[str, Any], ref: str) -> bool:
    """Whether `ref` names the node: its id, its id without the dataspace prefix, or its name."""
    wanted = ref.strip().casefold()
    node_id = str(node.get("node_id", ""))
    return wanted in (
        node_id.casefold(),
        node_id.split("::")[-1].casefold(),
        str(node.get("name", "")).casefold(),
    )


async def _self(ctx: ToolContext) -> dict[str, Any]:
    for node in await ctx.backend.nodes():
        if node.get("node_id") == ctx.participant_id:
            return node
    raise ToolError(f"Your participant {ctx.participant_id!r} no longer exists.")


def _resolve(others: list[dict[str, Any]], ref: str) -> dict[str, Any]:
    """A participant by id, by the id without its dataspace prefix, or by name."""
    for node in others:
        if _is(node, ref):
            return node
    known = ", ".join(f"{n['node_id']} ({n.get('name', '')})" for n in others) or "none"
    raise ToolError(f"No reachable participant {ref!r}. Reachable participants: {known}.")


def _string(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ToolError(f"{key!r} must be a string.")
    return value.strip()


def _participant(node: dict[str, Any]) -> dict[str, Any]:
    meta = node.get("metadata") or {}
    roles = meta.get("roles") or {}
    out = {
        "id": node.get("node_id"),
        "name": node.get("name"),
        "did": meta.get("bpn") or None,
        "location": meta.get("location") or None,
        "domain": meta.get("domain") or None,
        "provider": bool(roles.get("provider")),
        "consumer": bool(roles.get("consumer")),
    }
    for key in ("dataCategories", "ontologies", "formats", "tags"):
        if meta.get(key):
            out[key] = meta[key]
    return {k: v for k, v in out.items() if v is not None}


class ListParticipants(Tool):
    name = "list_participants"

    async def definition(self, ctx: ToolContext) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": (
                "List the other participants connected to your dataspace: their id, name, "
                "location, domain, whether they provide or consume data, and what kinds of "
                "data they describe themselves with. Use an id with get_catalog."
            ),
            "parameters": {"type": "object", "properties": {}},
        }

    async def run(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        participants = [_participant(node) for node in await _others(ctx)]
        return {"count": len(participants), "participants": participants}


class GetCatalog(Tool):
    name = "get_catalog"

    async def definition(self, ctx: ToolContext) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": (
                "Get one provider's catalog: the datasets it offers you, each with its access "
                "policy and its metadata record. Keys in the record are CURIEs such as "
                "dcat:theme; values that are IRIs come from code lists. For your own "
                "entries, use get_own_catalog."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "participant_id": {
                        "type": "string",
                        "description": "The provider's id from list_participants.",
                    }
                },
                "required": ["participant_id"],
            },
        }

    async def run(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        ref = _string(args, "participant_id")
        if not ref:
            raise ToolError("Give the 'participant_id' of a provider from list_participants.")
        if _is(await _self(ctx), ref):
            raise ToolError("That is you. Use get_own_catalog for your own entries.")
        provider = _resolve(await _others(ctx), ref)
        if not _is_provider(provider):
            raise ToolError(f"{provider['name']} is not a provider, so it has no catalog.")

        entries = await ctx.backend.catalog(
            ctx.dataspace_id, ctx.participant_id, provider["node_id"]
        )
        out: dict[str, Any] = {
            "provider": {"id": provider["node_id"], "name": provider.get("name")},
            "count": len(entries),
            "entries": [_catalog_entry(e) for e in entries[:MAX_CATALOG_ENTRIES]],
        }
        if len(entries) > MAX_CATALOG_ENTRIES:
            out["note"] = f"Showing the first {MAX_CATALOG_ENTRIES} of {len(entries)} entries."
        return out


class GetOwnCatalog(Tool):
    name = "get_own_catalog"

    async def definition(self, ctx: ToolContext) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": (
                "Get your own catalog: every dataset you have published, whatever its access "
                "policy, each with its id, policy and metadata record as stored. Check it "
                "before publishing, so you do not offer the same dataset twice."
            ),
            "parameters": {"type": "object", "properties": {}},
        }

    async def run(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        me = await _self(ctx)
        # No consumer: the owner sees all its entries, not what its own policies would allow.
        entries = await ctx.backend.catalog(ctx.dataspace_id, None, ctx.participant_id)
        out: dict[str, Any] = {
            "provider": {"id": me["node_id"], "name": me.get("name")},
            "count": len(entries),
            "entries": [_own_entry(e) for e in entries[:MAX_CATALOG_ENTRIES]],
        }
        if len(entries) > MAX_CATALOG_ENTRIES:
            out["note"] = f"Showing the first {MAX_CATALOG_ENTRIES} of {len(entries)} entries."
        elif not entries and not _is_provider(me):
            out["note"] = "You are not a provider, so you have published nothing."
        return out


def _own_entry(entry: dict[str, Any]) -> dict[str, Any]:
    out = _catalog_entry(entry)
    if not out["policy"]:
        # The backend lets every consumer see an entry without a policy.
        out["policy"] = "none: open to every participant"
    return out


def _catalog_entry(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": entry.get("@id"),
        "title": compact.text(entry.get("name")),
        "description": compact.text(entry.get("description")),
        "policy": entry.get("policyName") or entry.get("policyId"),
        "record": compact.record(entry.get("record")),
    }


def _filter_fields(model: dict[str, Any]) -> dict[str, list[str]]:
    """Fields some entry fills, by label, each with its path. As the UI's filter list."""
    fields: dict[str, list[str]] = {}

    def walk(nodes: list[dict[str, Any]], path: list[str], labels: list[str]) -> None:
        for field in nodes:
            here, label = [*path, field["path"]], [*labels, field.get("label") or field["path"]]
            if field.get("kind") != "node" and field.get("filled"):
                name = " > ".join(label)
                if name in fields:
                    name = f"{name} ({' > '.join(compact.curie(p) for p in here)})"
                fields[name] = here
            walk(field.get("fields") or [], here, label)

    walk(model.get("fields") or [], [], [])
    return fields


class SemanticSearch(Tool):
    name = "semantic_search"

    async def _options(
        self, ctx: ToolContext
    ) -> tuple[dict[str, Any], dict[str, list[str]], list[dict[str, Any]] | None]:
        model = await ctx.backend.catalog_model(ctx.dataspace_id)
        profiles = None
        if model.get("dataStandard"):
            profiles = await ctx.backend.hub_profiles(ctx.dataspace_id)
        return model, _filter_fields(model), profiles

    async def definition(self, ctx: ToolContext) -> dict[str, Any]:
        model, fields, profiles = await self._options(ctx)
        properties: dict[str, Any] = {
            "text": {
                "type": "string",
                "description": (
                    "Text to find in the entries' text fields, such as the title. It matches "
                    "as one phrase, ignoring case, so one distinctive word finds the most."
                ),
            }
        }
        if fields:
            properties["filters"] = {
                "type": "array",
                "description": (
                    "Fields that must hold a value. Text matches as a substring; an IRI from "
                    "a code list must match whole."
                ),
                "items": {
                    "type": "object",
                    "properties": {
                        "field": {"type": "string", "enum": list(fields)},
                        "value": {"type": "string"},
                    },
                    "required": ["field", "value"],
                },
            }
        if profiles:
            standard = model["dataStandard"].get("label") or "data standard"
            properties["data_standards"] = {
                "type": "array",
                "description": (
                    f"Only entries whose {standard} is one of these profiles:\n"
                    + "\n".join(f"- {p['id']}: {p.get('title', '')}" for p in profiles)
                ),
                "items": {"type": "string", "enum": [p["id"] for p in profiles]},
            }
            properties["use_alignments"] = {
                "type": "boolean",
                "description": (
                    "Also find entries in other standards that the vocabulary hub aligns "
                    "with the chosen data_standards."
                ),
            }
        return {
            "name": self.name,
            "description": (
                "Search the catalogs of all connected providers at once, by free text, "
                f"field values and data standard, following the {model.get('title') or ''} "
                "catalog profile. Give at least one of text, filters or data_standards."
            ),
            "parameters": {"type": "object", "properties": properties},
        }

    async def run(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        model, fields, profiles = await self._options(ctx)
        text = _string(args, "text")
        filters = self._filters(args.get("filters"), fields)
        standards = self._standards(args.get("data_standards"), profiles)
        use_alignments = args.get("use_alignments") is True
        if use_alignments and not standards:
            raise ToolError("use_alignments needs data_standards to widen from.")
        if not (text or filters or standards):
            raise ToolError("Give at least one of text, filters or data_standards.")

        others = await _others(ctx)
        providers = [node["node_id"] for node in others if _is_provider(node)]
        if not providers:
            return {"count": 0, "results": [], "note": "No provider is connected."}

        found = await ctx.backend.semantic_search(
            {
                "searchText": text,
                "dataspaceId": ctx.dataspace_id,
                "consumerNodeId": ctx.participant_id,
                "providerNodeIds": providers,
                "fieldFilters": filters,
                "schemaProfiles": standards,
                "useAlignments": use_alignments,
                "minCoverage": MIN_COVERAGE,
                "limit": SEARCH_LIMIT,
            }
        )
        own = ctx.participant_id.casefold()
        results = [
            r
            for r in found.get("results") or []
            if str(r.get("publisherNodeId") or "").casefold() != own
        ]
        standard_path = (model.get("dataStandard") or {}).get("path") or []
        out: dict[str, Any] = {
            "count": len(results),
            "results": [_result(r, standard_path) for r in results[:MAX_SEARCH_RESULTS]],
        }
        if len(results) > MAX_SEARCH_RESULTS:
            out["note"] = f"Showing the first {MAX_SEARCH_RESULTS} of {len(results)} results."
        if use_alignments:
            out["alignments_used"] = bool(found.get("alignmentsUsed"))
        if found.get("hubUnavailable"):
            out["hub_unavailable"] = found["hubUnavailable"]
        return out

    @staticmethod
    def _filters(raw: Any, fields: dict[str, list[str]]) -> list[dict[str, Any]]:
        if raw in (None, []):
            return []
        if not isinstance(raw, list):
            raise ToolError("'filters' must be a list of {field, value} objects.")
        by_name = {name.casefold(): path for name, path in fields.items()}
        out = []
        for item in raw:
            field = item.get("field") if isinstance(item, dict) else None
            value = item.get("value") if isinstance(item, dict) else None
            if not isinstance(field, str) or not isinstance(value, str) or not value.strip():
                raise ToolError("Each filter needs a 'field' and a non-empty 'value'.")
            path = by_name.get(field.strip().casefold())
            if path is None:
                known = "; ".join(fields) or "none"
                raise ToolError(f"Unknown field {field!r}. Fields you can filter on: {known}.")
            out.append({"path": path, "value": value.strip()})
        return out

    @staticmethod
    def _standards(raw: Any, profiles: list[dict[str, Any]] | None) -> list[str]:
        if raw in (None, []):
            return []
        if not isinstance(raw, list) or not all(isinstance(s, str) for s in raw):
            raise ToolError("'data_standards' must be a list of profile ids.")
        if not profiles:
            raise ToolError(
                "This dataspace offers no data standards to search by: its vocabulary hub "
                "is off, or its catalog profile names no data-standard field."
            )
        known = {p["id"] for p in profiles}
        unknown = [s for s in raw if s not in known]
        if unknown:
            raise ToolError(f"Unknown data standard(s): {', '.join(unknown)}.")
        return raw


def _result(result: dict[str, Any], standard_path: list[str]) -> dict[str, Any]:
    out = {
        "id": result.get("datasetId"),
        "title": compact.text(result.get("title")),
        "description": compact.text(result.get("description")),
        "provider": {"id": result.get("publisherNodeId"), "name": result.get("publisherName")},
        "policy": result.get("policyName") or None,
    }
    standards = compact.values_at(result.get("record"), standard_path) if standard_path else []
    if standards:
        out["data_standards"] = standards
    via = result.get("reachableVia")
    if via:
        out["reached_via_alignment"] = {
            "alignment": via.get("alignmentTitle") or via.get("alignmentId"),
            "coverage": via.get("coverage"),
        }
    return {k: v for k, v in out.items() if v is not None}
