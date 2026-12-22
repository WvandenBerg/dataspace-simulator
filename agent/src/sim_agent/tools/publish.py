"""Publishing a data product as the agent's own participant.

The metadata follows the dataspace's catalog profile, as the UI's publish form does, and is
checked against it before anything is stored: an entry with violations is refused, and the
findings come back as data for the agent to fix.
"""

import json
import re
from typing import Any

from ..backend import BackendError
from . import compact
from .browse import _dataspace_of, _is_provider, _string
from .registry import Tool, ToolContext, ToolError

MAX_PAYLOAD_BYTES = 32_000
# The form's own place for these; the publisher is always the agent's participant.
BASIC_FIELDS = {
    compact.PREFIXES["dct"] + "title": "Give the title as the 'title' argument.",
    compact.PREFIXES["dct"] + "description": "Give the description as the 'description' argument.",
    compact.PREFIXES["dct"] + "publisher": "The publisher is always your own participant.",
}
LANG_STRING = compact.PREFIXES["rdf"] + "langString"
IRI = re.compile(r"^[a-z][a-z0-9+.-]*:[^\s<>\"{}|\\^`]+$", re.IGNORECASE)
SPELLED_OUT = ("mandatory", "recommended")
POLICY_TYPES = {
    "open": "anyone in the dataspace",
    "did_group": "only consumers with one of these DIDs",
    "industry": "only consumers in one of these industries",
    "role": "only consumers with one of these organisational roles",
}


def _usable(field: dict[str, Any]) -> bool:
    # A profile says a field must not be used by allowing it zero times.
    return field.get("max") != 0


def _many(field: dict[str, Any]) -> bool:
    return field.get("max") != 1


def _about(field: dict[str, Any]) -> str:
    parts = [field.get("label") or field["curie"], field.get("status") or "optional"]
    if field.get("codeList"):
        parts.append(f"an IRI from the code list {field['codeList']}")
    elif field.get("kind") == "iri":
        parts.append(f"an IRI of a {field['class']}" if field.get("class") else "an IRI")
    elif field.get("datatype"):
        parts.append(field["datatype"])
    if field.get("in"):
        parts.append("one of: " + ", ".join(map(str, field["in"])))
    if field.get("kind") == "node":
        parts.append("an object with its own fields, or the IRI of one")
    if _many(field):
        parts.append("one value or a list")
    return "; ".join(parts)


def _schema(field: dict[str, Any]) -> dict[str, Any]:
    if field.get("kind") == "node":
        one: dict[str, Any] = _object_schema(field.get("fields") or [])
    else:
        one = {"type": "string"}
    if _many(field):
        return {"anyOf": [one, {"type": "array", "items": one}], "description": _about(field)}
    return {**one, "description": _about(field)}


def _object_schema(fields: list[dict[str, Any]], skip: set[str] = frozenset()) -> dict[str, Any]:
    """Mandatory and recommended fields in full; optional ones only by name, to stay short."""
    usable = [f for f in fields if _usable(f) and f["path"] not in skip]
    shown = [f for f in usable if f.get("status") in SPELLED_OUT]
    rest = [f for f in usable if f.get("status") not in SPELLED_OUT]
    out: dict[str, Any] = {
        "type": "object",
        "properties": {f["curie"]: _schema(f) for f in shown},
        "additionalProperties": True,
    }
    required = [f["curie"] for f in shown if f.get("status") == "mandatory"]
    if required:
        out["required"] = required
    if rest:
        out["description"] = "Optional fields: " + ", ".join(
            f"{f['curie']} ({f.get('label') or f['curie']})" for f in rest
        )
    return out


class PublishAsset(Tool):
    name = "publish_asset"

    async def _profile(
        self, ctx: ToolContext
    ) -> tuple[dict[str, Any], list[dict[str, Any]] | None]:
        model = await ctx.backend.catalog_model(ctx.dataspace_id)
        profiles = None
        if model.get("dataStandard"):
            profiles = await ctx.backend.hub_profiles(ctx.dataspace_id)
        return model, profiles

    async def definition(self, ctx: ToolContext) -> dict[str, Any]:
        model, profiles = await self._profile(ctx)
        metadata = _object_schema(model.get("fields") or [], skip=set(BASIC_FIELDS))
        guide = [
            f"The entry's metadata, following the {model.get('title') or ''} catalog profile. "
            "Keys are CURIEs as in get_catalog; nested fields go in an object under their "
            "parent, such as one object per dcat:distribution. A value that is an IRI is "
            "written whole, or as a CURIE.",
        ]
        standard = model.get("dataStandard")
        if standard:
            where = " > ".join(compact.curie(p) for p in standard["path"])
            line = f"Name the data standard your data follows at {where} ({standard['label']})"
            if profiles:
                line += ", as one of these profile IRIs:\n" + "\n".join(
                    f"- {p['id']}: {p.get('title', '')}" for p in profiles
                )
            guide.append(line + ".")
        if metadata.get("description"):
            guide.append(metadata["description"])
        metadata["description"] = "\n".join(guide)
        return {
            "name": self.name,
            "description": (
                "Publish a data product as your own participant: its metadata goes into your "
                "catalog, with an access policy, and the payload is the data a consumer "
                "receives. The entry is checked against the catalog profile first; with "
                "violations nothing is published, and you get the findings back to fix and "
                "call this again with the whole entry."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "The data product's title."},
                    "description": {
                        "type": "string",
                        "description": "What the data is, as a consumer should read it.",
                    },
                    "metadata": metadata,
                    "policy": {
                        "type": "object",
                        "description": "Who may get the data.",
                        "properties": {
                            "type": {
                                "type": "string",
                                "enum": list(POLICY_TYPES),
                                "description": "; ".join(
                                    f"{k}: {v}" for k, v in POLICY_TYPES.items()
                                ),
                            },
                            "values": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "The DIDs, industries or roles; not for open.",
                            },
                        },
                        "required": ["type"],
                    },
                    "payload": {
                        "type": "string",
                        "description": (
                            "The data itself as text, such as JSON or CSV, at most "
                            f"{MAX_PAYLOAD_BYTES // 1000} kB."
                        ),
                    },
                    "file_name": {
                        "type": "string",
                        "description": "The payload's file name, such as counts.csv.",
                    },
                },
                "required": ["title", "description", "metadata", "policy", "payload"],
            },
        }

    async def run(self, ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        title, description = _string(args, "title"), _string(args, "description")
        if not title or not description:
            raise ToolError("Give both a 'title' and a 'description'.")
        payload = args.get("payload")
        if not isinstance(payload, str) or not payload.strip():
            raise ToolError("Give the data itself as the 'payload' string.")
        if len(payload.encode()) > MAX_PAYLOAD_BYTES:
            raise ToolError(f"The payload is over {MAX_PAYLOAD_BYTES // 1000} kB; send less.")
        policy = _policy(args.get("policy"))
        raw = args.get("metadata")
        if raw is None:
            raw = {}
        if not isinstance(raw, dict):
            raise ToolError("'metadata' must be an object keyed by CURIEs.")

        await self._check_provider(ctx)
        model, _ = await self._profile(ctx)
        record, outside = Records(model).build(raw)

        body = {
            "nodeId": ctx.participant_id,
            "dataspaceId": ctx.dataspace_id,
            "requireValid": True,
            "asset": {
                "name": title,
                "description": description,
                "content": payload,
                "fileName": _string(args, "file_name") or _file_name(title, payload),
                "policy": policy,
                "dcatFields": {"record": record},
            },
        }
        labels = _labels(model.get("fields") or [])
        try:
            published = await ctx.backend.publish_asset(body)
        except BackendError as err:
            body_ = err.body if isinstance(err.body, dict) else {}
            if err.status == 422 and isinstance(body_.get("validation"), dict):
                return {
                    "published": False,
                    "status": "violations",
                    "findings": _findings(body_["validation"], labels),
                    **({"outside_profile": outside} if outside else {}),
                    "hint": (
                        "Nothing was published. Fix the violations and call publish_asset "
                        "again with the whole entry."
                    ),
                }
            if err.status == 400:
                raise ToolError(str(body_.get("error") or err)) from err
            raise

        validation = published.get("validation")
        out: dict[str, Any] = {"published": True, "id": published.get("assetId")}
        if validation:
            out["validated"] = True
            out["status"] = validation.get("status")
            findings = _findings(validation, labels)
            if findings:
                out["findings"] = findings
        else:
            out["validated"] = False
            out["note"] = "This dataspace runs no metadata validator, so the entry was not checked."
        if outside:
            out["outside_profile"] = outside
        return out

    @staticmethod
    async def _check_provider(ctx: ToolContext) -> None:
        own = next(
            (n for n in await ctx.backend.nodes() if n.get("node_id") == ctx.participant_id),
            None,
        )
        if own is None or _dataspace_of(own) != ctx.dataspace_id:
            raise ToolError("Your participant is not in its dataspace any more.")
        if not _is_provider(own):
            raise ToolError("Your participant is not a provider, so it cannot publish data.")


def _policy(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or raw.get("type") not in POLICY_TYPES:
        raise ToolError(f"'policy' needs a 'type': one of {', '.join(POLICY_TYPES)}.")
    if raw["type"] == "open":
        return {"type": "open"}
    values = raw.get("values")
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise ToolError("'policy.values' must be a list of strings.")
    values = [v.strip() for v in values if v.strip()]
    if not values:
        raise ToolError(f"The {raw['type']} policy needs at least one value in 'policy.values'.")
    if any("," in v for v in values):
        raise ToolError("A policy value cannot contain a comma; give each as its own item.")
    return {"type": raw["type"], "values": values}


def _file_name(title: str, payload: str) -> str:
    stem = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:60] or "data"
    try:
        json.loads(payload)
    except ValueError:
        return f"{stem}.txt"
    return f"{stem}.json"


class Records:
    """Turns the agent's metadata into a record, as the publish form builds one."""

    def __init__(self, model: dict[str, Any]) -> None:
        self.language = model.get("language")
        self.fields = model.get("fields") or []

    def build(self, raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        self.outside: list[str] = []
        return self._record(raw, self.fields, [], top=True), self.outside

    def _record(
        self, raw: dict[str, Any], fields: list[dict[str, Any]] | None, at: list[str], top=False
    ) -> dict[str, Any]:
        by_path = {f["path"]: f for f in fields or []}
        record: dict[str, Any] = {}
        for key, value in raw.items():
            path = compact.expand(str(key).strip())
            where = " > ".join([*at, compact.curie(path)])
            if not _looks_like_iri(path):
                raise ToolError(f"{key!r} is not a CURIE with a known prefix nor a full IRI.")
            if top and path in BASIC_FIELDS:
                raise ToolError(f"Leave {key} out of 'metadata'. {BASIC_FIELDS[path]}")
            field = by_path.get(path)
            if field is None:
                self.outside.append(where)
            elif not _usable(field):
                raise ToolError(f"The catalog profile does not allow {where}.")
            values = value if isinstance(value, list) else [value]
            converted = [v for v in (self._value(v, field, where) for v in values) if v]
            if converted:
                record[path] = [*record.get(path, []), *converted]
        return record

    def _value(self, value: Any, field: dict[str, Any] | None, where: str) -> dict | None:
        kind = field.get("kind") if field else None
        if isinstance(value, dict):
            if kind in ("iri", "literal"):
                raise ToolError(f"{where} takes a single value, not an object.")
            fields = self._record(value, field.get("fields") if field else None, [where])
            if not fields:
                return None
            node_type = field.get("classIri") if field else None
            return {**({"type": node_type} if node_type else {}), "fields": fields}
        if isinstance(value, bool) or not isinstance(value, str | int | float):
            raise ToolError(f"{where} takes text or an IRI, not {json.dumps(value)[:60]}.")
        text = str(value).strip()
        if not text:
            return None
        as_iri = compact.expand(text)
        if kind in ("iri", "node") or (
            (kind is None or (field and field.get("in"))) and _looks_like_iri(as_iri)
        ):
            if not IRI.match(as_iri):
                what = "an IRI or an object with its fields" if kind == "node" else "an IRI"
                raise ToolError(f"{where} needs {what}, not {text!r}.")
            return {"iri": as_iri}
        datatype = field.get("datatypeIri") if field else None
        if datatype and datatype != LANG_STRING:
            return {"value": text, "datatype": datatype}
        return {"value": text, **({"lang": self.language} if self.language else {})}


def _looks_like_iri(text: str) -> bool:
    return bool(IRI.match(text)) and text.split(":", 1)[0].casefold() in ("http", "https", "urn")


def _labels(fields: list[dict[str, Any]], at: tuple[str, ...] = (), names=()) -> dict:
    out: dict[tuple[str, ...], str] = {}
    for f in fields:
        path, label = (*at, f["path"]), (*names, f.get("label") or f["curie"])
        out[path] = " > ".join(label)
        out.update(_labels(f.get("fields") or [], path, label))
    return out


def _findings(validation: dict[str, Any], labels: dict) -> list[dict[str, Any]]:
    out = []
    for f in validation.get("findings") or []:
        path = tuple(f.get("path") or [])
        finding = {
            "field": " > ".join(compact.curie(p) for p in path) or "(the entry as a whole)",
            "label": labels.get(path),
            "severity": f.get("severity"),
            "message": compact.text(f.get("message")),
            "value": f.get("value"),
        }
        out.append({k: v for k, v in finding.items() if v not in (None, "")})
    return out
