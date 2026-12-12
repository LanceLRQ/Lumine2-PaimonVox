import json
import time
from types import SimpleNamespace

import pytest

from paimonvox.control import Inputs
from paimonvox.director import Director
from paimonvox.games.genshin import View
from paimonvox.replay import audit
from test_control import Window


class Profile:
    def result(self, view):
        return None

    def observe(self, view):
        return view


class Answers:
    def __init__(self):
        self.requests = []
        self.ready = []

    def submit(self, ticket, goal, candidates, image):
        self.requests.append((ticket, goal, candidates, image))

    def cancel_pending(self):
        self.cancelled = True

    def poll(self):
        return self.ready.pop(0) if self.ready else None

    def reply(self, target, ticket=1):
        self.ready.append(SimpleNamespace(request_id=ticket, target=target, error=None))


CHOICE = View("choice", "A", {"1": (10, 10), "2": (10, 50)}, b"crop")


@pytest.mark.parametrize("delay", [0, 3000, 8000])
def test_pointer_then_one_click_then_handoff(delay, monkeypatch):
    now = 0
    monkeypatch.setattr(time, "monotonic_ns", lambda: now * 1_000_000)
    planner, game, log = Answers(), Window(), []
    director = Director(Profile(), log.append, planner, "South")
    with Inputs(game, director.session, lambda: True, log.append) as out:
        assert not director.frame(View("pending"), 1, lambda: (0, 0), out)
        assert not director.frame(CHOICE, 2, lambda: (0, 0), out)
        assert planner.requests == [(1, "South", ("1", "2"), b"crop")]
        frame = 3
        while now < delay:
            assert not director.frame(CHOICE, frame, lambda: (0, 0), out)
            out.send(director.session.epoch, frame, 0, ((30, 0, 0), ["LMB"]))
            assert not game.events and log[-1]["mouse"] == [0, 0, 0]
            now += 250
            frame += 1
        planner.reply("2")
        assert director.frame(CHOICE, frame, lambda: (0, 0), out)
        assert game.events == []
        now += 17
        assert director.frame(CHOICE, frame + 1, lambda: (10, 50), out)
        planner.reply("2")
        assert not director.frame(CHOICE, frame + 2, lambda: (10, 50), out)
        assert game.events == [("LMB", True), ("LMB", False)]
        director.frame(View("hud"), frame + 3, lambda: (10, 50), out)
        assert not director.session.protected
        now += 33
        out.send(director.session.epoch, frame + 4, 0, ((10, 0, 0), ["w"]))
        assert game.events[-2:] == [("w", True), ("w", False)]
        assert [e["at_ms"] for e in log if e["event"] == "confirm"] == [delay + 17]
        report = audit(map(json.dumps, log))
        assert report["recovery_ms"] == [33] and not report["violations"]
        assert len(planner.requests) == 1


@pytest.mark.parametrize("key", ["w", "LMB"])
@pytest.mark.parametrize("exit_kind", ["hud", "takeover"])
def test_first_free_input_never_waits_for_planner(key, exit_kind):
    planner, game, log = Answers(), Window(), []
    d = Director(Profile(), log.append, planner, "South")
    with Inputs(game, d.session, lambda: True, log.append) as out:
        d.frame(CHOICE, 1, None, out)
        if exit_kind == "takeover":
            d.interrupt()
        d.frame(View("hud"), 2, None, out)
        out.send(d.session.epoch, 1, 0, ((15, 0, 0), [key]))
        planner.reply("2")
        d.frame(View("hud"), 3, None, out)
        assert game.events == [(key, True), (key, False)]
        assert log[-1]["event"] == "discard"
        assert not game.active_keys


@pytest.mark.parametrize("kind", ["unknown", "pending", "hud", "takeover"])
def test_late_answer_cannot_move_or_confirm(kind):
    planner, game, log = Answers(), Window(), []
    d = Director(Profile(), log.append, planner, "goal")
    with Inputs(game, d.session, lambda: True, log.append) as out:
        d.frame(CHOICE, 1, lambda: (0, 0), out)
        if kind == "takeover":
            d.interrupt()
        else:
            d.frame(View(kind), 2, lambda: (0, 0), out)
        planner.reply("1")
        for frame_id in range(3, 6):
            d.frame(CHOICE, frame_id, lambda: (10, 10), out)
        assert not game.events
        assert not any(e["event"] == "answer" for e in log)


def test_manual_protection_never_chooses():
    game, log = Window(), []
    d = Director(Profile(), log.append)
    with Inputs(game, d.session, lambda: True, log.append) as out:
        for frame_id in range(4):
            d.frame(CHOICE, frame_id, lambda: (10, 10), out)
        assert d.session.protected and not game.events
        assert [e["event"] for e in log].count("choice") == 1


def test_stuck_cursor_gives_up():
    planner, game, log = Answers(), Window(), []
    d = Director(Profile(), log.append, planner, "goal")
    planner.reply("2")
    with Inputs(game, d.session, lambda: True, log.append) as out:
        for i in range(20):
            d.frame(CHOICE, i, lambda: (0, 0), out)
    assert not game.events
    assert 0 < len([e for e in log if e["event"] == "slice"]) <= 4
    assert d.session.target is None


@pytest.mark.parametrize(
    ("seen", "reason"), [("1", "wrong_target"), ("2", "matched"), (None, "unknown")]
)
def test_require_two_frames_of_outcome_evidence(seen, reason):
    class ResultProfile(Profile):
        def result(self, image):
            return seen

    planner, game, log = Answers(), Window(), []
    d = Director(ResultProfile(), log.append, planner, "goal")
    planner.reply("2")
    with Inputs(game, d.session, lambda: True, log.append) as out:
        for i, view in enumerate([CHOICE, CHOICE, View("unknown"), View("hud")]):
            d.frame(view, i, lambda: (10, 50), out)
            if i == 2:
                assert not any(e["event"] == "outcome" for e in log)
        assert [e["reason"] for e in log if e["event"] == "outcome"] == [reason]


def test_cursor_over_text_cannot_grant_another_click_before_the_hud():
    game, log, planner = Window(), [], Answers()
    d = Director(Profile(), log.append, planner, "goal")
    with Inputs(game, d.session, lambda: True, log.append) as out:
        for i, identity in enumerate(["a", "cursor", "a"]):
            view = View("choice", identity, {"1": (10, 10)}, b"same")
            planner.reply("1", i + 1)
            for frame in range(i * 3, i * 3 + 3):
                d.frame(view, frame, lambda: (10, 10), out)
        assert game.events == [("LMB", True), ("LMB", False)]
        assert len(planner.requests) == 1


def test_takeover_during_pending_keeps_first_choice_manual_until_hud():
    game, log, planner = Window(), [], Answers()
    d = Director(Profile(), log.append, planner, "goal")
    with Inputs(game, d.session, lambda: True, log.append) as out:
        d.frame(View("pending"), 0, None, out)
        d.interrupt()
        d.frame(CHOICE, 1, None, out)
        assert planner.requests == []
        d.frame(View("hud"), 2, None, out)
        d.frame(CHOICE, 3, None, out)
        assert len(planner.requests) == 1
