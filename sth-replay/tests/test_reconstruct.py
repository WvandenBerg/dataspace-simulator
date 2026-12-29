"""The pure part of scripts/sth-replay.py reconstruct: which writes a milestone undoes, and in
which order. Run with `uv run --with pytest pytest sth-replay/tests`."""

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "sth-replay.py"
spec = importlib.util.spec_from_file_location("sth_replay", SCRIPT)
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)


def call(time, tool, arguments, result=""):
    return json.dumps({"time": time, "tool": tool, "arguments": arguments, "result": result})


LOG = [
    call("2026-12-27T13:48:00+00:00", "sth_list_issues", {}),
    call(
        "2026-12-27T13:49:00+00:00",
        "sth_create_specification",
        {"type": "mapping"},
        '{"data": {"type": "mappingSpec", "id": "MappingSpec_1"',
    ),
    call(
        "2026-12-27T13:50:00+00:00",
        "sth_save_mapping",
        {"mappingVersionId": "MappingVersion_1"},
        '{"data": {"id": "Mapping_1", "updatedAt": "x"',
    ),
    call(
        "2026-12-27T13:51:00+00:00",
        "sth_add_codelist_entries",
        {"versionId": "CodelistVersion_1", "entries": [{"code": "A"}]},
        '{"data": [',
    ),
    call("2026-12-27T13:52:00+00:00", "sth_create_issue", {}, '{"data": {"id": "Issue_1"'),
    call(
        "2026-12-27T13:53:00+00:00", "sth_add_issue_comment", {}, '{"data": {"id": "CommentPost_1"'
    ),
]


def test_reads_only_writes_with_their_created_ids():
    writes = replay.read_writes(LOG)
    assert [(w.kind, w.id) for w in writes] == [
        ("specification", "MappingSpec_1"),
        ("mapping", "Mapping_1"),
        ("entries", None),
        ("issue", "Issue_1"),
        ("comment", "CommentPost_1"),
    ]


def test_refuses_updates_and_unknown_writes():
    update = call("2026-12-27T13:50:00+00:00", "sth_save_mapping", {"mappingId": "Mapping_1"}, "")
    with pytest.raises(ValueError, match="only creates"):
        replay.read_writes([update])
    with pytest.raises(ValueError, match="not a create"):
        replay.read_writes([call("2026-12-27T13:50:00+00:00", "sth_delete_issue", {})])


def test_a_milestone_keeps_what_was_logged_before_it():
    writes = replay.read_writes(LOG)
    later = replay.after(writes, replay.parse_time("2026-12-27T13:51:00Z"))
    assert [w.kind for w in later] == ["entries", "issue", "comment"]


def test_deletes_what_refers_to_something_first():
    writes = replay.read_writes(LOG)
    writes[2].entries = [("CodelistEntry_1", "CodelistVersion_1")]
    plan = replay.deletion_plan(writes, {"MappingSpec_1": "mapping"})
    # A mapping specification goes before the code list entries its mappings may point at.
    assert [(kind, ident) for kind, ident, _ in plan] == [
        ("comment", "CommentPost_1"),
        ("issue", "Issue_1"),
        ("mapping", "Mapping_1"),
        ("specification", "MappingSpec_1"),
        ("entry", "CodelistEntry_1"),
    ]
    assert plan[2][2] == "MappingVersion_1"
