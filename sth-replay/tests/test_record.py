"""The leak check of scripts/sth-replay.py record.

Run with `uv run --with pytest pytest sth-replay/tests`."""

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "sth-replay.py"
spec = importlib.util.spec_from_file_location("sth_replay", SCRIPT)
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)


def test_finds_real_addresses_and_removed_project_names():
    body = b'{"by": "jan@example.nl", "agent": "agent-x@agents.invalid", "note": "see RWS"}'
    assert replay.leaks(body, "application/json", ["RWS", "nlcius"]) == ["jan@example.nl", "RWS"]


def test_names_count_as_whole_words_in_text_only():
    assert replay.leaks(b"arrows and CRWSX", "text/plain", ["RWS"]) == []
    assert replay.leaks(b"PK\x03\x04 RWS jan@example.nl", "application/vnd.ms-excel", ["RWS"]) == []
