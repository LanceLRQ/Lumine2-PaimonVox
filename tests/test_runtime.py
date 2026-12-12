import pytest

from paimonvox.runtime import Session


@pytest.mark.parametrize("delay", [0, 3000, 8000])
@pytest.mark.parametrize("manual", [True, False])
def test_late_reply_does_not_reopen_dialogue(delay, manual):
    session = Session()
    session.update("pending")
    assert session.protected
    ticket = session.update("choice", "first", ("1", "2"))
    assert ticket is not None
    if delay == 0:
        assert session.answer(ticket, "1")
    if manual:
        session.interrupt()
    session.update("unknown")
    session.update("hud")
    assert not session.protected
    assert not session.answer(ticket, "2")
    assert session.target is None
    assert not session.protected


def test_flicker_and_duplicate_replies_do_not_grant_another_click():
    s = Session()
    first = s.update("choice", "a", ("1", "2"))
    assert not s.answer(first + 1, "1")
    assert not s.answer(first, "3")
    assert s.answer(first, "2")
    assert not s.answer(first, "1")
    assert s.consume() == "2"
    for kind in ("unknown", "pending"):
        s.update(kind)
        assert s.protected
        assert s.update("choice", "a", ("1", "2")) is None
        assert s.consume() is None
    s.update("hud")
    assert s.update("choice", "a", ("1", "2")) != first


def test_visual_change_cancels_old_target_before_replacing_request():
    s = Session()
    old = s.update("choice", "a", ("1", "2"))
    s.update("pending")
    assert not s.answer(old, "1")
    new = s.update("choice", "b", ("1", "2"))
    assert new != old and not s.answer(old, "1")
    assert s.answer(new, "2")
    s.interrupt()
    assert s.consume() is None
    assert s.update("choice", "b", ("1", "2")) is None
    assert s.protected


def test_ordinary_dialogue_is_free_and_a_rejected_attempt_is_not_retried():
    s = Session()
    s.update("unknown")
    assert not s.protected
    ticket = s.update("choice", "a", ("1",))
    s.abstain(ticket)
    assert not s.answer(ticket, "1")
    assert s.protected
    assert s.update("choice", "a", ("1",)) is None
