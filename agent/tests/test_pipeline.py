"""The pipeline's data boundary: what the planner may and may not see, and who may do what."""

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastmcp.exceptions import ToolError

from sim_agent.backend import BackendClient, BackendError
from sim_agent.gateway.participants import Participant
from sim_agent.gateway.pipeline import MappingGenerator, Pipeline, PipelineState

DS = "ds"
PLANNER = Participant(DS, f"{DS}::planner", pipeline=True)
HAULIER = Participant(DS, f"{DS}::haulier")
OTHER = Participant(DS, f"{DS}::other")
ASSET = f"{DS}::haulier-orders"
SECRET = "Customer Secret BV"

ORDERS = [
    {"ref": "1", "place": "Venlo", "customer": SECRET},
    {"ref": "2", "place": "Atlantis", "customer": SECRET},
    {"ref": "1", "place": "Venlo", "customer": SECRET},  # the same order twice
    {"ref": "4", "place": "Tilburg", "kind": "TERMINAL", "weight": 0.0},
]
XML = "<Orders><Order><ref>1</ref></Order><Order><ref>2</ref></Order></Orders>"
MAPPING = {"fields": [{"target": "company_reference", "source": "ref"}]}


class FakeBackend(BackendClient):
    def __init__(self, content: str) -> None:
        self.content = content

    async def asset(self, asset_id: str) -> dict[str, Any]:
        if asset_id != ASSET:
            raise BackendError("not found", status=404)
        return {
            "id": ASSET,
            "dataspaceId": DS,
            "ownerNodeId": HAULIER.participant_id,
            "ownerName": "Haulier",
            "content": self.content,
        }


class FakeTranslator:
    """Like message-translator: echoes each message as rawMessage, and fails one with an
    error quoting a source value, as `Key "x" not found` does."""

    def __init__(self) -> None:
        self.mappings: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if "message" in body:
            assert body["message"] == XML
            doc = {"Orders": {"Order": [{"ref": 1}, {"ref": 2}]}}
            return httpx.Response(
                200, json={"translatedMessages": [{"translatedMessage": {"doc": doc}}]}
            )
        self.mappings.append(body["mapping"])
        out: dict[str, list] = {
            "translatedMessages": [],
            "failedMessages": [],
            "filteredMessages": [],
        }
        for m in body["messages"]:
            if m.get("kind") == "TERMINAL":
                # JavaScript gives 0.0 back as 0.
                raw = m | {"weight": 0}
                out["filteredMessages"].append({"rawMessage": raw, "reasons": [{"reason": "x"}]})
            elif m.get("place") == "Atlantis":
                error = {"code": "LOOKUP_KEY_NOT_FOUND", "field": "o", "message": 'Key "atlantis"'}
                out["failedMessages"].append({"rawMessage": m, "errors": [error]})
            else:
                translated = {"company_reference": str(m["ref"])}
                out["translatedMessages"].append({"rawMessage": m, "translatedMessage": translated})
        return httpx.Response(200, json=out)


class FakeSssomToJsonata:
    """Like sssom-to-jsonata: a session with one question round and one candidate."""

    def __init__(self) -> None:
        self.created: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/translate-configuration-request":
            self.created.append(json.loads(request.content))
            return httpx.Response(201, json={"sessionID": "s-1"})
        if path.endswith("/status"):
            return httpx.Response(200, json={"branches": [{"branchID": "b", "status": "x"}]})
        if path.endswith("/trace"):
            question = {"questionID": "q1", "question": "Is 'ONBEKEND' a place?"}
            event = {"eventID": "e1", "status": "unanswered", "questions": [question]}
            return httpx.Response(200, json={"events": [event]})
        if path.endswith("/results"):
            return httpx.Response(200, json={"mappingResults": [{"resultID": "r1"}]})
        if path.endswith("/r1"):
            result = {"result": json.dumps(MAPPING), "mappingNotes": ["no table for places"]}
            return httpx.Response(200, json={"mappingResult": result})
        return httpx.Response(200, json={})


def make(
    tmp_path: Path, content: str, issues: frozenset[int] = frozenset()
) -> tuple[Pipeline, FakeTranslator, FakeSssomToJsonata]:
    async def issue_exists(participant: Participant, number: int) -> bool:
        return number in issues

    translator, sssom = FakeTranslator(), FakeSssomToJsonata()

    def route(request: httpx.Request) -> httpx.Response:
        return (sssom if request.url.host == "sssom" else translator)(request)

    pipeline = Pipeline(
        FakeBackend(content),
        PipelineState(tmp_path),
        httpx.AsyncClient(transport=httpx.MockTransport(route)),
        "http://translator",
        "",
        "http://matching",
        issue_exists,
    )
    return pipeline, translator, sssom


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_unreleased_orders_are_refused_and_released_ones_never_returned(tmp_path: Path) -> None:
    pipeline, _, _ = make(tmp_path, json.dumps(ORDERS), frozenset({7}))
    run(pipeline.update_mapping(PLANNER, ASSET, MAPPING, 7, "first mapping"))
    with pytest.raises(ToolError, match="has not released"):
        run(pipeline.translate(PLANNER, ASSET))

    run(pipeline.release(HAULIER, ASSET, True, "mapping checked"))
    summary = run(pipeline.translate(PLANNER, ASSET))
    details = [
        pipeline.run_details(PLANNER, summary["run_id"], outcome, "", "", "", 0, 20)
        for outcome in ("failed", "filtered", "translated")
    ]
    stored = (tmp_path / f"{DS}.json").read_text()
    for seen in [json.dumps(summary), *map(json.dumps, details), stored]:
        assert SECRET not in seen
        assert "rawMessage" not in seen

    assert (summary["translated"], summary["failed"], summary["filtered"]) == (2, 1, 1)
    assert summary["failures"][0]["examples"] == [{"order": 2, "message": 'Key "atlantis"'}]
    assert summary["filters"][0]["orders"] == [4]
    assert [t["order"] for t in details[2]["items"]] == [1, 3]

    run(pipeline.release(HAULIER, ASSET, False, "withdrawn"))
    with pytest.raises(ToolError, match="has not released"):
        run(pipeline.translate(PLANNER, ASSET))


def test_only_the_owner_releases(tmp_path: Path) -> None:
    pipeline, _, _ = make(tmp_path, json.dumps(ORDERS))
    for participant in (OTHER, PLANNER):
        with pytest.raises(ToolError, match="your own"):
            run(pipeline.release(participant, ASSET, True, ""))


def test_a_mapping_change_needs_an_existing_sth_issue(tmp_path: Path) -> None:
    pipeline, _, _ = make(tmp_path, json.dumps(ORDERS), frozenset({7}))
    with pytest.raises(ToolError, match="no issue #8"):
        run(pipeline.update_mapping(PLANNER, ASSET, MAPPING, 8, "fix"))
    assert run(pipeline.update_mapping(PLANNER, ASSET, MAPPING, 7, "fix"))["version"] == 1
    assert pipeline.get_mapping(PLANNER, ASSET)["history"][0]["sth_issue"] == 7


def test_xml_orders_are_split_and_a_failure_stays_with_its_order(tmp_path: Path) -> None:
    pipeline, translator, _ = make(tmp_path, XML, frozenset({1}))
    run(pipeline.release(HAULIER, ASSET, True, ""))
    run(pipeline.update_mapping(PLANNER, ASSET, MAPPING, 1, "abort by default"))
    run(pipeline.translate(PLANNER, ASSET))
    fallback = {"action": "fallback", "fallback": None}
    run(pipeline.update_mapping(PLANNER, ASSET, MAPPING | {"onError": fallback}, 1, "fallback"))
    summary = run(pipeline.translate(PLANNER, ASSET))

    assert summary["orders"] == 2
    assert translator.mappings[0]["onError"] == {"action": "skip"}
    assert translator.mappings[1]["onError"] == fallback


def test_generation_sends_example_orders_only_once_released(tmp_path: Path) -> None:
    pipeline, _, sssom = make(tmp_path, json.dumps(ORDERS))

    async def read_sth(participant: Participant, ids: list[str]) -> tuple[str, None, None]:
        return f"# sssom of {', '.join(ids)}", None, None

    generator = MappingGenerator(pipeline, "http://sssom", read_sth)
    run(generator.generate(PLANNER, ASSET, ["mv-1"]))
    assert sssom.created[0]["referenceDocuments"] == []

    run(pipeline.release(HAULIER, ASSET, True, ""))
    started = run(generator.generate(PLANNER, ASSET, ["mv-1", "mv-2"]))
    sent = sssom.created[1]
    assert sent["sssom"] == "# sssom of mv-1, mv-2"
    assert SECRET in json.dumps(sent["referenceDocuments"])

    session = run(generator.session(PLANNER, started["session_id"]))
    selected = run(generator.select(PLANNER, started["session_id"], "r1"))
    for seen in (started, session, selected):
        assert SECRET not in json.dumps(seen)
    assert session["open_questions"][0]["event_id"] == "e1"
    history = pipeline.get_mapping(PLANNER, ASSET)["history"]
    assert history[-1]["source"] == "sssom-to-jsonata"
    assert history[-1]["mapping_versions"] == ["mv-1", "mv-2"]

    elsewhere = Participant("other-ds", "other-ds::planner", pipeline=True)
    with pytest.raises(ToolError, match="no mapping session"):
        run(generator.session(elsewhere, started["session_id"]))
