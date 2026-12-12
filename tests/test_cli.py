import json
from unittest.mock import patch

import pytest

from paimonvox.cli import main


def test_observe_forwards_only_client_flags_and_drains_trace(tmp_path):
    trace = tmp_path / "session.jsonl"

    def client(argv, emit):
        assert argv == ["--game", "example"]
        emit({"event": "observation", "at_ms": 9})
        emit({"event": "observation", "at_ms": 13})

    with patch("paimonvox.lumine.observe", client):
        assert main(["observe", "--trace", str(trace), "--", "--game", "example"]) == 0
    assert [json.loads(line)["at_ms"] for line in trace.read_text().splitlines()] == [9, 13]


def test_never_overwrite_an_existing_trace(tmp_path):
    trace = tmp_path / "existing.jsonl"
    trace.write_text("important")
    with pytest.raises(SystemExit) as failed:
        main(["observe", "--trace", str(trace), "--", "--game", "example"])
    assert failed.value.code == 2
    assert trace.read_text() == "important"
