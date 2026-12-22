"""Turns backend data into LLM-sized output."""

from typing import Any

MAX_TEXT = 300

# The prefixes backend/record.js knows, so keys read the same as in the profiles.
PREFIXES = {
    "dcat": "http://www.w3.org/ns/dcat#",
    "dct": "http://purl.org/dc/terms/",
    "foaf": "http://xmlns.com/foaf/0.1/",
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "mobilitydcatap": "https://w3id.org/mobilitydcat-ap#",
    "adms": "http://www.w3.org/ns/adms#",
    "vcard": "http://www.w3.org/2006/vcard/ns#",
    "locn": "http://www.w3.org/ns/locn#",
    "owl": "http://www.w3.org/2002/07/owl#",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "dcatap": "http://data.europa.eu/r5r/",
    "prov": "http://www.w3.org/ns/prov#",
    "odrl": "http://www.w3.org/ns/odrl/2/",
    "spdx": "http://spdx.org/rdf/terms#",
    "dqv": "http://www.w3.org/ns/dqv#",
    "cnt": "http://www.w3.org/2011/content#",
}

# Shown as their own keys next to the record, or bookkeeping the model has no use for.
SKIPPED = {
    PREFIXES["dct"] + "title",
    PREFIXES["dct"] + "description",
    PREFIXES["dct"] + "identifier",
    PREFIXES["dct"] + "publisher",
    PREFIXES["dct"] + "issued",
    PREFIXES["dct"] + "isPartOf",
    PREFIXES["odrl"] + "policy",
}


def curie(iri: str) -> str:
    for prefix, namespace in PREFIXES.items():
        if iri.startswith(namespace) and len(iri) > len(namespace):
            return f"{prefix}:{iri[len(namespace) :]}"
    return iri


def expand(term: str) -> str:
    """A CURIE with a known prefix as its full IRI; anything else unchanged."""
    prefix, sep, rest = term.partition(":")
    if sep and rest and prefix in PREFIXES:
        return PREFIXES[prefix] + rest
    return term


def text(value: Any, limit: int = MAX_TEXT) -> str:
    value = str(value or "")
    return value if len(value) <= limit else value[: limit - 1] + "…"


def record(rec: dict[str, Any] | None, skip: set[str] = SKIPPED) -> dict[str, Any]:
    """A record with CURIE keys and plain values. IRIs stay whole: a filter matches them exactly."""
    out: dict[str, Any] = {}
    for prop, values in (rec or {}).items():
        if prop in skip or not isinstance(values, list):
            continue
        plain = [_value(v) for v in values]
        plain = [v for v in plain if v not in (None, "", {})]
        if plain:
            out[curie(prop)] = plain[0] if len(plain) == 1 else plain
    return out


def _value(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    if "fields" in value:
        return record(value.get("fields"), skip=set())
    if "iri" in value:
        return value["iri"]
    return text(value.get("value"))


def values_at(rec: dict[str, Any] | None, path: list[str]) -> list[str]:
    """The plain values at a path of property IRIs, through nested nodes."""
    nodes = [rec or {}]
    for i, prop in enumerate(path):
        values = [v for node in nodes for v in node.get(prop, []) if isinstance(v, dict)]
        if i == len(path) - 1:
            return [str(v.get("iri") or v.get("value")) for v in values if "fields" not in v]
        nodes = [v["fields"] for v in values if isinstance(v.get("fields"), dict)]
    return []
