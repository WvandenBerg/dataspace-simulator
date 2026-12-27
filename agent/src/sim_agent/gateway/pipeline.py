"""The planner's pipeline: translate a haulier's orders and match them, by reference.

The planner never reads a haulier's orders. Its tools take ids (an asset, a run); the gateway
fetches the orders from sim-backend itself, runs them through message-translator and
matching-service, and returns counts, failures grouped by kind, and short excerpts: an
error's code, field and message, and the order's position in the data product. Never a raw
order.

A haulier decides when its orders may enter the pipeline (`release_orders_to_pipeline`), and
can withdraw them. Every change to an asset's translation mapping refers to an STH issue, so
the executable mapping does not drift away from what was agreed in the hub.

Releases, mapping versions and runs are kept per dataspace in `GATEWAY_PIPELINE_DIR`.
"""

import asyncio
import contextlib
import json
import os
import re
from collections import defaultdict, deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
import mcp_types as mt
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import AuthContext
from fastmcp.tools import FunctionTool, Tool, ToolResult
from pydantic import Field

from ..backend import BackendClient, BackendError
from .participants import Participant, current_participant
from .sth import sth_call, sth_session, sth_text

# Per group of failures or filters in a summary; get_translation_run gives more.
EXAMPLES = 3
MAX_PAGE = 20
MAX_MESSAGE = 200
MAX_MATCHES = 20
TRANSLATE_TIMEOUT_S = 120.0
MATCHING_TIMEOUT_S = 300.0
SSSOM_TIMEOUT_S = 60.0
# Orders of a released asset that sssom-to-jsonata gets as examples to test its candidates on.
REFERENCE_ORDERS = 5
# Lets message-translator parse a document that is not JSON (XML) as it would itself.
_IDENTITY = {"fields": [{"target": "doc", "expression": "$"}]}

IssueCheck = Callable[[Participant, int], Awaitable[bool]]
# The SSSOM of mapping versions, and the JSON schemas of the message models they map between.
SthInput = tuple[str, str | None, str | None]
SthReader = Callable[[Participant, list[str]], Awaitable[SthInput]]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class PipelineState:
    """Releases, translation mappings and runs, one JSON file per dataspace."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._lock = asyncio.Lock()

    def _path(self, dataspace_id: str) -> Path:
        return self.directory / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', dataspace_id)}.json"

    def load(self, dataspace_id: str) -> dict[str, Any]:
        path = self._path(dataspace_id)
        data = json.loads(path.read_text()) if path.exists() else {}
        for key in ("releases", "mappings", "runs", "matchings", "sessions"):
            data.setdefault(key, {})
        return data

    @asynccontextmanager
    async def edit(self, dataspace_id: str) -> AsyncIterator[dict[str, Any]]:
        async with self._lock:
            data = self.load(dataspace_id)
            yield data
            self.directory.mkdir(parents=True, exist_ok=True)
            path = self._path(dataspace_id)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False))
            os.replace(tmp, path)


class Pipeline:
    def __init__(
        self,
        backend: BackendClient,
        state: PipelineState,
        http: httpx.AsyncClient,
        translator_url: str,
        translator_api_key: str,
        matching_url: str,
        issue_exists: IssueCheck,
    ) -> None:
        self.backend = backend
        self.state = state
        self.http = http
        self.translator_url = translator_url
        self.translator_headers = (
            {"Authorization": f"Bearer {translator_api_key}"} if translator_api_key else {}
        )
        self.matching_url = matching_url
        self.issue_exists = issue_exists

    # -- Haulier ---------------------------------------------------------------------------

    async def release(
        self, p: Participant, asset_id: str, released: bool, note: str
    ) -> dict[str, Any]:
        asset = await self._asset(p, asset_id)
        if asset.get("ownerNodeId") != p.participant_id:
            raise ToolError("You can only release or withdraw your own data products.")
        async with self.state.edit(p.dataspace_id) as data:
            data["releases"][asset_id] = {
                "released": released,
                "note": note,
                "by": p.participant_id,
                "at": _now(),
            }
        verb = "may now" if released else "may no longer"
        return {
            "asset_id": asset_id,
            "released": released,
            "note": note,
            "effect": f"The planner's pipeline {verb} translate and match these orders.",
        }

    # -- Planner ---------------------------------------------------------------------------

    def status(self, p: Participant) -> dict[str, Any]:
        data = self.state.load(p.dataspace_id)
        assets = sorted(set(data["releases"]) | set(data["mappings"]))
        out = []
        for asset_id in assets:
            release = data["releases"].get(asset_id) or {}
            versions = data["mappings"].get(asset_id) or []
            runs = [r for r in data["runs"].values() if r["asset_id"] == asset_id]
            out.append(
                {
                    "asset_id": asset_id,
                    "released": bool(release.get("released")),
                    "release_note": release.get("note"),
                    "mapping_version": versions[-1]["version"] if versions else None,
                    "last_run": _counts(runs[-1]) if runs else None,
                }
            )
        return {
            "assets": out,
            "note": "An asset appears once its owner released or withdrew it, or once it has a "
            "translation mapping.",
        }

    def get_mapping(self, p: Participant, asset_id: str) -> dict[str, Any]:
        versions = self.state.load(p.dataspace_id)["mappings"].get(asset_id) or []
        if not versions:
            raise ToolError(
                f"No translation mapping for {asset_id} yet; set one with "
                "update_translation_mapping."
            )
        latest = versions[-1]
        return {
            "asset_id": asset_id,
            "version": latest["version"],
            "mapping": latest["mapping"],
            "history": [{k: v for k, v in m.items() if k != "mapping"} for m in versions],
        }

    async def update_mapping(
        self,
        p: Participant,
        asset_id: str,
        mapping: dict[str, Any],
        sth_issue_number: int,
        reason: str,
    ) -> dict[str, Any]:
        await self._asset(p, asset_id)
        if not isinstance(mapping, dict) or not mapping.get("fields"):
            raise ToolError("The mapping must be a message-translator mapping with 'fields'.")
        if not await self.issue_exists(p, sth_issue_number):
            raise ToolError(
                f"Semantic Treehouse has no issue #{sth_issue_number} that you can see. Every "
                "change to a translation mapping refers to an STH issue that explains it: open "
                "or find that issue first."
            )
        version = await self.add_mapping(
            p,
            asset_id,
            mapping,
            {"source": "manual", "sth_issue": sth_issue_number, "reason": reason},
        )
        return {"asset_id": asset_id, "version": version}

    async def add_mapping(
        self, p: Participant, asset_id: str, mapping: dict[str, Any], provenance: dict[str, Any]
    ) -> int:
        async with self.state.edit(p.dataspace_id) as data:
            versions = data["mappings"].setdefault(asset_id, [])
            version = len(versions) + 1
            versions.append(
                {"version": version, "mapping": mapping, "by": p.participant_id, "at": _now()}
                | provenance
            )
        return version

    async def translate(self, p: Participant, asset_id: str) -> dict[str, Any]:
        asset = await self._asset(p, asset_id)
        data = self.state.load(p.dataspace_id)
        self._require_release(data, asset)
        versions = data["mappings"].get(asset_id) or []
        if not versions:
            raise ToolError(
                f"No translation mapping for {asset_id} yet; set one with "
                "update_translation_mapping."
            )
        mapping = versions[-1]["mapping"]
        messages = await self._messages(str(asset.get("content") or ""))
        result = await self._translate(messages, _per_order_errors(mapping))
        run = _run(asset_id, versions[-1]["version"], messages, result)
        async with self.state.edit(p.dataspace_id) as data:
            run["id"] = f"run-{len(data['runs']) + 1}"
            data["runs"][run["id"]] = run
        return _summary(run)

    def run_details(
        self,
        p: Participant,
        run_id: str,
        outcome: str,
        code: str,
        field: str,
        reason: str,
        offset: int,
        limit: int,
    ) -> dict[str, Any]:
        run = self.state.load(p.dataspace_id)["runs"].get(run_id)
        if run is None:
            raise ToolError(f"There is no run {run_id!r} in your dataspace.")
        items = run[outcome]
        if outcome == "failed":
            items = [
                {
                    "order": m["order"],
                    "errors": [
                        e
                        for e in m["errors"]
                        if (not code or e["code"] == code) and (not field or e["field"] == field)
                    ],
                }
                for m in items
            ]
            items = [m for m in items if m["errors"]]
        elif outcome == "filtered" and reason:
            items = [m for m in items if reason in m["reasons"]]
        limit = max(1, min(limit, MAX_PAGE))
        return {
            "run_id": run_id,
            "outcome": outcome,
            "total": len(items),
            "offset": offset,
            "items": items[offset : offset + limit],
        }

    async def match(self, p: Participant, run_ids: list[str]) -> dict[str, Any]:
        data = self.state.load(p.dataspace_id)
        runs = data["runs"]
        if run_ids:
            unknown = [r for r in run_ids if r not in runs]
            if unknown:
                raise ToolError(f"Unknown run(s): {', '.join(unknown)}.")
            chosen = [runs[r] for r in run_ids]
        else:
            latest: dict[str, dict[str, Any]] = {}
            for run in runs.values():
                latest[run["asset_id"]] = run
            chosen = list(latest.values())
        withdrawn = [
            r["asset_id"]
            for r in chosen
            if not (data["releases"].get(r["asset_id"]) or {}).get("released")
        ]
        chosen = [r for r in chosen if r["asset_id"] not in withdrawn]
        if not chosen:
            raise ToolError("No translation runs of released orders to match yet.")

        orders, origin = [], {}
        for run in chosen:
            for t in run["translated"]:
                order = dict(t["universal_order"])
                order.setdefault("id", f"{run['id']}-{t['order']}")
                origin[str(order["id"])] = {"asset_id": run["asset_id"], "order": t["order"]}
                orders.append(order)
        result = await self._call(
            "matching",
            "POST",
            f"{self.matching_url}/matching",
            {},
            MATCHING_TIMEOUT_S,
            {"orders": orders},
        )
        summary = _matching_summary(result, origin)
        async with self.state.edit(p.dataspace_id) as data:
            matching_id = f"match-{len(data['matchings']) + 1}"
            data["matchings"][matching_id] = {
                "runs": [r["id"] for r in chosen],
                "at": _now(),
                "result": result,
            }
        out = {"matching_id": matching_id, "runs": [r["id"] for r in chosen]}
        if withdrawn:
            out["left_out"] = f"Withdrawn by their owner: {', '.join(sorted(set(withdrawn)))}."
        return out | summary

    # -- Helpers ---------------------------------------------------------------------------

    async def _asset(self, p: Participant, asset_id: str) -> dict[str, Any]:
        try:
            asset = await self.backend.asset(asset_id)
        except BackendError as err:
            if err.status == 404:
                raise ToolError(f"There is no data product {asset_id!r}.") from err
            raise ToolError(str(err)) from err
        if asset.get("dataspaceId") != p.dataspace_id:
            raise ToolError(f"There is no data product {asset_id!r} in your dataspace.")
        return asset

    @staticmethod
    def _require_release(data: dict[str, Any], asset: dict[str, Any]) -> None:
        if not (data["releases"].get(asset["id"]) or {}).get("released"):
            owner = asset.get("ownerName") or asset.get("ownerNodeId")
            raise ToolError(
                f"{owner} has not released {asset['id']} to the pipeline. Ask it in Semantic "
                "Treehouse to release its orders once it agrees with the mapping."
            )

    async def _messages(self, content: str) -> list[dict[str, Any]]:
        try:
            parsed: Any = json.loads(content)
        except ValueError:
            result = await self._translate(content, _IDENTITY, single=True)
            docs = result.get("translatedMessages") or []
            if not docs:
                raise ToolError("message-translator could not read this data product.") from None
            parsed = docs[0]["translatedMessage"]["doc"]
        return _orders(parsed)

    async def _translate(
        self, messages: Any, mapping: dict[str, Any], single: bool = False
    ) -> dict[str, Any]:
        body = {
            "message" if single else "messages": messages,
            "mapping": mapping,
            "options": {"outputFormat": "json"},
        }
        return await self._call(
            "message-translator",
            "POST",
            f"{self.translator_url}/translate",
            self.translator_headers,
            TRANSLATE_TIMEOUT_S,
            body,
        )

    async def _call(
        self,
        service: str,
        method: str,
        url: str,
        headers: dict[str, str],
        timeout: float,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            response = await self.http.request(
                method, url, json=body, headers=headers, timeout=timeout
            )
        except httpx.HTTPError as err:
            raise ToolError(f"The {service} service is unreachable: {err!r}") from err
        if response.status_code >= 500:
            raise ToolError(f"The {service} service failed ({response.status_code}).")
        if response.is_error:
            raise ToolError(
                f"The {service} service refused the request ({response.status_code}): "
                f"{_error_text(response)}"
            )
        return response.json()


class MappingGenerator:
    """Turns the planner's mappings in STH into a translation mapping, with sssom-to-jsonata.

    The gateway reads the mapping versions' SSSOM and the message models' JSON schemas from STH
    as the planner. If the haulier released its orders, a few go along as examples, to
    sssom-to-jsonata only. The service may ask questions first; the planner answers them, then
    selects a candidate, which becomes the asset's next translation mapping version.
    """

    def __init__(self, pipeline: Pipeline, url: str, read_sth: SthReader) -> None:
        self.pipeline = pipeline
        self.url = url
        self.read_sth = read_sth

    async def generate(
        self, p: Participant, asset_id: str, mapping_version_ids: list[str]
    ) -> dict[str, Any]:
        asset = await self.pipeline._asset(p, asset_id)
        if not mapping_version_ids:
            raise ToolError(
                "Name the STH mapping versions to generate from: the message model "
                "mapping and the code list mappings."
            )
        sssom, input_schema, output_schema = await self.read_sth(p, mapping_version_ids)
        data = self.pipeline.state.load(p.dataspace_id)
        references = []
        if (data["releases"].get(asset_id) or {}).get("released"):
            orders = await self.pipeline._messages(str(asset.get("content") or ""))
            references = [
                {"inputDocument": json.dumps(o, ensure_ascii=False)}
                for o in orders[:REFERENCE_ORDERS]
            ]
        body: dict[str, Any] = {"sssom": sssom, "referenceDocuments": references}
        if input_schema:
            body["inputSchema"] = input_schema
        if output_schema:
            body["outputSchema"] = output_schema
        created = await self._call("POST", "/translate-configuration-request", body)
        session_id = str(created["sessionID"])
        async with self.pipeline.state.edit(p.dataspace_id) as data:
            data["sessions"][session_id] = {
                "asset_id": asset_id,
                "mapping_versions": mapping_version_ids,
                "reference_orders": len(references),
                "by": p.participant_id,
                "at": _now(),
            }
        return {
            "session_id": session_id,
            "reference_orders": len(references),
            "note": "Generating takes minutes. Check it with get_translation_mapping_session; it "
            "may ask questions first."
            + ("" if references else " Without released orders it has no examples to test on."),
        }

    async def session(self, p: Participant, session_id: str) -> dict[str, Any]:
        self._own_session(p, session_id)
        status = await self._call("GET", f"/translate-configuration-request/{session_id}/status")
        trace = await self._call("GET", f"/translate-configuration-request/{session_id}/trace")
        results = await self._call("GET", f"/translate-configuration/{session_id}/results")
        events = trace.get("events") or []
        assessments = [e for e in events if e.get("recommendation")]
        return {
            "session_id": session_id,
            "branches": [
                {k: b[k] for k in ("branchID", "status", "error") if k in b}
                for b in status.get("branches") or []
            ],
            "open_questions": [
                {
                    "event_id": e["eventID"],
                    "round": e.get("roundNumber"),
                    "questions": [
                        {k: q[k] for k in ("questionID", "question", "options") if k in q}
                        for q in e["questions"]
                    ],
                }
                for e in events
                if e.get("questions") and e.get("status") == "unanswered"
            ],
            "last_assessment": (
                {
                    "recommendation": assessments[-1].get("recommendation"),
                    "remarks": str(assessments[-1].get("qualityRemarks") or "")[: MAX_MESSAGE * 3],
                }
                if assessments
                else None
            ),
            "candidates": [
                {
                    "result_id": r["resultID"],
                    "created_at": r.get("createdAt"),
                    "experiments": {
                        x["experimentName"]: {"value": x.get("value"), "passed": x.get("passed")}
                        for x in r.get("experimentResults") or []
                    },
                }
                for r in results.get("mappingResults") or []
            ],
        }

    async def answer(
        self,
        p: Participant,
        session_id: str,
        event_id: str,
        answers: list[dict[str, str]],
        remark: str,
    ) -> dict[str, Any]:
        self._own_session(p, session_id)
        body: dict[str, Any] = {
            "answers": [{"questionID": a["question_id"], "answer": a["answer"]} for a in answers]
        }
        if remark:
            body["generalRemark"] = remark
        reply = await self._call(
            "POST", f"/translate-configuration-request/{session_id}/trace/{event_id}", body
        )
        return {"session_id": session_id, "branch_id": reply.get("branchID")}

    async def select(self, p: Participant, session_id: str, result_id: str) -> dict[str, Any]:
        session = self._own_session(p, session_id)
        detail = await self._call("GET", f"/translate-configuration/{session_id}/{result_id}")
        result = detail.get("mappingResult") or {}
        try:
            mapping = json.loads(result.get("result") or "")
        except ValueError as err:
            raise ToolError("sssom-to-jsonata returned a candidate that is not JSON.") from err
        # Only the service's own bookkeeping: the candidate is used either way.
        with contextlib.suppress(ToolError):
            await self._call(
                "POST",
                f"/translate-configuration-request/{session_id}/select-mapping",
                {"resultID": result_id},
            )
        notes = [str(n)[:MAX_MESSAGE] for n in result.get("mappingNotes") or []]
        version = await self.pipeline.add_mapping(
            p,
            session["asset_id"],
            mapping,
            {
                "source": "sssom-to-jsonata",
                "session": session_id,
                "result": result_id,
                "mapping_versions": session["mapping_versions"],
                "notes": notes,
            },
        )
        return {"asset_id": session["asset_id"], "version": version, "mapping_notes": notes}

    def _own_session(self, p: Participant, session_id: str) -> dict[str, Any]:
        session = self.pipeline.state.load(p.dataspace_id)["sessions"].get(session_id)
        if session is None:
            raise ToolError(f"There is no mapping session {session_id!r} in your dataspace.")
        return session

    async def _call(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return await self.pipeline._call(
            "sssom-to-jsonata", method, f"{self.url}{path}", {}, SSSOM_TIMEOUT_S, body
        )


def _orders(parsed: Any) -> list[dict[str, Any]]:
    """The orders in a data product: a JSON array, or a document whose root holds them, such
    as `{"orders": [...]}` or `<Orders><Order/>...</Orders>`."""
    node, unwrapped = parsed, False
    for _ in range(3):
        if not isinstance(node, dict):
            break
        keys = [k for k in node if not k.startswith("?")]
        if len(keys) != 1:
            break
        node, unwrapped = node[keys[0]], True
    if isinstance(node, dict) and unwrapped:
        node = [node]
    if not isinstance(node, list) or not all(isinstance(m, dict) for m in node):
        raise ToolError(
            "The data product is not a list of orders: expected a JSON array, or a document "
            "whose root element holds one element per order."
        )
    return node


def _per_order_errors(mapping: dict[str, Any]) -> dict[str, Any]:
    """By default a failing field aborts the whole batch. FPSL sent one order per call, so a
    failure stayed with its order; `skip` gives the same per-order outcome in one batch."""
    on_error = dict(mapping.get("onError") or {})
    if on_error.get("action", "abort") == "abort":
        on_error["action"] = "skip"
    return mapping | {"onError": on_error}


def _key(message: Any) -> str:
    return json.dumps(_canonical(message), sort_keys=True, ensure_ascii=False)


def _canonical(value: Any) -> Any:
    """As JavaScript, which has one number type, gives it back: `0.0` returns as `0`."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {k: _canonical(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_canonical(v) for v in value]
    return value


def _run(
    asset_id: str, version: int, messages: list[dict[str, Any]], result: dict[str, Any]
) -> dict[str, Any]:
    """A run as stored: each order by its 1-based position in the data product, never the
    order itself. Translated orders are kept: they are the planner's own universal orders."""
    positions: dict[str, deque[int]] = defaultdict(deque)
    for i, message in enumerate(messages, 1):
        positions[_key(message)].append(i)

    def position(item: dict[str, Any]) -> int | None:
        queue = positions.get(_key(item.get("rawMessage")))
        return queue.popleft() if queue else None

    return {
        "asset_id": asset_id,
        "mapping_version": version,
        "at": _now(),
        "orders": len(messages),
        "translated": [
            {"order": position(m), "universal_order": m.get("translatedMessage")}
            for m in result.get("translatedMessages") or []
        ],
        "failed": [
            {
                "order": position(m),
                "errors": [
                    {
                        "code": e.get("code"),
                        "field": e.get("field"),
                        "message": str(e.get("message") or "")[:MAX_MESSAGE],
                    }
                    for e in m.get("errors") or []
                ],
            }
            for m in result.get("failedMessages") or []
        ],
        "filtered": [
            {
                "order": position(m),
                "reasons": [str(r.get("reason") or "") for r in m.get("reasons") or []],
            }
            for m in result.get("filteredMessages") or []
        ],
    }


def _counts(run: dict[str, Any]) -> dict[str, Any]:
    return {
        "run_id": run.get("id"),
        "mapping_version": run["mapping_version"],
        "orders": run["orders"],
        "translated": len(run["translated"]),
        "failed": len(run["failed"]),
        "filtered": len(run["filtered"]),
    }


def _summary(run: dict[str, Any]) -> dict[str, Any]:
    failures: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for m in run["failed"]:
        seen = set()
        for e in m["errors"]:
            key = (e["code"], e["field"])
            if key not in seen:
                seen.add(key)
                failures[key].append({"order": m["order"], "message": e["message"]})
    filters: dict[str, list[int | None]] = defaultdict(list)
    for m in run["filtered"]:
        for reason in m["reasons"]:
            filters[reason].append(m["order"])
    return _counts(run) | {
        "asset_id": run["asset_id"],
        "failures": [
            {"code": code, "field": field, "count": len(items), "examples": items[:EXAMPLES]}
            for (code, field), items in sorted(failures.items(), key=lambda kv: -len(kv[1]))
        ],
        "filters": [
            {"reason": reason, "count": len(orders), "orders": orders[:EXAMPLES]}
            for reason, orders in sorted(filters.items(), key=lambda kv: -len(kv[1]))
        ],
        "note": "Orders are numbered by their position in the data product, from 1. "
        "get_translation_run gives more examples, or the translated universal orders.",
    }


def _matching_summary(result: dict[str, Any], origin: dict[str, dict[str, Any]]) -> dict[str, Any]:
    s = result.get("summary") or {}
    matches = result.get("matches") or []
    corrupted: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in s.get("corrupted_orders") or []:
        corrupted[str(c.get("reason"))].append(origin.get(str(c.get("id"))) or {"id": c.get("id")})
    categories = {
        name: {
            "orders": len(cat.get("orders") or []),
            "matchable": sum(1 for o in cat.get("orders") or [] if o.get("is_matchable")),
        }
        for name, cat in (s.get("categories") or {}).items()
    }
    before = sum(float(m.get("empty_km_before") or 0) for m in matches)
    after = sum(float(m.get("empty_km_match") or 0) for m in matches)
    return {
        "orders": s.get("nr_orders"),
        "imports": s.get("nr_imports"),
        "exports": s.get("nr_exports"),
        "corrupted": s.get("nr_corrupted"),
        "unmatchable": s.get("nr_unmatchable"),
        "matches": s.get("nr_matches", len(matches)),
        "empty_km_of_matched_pairs": {
            "before": round(before, 1),
            "after": round(after, 1),
            "saved": round(before - after, 1),
        },
        "corrupted_by_reason": [
            {"reason": reason, "count": len(items), "examples": items[:EXAMPLES]}
            for reason, items in sorted(corrupted.items(), key=lambda kv: -len(kv[1]))
        ],
        "categories": categories,
        "match_list": [
            {
                "date": m.get("match_date"),
                "import": f"{m.get('import_company')} {m.get('import_reference')}",
                "export": f"{m.get('export_company')} {m.get('export_reference')}",
                "empty_km_before": round(float(m.get("empty_km_before") or 0), 1),
                "empty_km_after": round(float(m.get("empty_km_match") or 0), 1),
            }
            for m in matches[:MAX_MATCHES]
        ],
    }


def _error_text(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:MAX_MESSAGE]
    errors = body.get("errors") if isinstance(body, dict) else None
    if errors:
        return "; ".join(
            f"{e.get('code')}: {str(e.get('message'))[:MAX_MESSAGE]}" for e in errors[:5]
        )
    return json.dumps(body, ensure_ascii=False)[:MAX_MESSAGE]


# -- MCP tools -------------------------------------------------------------------------------


def _planner_only(ctx: AuthContext) -> bool:
    participant = ctx.token.claims.get("participant") if ctx.token else None
    return isinstance(participant, Participant) and participant.pipeline


def _sth_issue_check(sth_mcp_url: str) -> IssueCheck:
    async def exists(participant: Participant, number: int) -> bool:
        if not sth_mcp_url or not participant.has_sth:
            raise ToolError("Your participant has no Semantic Treehouse account to check it in.")
        async with sth_session(sth_mcp_url, participant) as sth:
            page = await sth_call(sth, "list_issues", {"query": f"#{number}", "filter": "all"})
        return any(issue.get("humanId") == number for issue in page.get("data") or [])

    return exists


def _sth_reader(sth_mcp_url: str) -> SthReader:
    async def read(participant: Participant, version_ids: list[str]) -> SthInput:
        if not participant.has_sth:
            raise ToolError("Your participant has no Semantic Treehouse account to read it with.")
        parts: list[str] = []
        schemas: tuple[str, str] | None = None
        try:
            async with sth_session(sth_mcp_url, participant) as sth:
                for version_id in version_ids:
                    parts.append(
                        await sth_text(sth, "get_mapping_version_sssom", {"versionId": version_id})
                    )
                    if schemas is not None:
                        continue
                    version = (await sth_call(sth, "get_mapping_version", {"id": version_id}))[
                        "data"
                    ]
                    ends = (version.get("source") or {}, version.get("target") or {})
                    if all(end.get("type") == "messageModelVersion" for end in ends):
                        source, target = [
                            json.dumps(
                                await sth_call(
                                    sth, "get_message_model_json_schema", {"versionId": end["id"]}
                                )
                            )
                            for end in ends
                        ]
                        schemas = (source, target)
        except RuntimeError as err:
            raise ToolError(str(err)) from err
        return "\n".join(parts), *(schemas or (None, None))

    return read


def _result(value: dict[str, Any]) -> ToolResult:
    return ToolResult(content=json.dumps(value, ensure_ascii=False))


def pipeline_tools(pipeline: Pipeline, generator: MappingGenerator | None = None) -> list[Tool]:
    AssetId = Annotated[
        str, Field(description="The data product's id, as in the catalog, e.g. 'ds::x-orders'.")
    ]
    read = mt.ToolAnnotations(readOnlyHint=True, openWorldHint=False)

    async def release_orders_to_pipeline(
        asset_id: AssetId,
        released: Annotated[bool, Field(description="true to release, false to withdraw.")],
        note: Annotated[str, Field(description="Why, for the planner.")] = "",
    ) -> ToolResult:
        return _result(await pipeline.release(current_participant(), asset_id, released, note))

    async def get_pipeline_status() -> ToolResult:
        return _result(pipeline.status(current_participant()))

    async def get_translation_mapping(asset_id: AssetId) -> ToolResult:
        return _result(pipeline.get_mapping(current_participant(), asset_id))

    async def update_translation_mapping(
        asset_id: AssetId,
        mapping: Annotated[
            dict[str, Any],
            Field(description="The whole message-translator mapping: fields, tables, filters."),
        ],
        sth_issue_number: Annotated[
            int, Field(description="The STH issue (its #number) that explains this change.")
        ],
        reason: Annotated[str, Field(description="What changes and why, in one sentence.")],
    ) -> ToolResult:
        return _result(
            await pipeline.update_mapping(
                current_participant(), asset_id, mapping, sth_issue_number, reason
            )
        )

    async def translate_orders(asset_id: AssetId) -> ToolResult:
        return _result(await pipeline.translate(current_participant(), asset_id))

    async def get_translation_run(
        run_id: Annotated[str, Field(description="The run's id, e.g. 'run-3'.")],
        outcome: Literal["failed", "filtered", "translated"] = "failed",
        code: Annotated[str, Field(description="Only failures with this code.")] = "",
        field: Annotated[str, Field(description="Only failures in this target field.")] = "",
        reason: Annotated[str, Field(description="Only orders filtered for this reason.")] = "",
        offset: Annotated[int, Field(ge=0)] = 0,
        limit: Annotated[int, Field(ge=1, le=MAX_PAGE)] = 10,
    ) -> ToolResult:
        return _result(
            pipeline.run_details(
                current_participant(), run_id, outcome, code, field, reason, offset, limit
            )
        )

    async def run_matching(
        run_ids: Annotated[
            list[str],
            Field(description="Runs to match together. Empty: the latest run of each asset."),
        ] = [],  # noqa: B006
    ) -> ToolResult:
        return _result(await pipeline.match(current_participant(), run_ids))

    planner = [_planner_only]
    tools = [
        FunctionTool.from_function(
            release_orders_to_pipeline,
            description=(
                "Release your own data product's orders to the Shared Container Planner's "
                "pipeline, or withdraw them. Until you release them, the planner cannot "
                "translate or match them. The planner never sees the orders themselves, only "
                "counts and, for an order that fails, its position, the field and the error. "
                "Release once you agree with the planner's mapping."
            ),
        ),
        FunctionTool.from_function(
            get_pipeline_status,
            auth=planner,
            annotations=read,
            description=(
                "Which data products their owners released to your pipeline, their current "
                "translation mapping version and their last translation run."
            ),
        ),
        FunctionTool.from_function(
            get_translation_mapping,
            auth=planner,
            annotations=read,
            description=(
                "The current translation mapping of a data product (a message-translator "
                "mapping: JSONata fields, lookup tables, filters) and its history."
            ),
        ),
        FunctionTool.from_function(
            update_translation_mapping,
            auth=planner,
            description=(
                "Set a new version of a data product's translation mapping, which "
                "translate_orders uses. The mapping is message-translator's format: 'fields' "
                "(target, and source, expression or constant), optional 'tables' for "
                "$lookup(table, key), 'functions', and 'preTransform'/'postTransform' filters. "
                "Every change must refer to an STH issue that explains it; the mapping in "
                "STH stays the source of truth."
            ),
        ),
        FunctionTool.from_function(
            translate_orders,
            auth=planner,
            description=(
                "Translate a released data product's orders with its current translation "
                "mapping into universal orders. Returns counts and the failures grouped by "
                "code and field, and the filtered orders grouped by reason, each with a few "
                "examples (the order's position and the error). A failing field fails only "
                "its order. Stored as a run, for get_translation_run and run_matching."
            ),
        ),
        FunctionTool.from_function(
            get_translation_run,
            auth=planner,
            annotations=read,
            description=(
                "More of one translation run: its failures (optionally of one code or field), "
                "its filtered orders (optionally for one reason), or its translated universal "
                "orders, a page at a time."
            ),
        ),
        FunctionTool.from_function(
            run_matching,
            auth=planner,
            description=(
                "Run your matching application on the universal orders of translation runs of "
                "released data products. Returns the matches, the empty km they save, the "
                "orders it rejects as corrupted (grouped by reason) and the number of "
                "unmatchable orders, per category of container type and shipping line."
            ),
        ),
    ]
    if generator is None:
        return tools

    async def generate_translation_mapping(
        asset_id: AssetId,
        mapping_version_ids: Annotated[
            list[str],
            Field(
                description="The STH mapping versions to generate from: the message model "
                "mapping and the code list mappings for this data product.",
                min_length=1,
            ),
        ],
    ) -> ToolResult:
        return _result(
            await generator.generate(current_participant(), asset_id, mapping_version_ids)
        )

    async def get_translation_mapping_session(
        session_id: Annotated[str, Field(description="As generate_translation_mapping gave.")],
    ) -> ToolResult:
        return _result(await generator.session(current_participant(), session_id))

    async def answer_translation_mapping_questions(
        session_id: str,
        event_id: Annotated[str, Field(description="The question round's event_id.")],
        answers: Annotated[
            list[dict[str, str]],
            Field(description="One {question_id, answer} per question you answer."),
        ],
        remark: Annotated[str, Field(description="Anything else it should know.")] = "",
    ) -> ToolResult:
        return _result(
            await generator.answer(current_participant(), session_id, event_id, answers, remark)
        )

    async def select_translation_mapping(
        session_id: str,
        result_id: Annotated[str, Field(description="A candidate's result_id.")],
    ) -> ToolResult:
        return _result(await generator.select(current_participant(), session_id, result_id))

    return [
        *tools,
        FunctionTool.from_function(
            generate_translation_mapping,
            auth=planner,
            description=(
                "Generate a data product's translation mapping from your mappings in Semantic "
                "Treehouse, with sssom-to-jsonata: the gateway reads the mapping versions' "
                "SSSOM and the message models' JSON schemas, and, if the owner released the "
                "orders, gives a few of them to the service as examples (not to you). Mapping "
                "notes in STH are its instructions: write conversions, lookups and filters "
                "there. Starts a session that takes minutes."
            ),
        ),
        FunctionTool.from_function(
            get_translation_mapping_session,
            auth=planner,
            annotations=read,
            description=(
                "A generation session's status, its open questions (answer them with "
                "answer_translation_mapping_questions), its last assessment and its candidate "
                "mappings with their test results."
            ),
        ),
        FunctionTool.from_function(
            answer_translation_mapping_questions,
            auth=planner,
            description=(
                "Answer a generation session's open question round. What only a haulier knows, "
                "ask it in STH first; what you decide, also record in STH."
            ),
        ),
        FunctionTool.from_function(
            select_translation_mapping,
            auth=planner,
            description=(
                "Make a generated candidate the data product's next translation mapping "
                "version, recording the session and the STH mapping versions it came from."
            ),
        ),
    ]


def build_generator(pipeline: Pipeline, url: str, sth_mcp_url: str) -> MappingGenerator:
    return MappingGenerator(pipeline, url, _sth_reader(sth_mcp_url))


def build_pipeline(
    backend: BackendClient,
    state_dir: Path,
    translator_url: str,
    translator_api_key: str,
    matching_url: str,
    sth_mcp_url: str,
) -> Pipeline:
    return Pipeline(
        backend,
        PipelineState(state_dir),
        httpx.AsyncClient(),
        translator_url,
        translator_api_key,
        matching_url,
        _sth_issue_check(sth_mcp_url),
    )
