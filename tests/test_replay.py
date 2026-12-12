import json
import subprocess
import sys
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def replay(path):
    return subprocess.run(
        [sys.executable, "-m", "paimonvox", "replay", str(path)],
        text=True,
        check=False,
        capture_output=True,
    )


def test_delayed_reply_after_takeover_is_harmless():
    result = replay(EXAMPLES / "handoff.jsonl")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["recovery_ms"] == [250]


def test_old_confirmation_reports_its_source():
    result = replay(EXAMPLES / "stale.jsonl")
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["violations"] == [{"at_ms": 8010, "batch": 9, "choice": 1, "reason": "stale"}]


@pytest.mark.parametrize(
    "bad", ["", "{}", "oops", '{"at_ms":true,"event":"hud"}', '{"event":"choice","at_ms":0}', "[]"]
)
def test_bad_traces_are_not_passes(tmp_path, bad):
    path = tmp_path / "bad.jsonl"
    path.write_text(bad)
    result = replay(path)
    assert result.returncode == 2
    assert "Traceback" not in result.stderr


def test_duplicate_and_wrong_target(tmp_path):
    events = [
        {"event": "choice", "choice": 1},
        {"event": "confirm", "choice": 1, "batch": 1, "target": "b"},
        {"event": "answer", "choice": 1, "target": "a"},
        {"event": "confirm", "choice": 1, "batch": 2, "target": "a"},
        {"event": "choice", "choice": 2},
        {"event": "answer", "choice": 2, "target": "b"},
        {"event": "confirm", "choice": 2, "batch": 3, "target": "a"},
    ]
    path = tmp_path / "actions.jsonl"
    path.write_text("".join(json.dumps(dict(e, at_ms=i)) + "\n" for i, e in enumerate(events)))
    result = replay(path)
    assert result.returncode == 1
    assert [v["reason"] for v in json.loads(result.stdout)["violations"]] == [
        "premature",
        "duplicate",
        "wrong_target",
    ]


@pytest.mark.parametrize("event", ["stop", "capture_lost", "guard_lost", "pending"])
def test_cancellation_revokes_the_accepted_target(event):
    from paimonvox.replay import audit

    rows = [{"event": "choice"}, {"event": "answer"}, {"event": event}, {"event": "confirm"}]
    report = audit(
        json.dumps(row | {"choice": 1, "target": "2", "batch": 9, "at_ms": i})
        for i, row in enumerate(rows)
    )
    assert report["violations"][0]["reason"] == "stale"
