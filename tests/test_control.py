import pytest

from paimonvox.control import Inputs, Revoked
from paimonvox.runtime import Session


class Window:
    def __init__(self):
        self.active_keys = set()
        self.events = []
        self.before = lambda: None
        self.fail = False

    def _set_key(self, key, pressed):
        self.events.append((key, pressed))
        if self.fail and pressed:
            raise OSError("device error")
        return True

    def release_session_inputs(self):
        for key in list(self.active_keys):
            self._set_key(key, False)
            self.active_keys.remove(key)

    def step(self, actions, *, check_action, keep_inputs):
        for mouse, keys in actions:
            check_action()
            for key in keys:
                self.before()
                check_action()
                self.active_keys.add(key)
                self._set_key(key, True)
        if not keep_inputs():
            self.release_session_inputs()


@pytest.fixture
def port():
    game, session, log = Window(), Session(), []
    with Inputs(game, session, lambda: True, log.append) as output:
        yield game, session, output, log
    assert "_set_key" not in vars(game)


def test_fast_path_and_cross_batch_release(port):
    game, s, out, events = port
    out.send(s.epoch, 3, 0, ((4, 1, 0), ["w"]), keep=True)
    s.update("pending")
    with pytest.raises(Revoked):
        out.send(0, 3, 1, ((0, 0, 0), ["LMB"]))
    assert game.events == [("w", True), ("w", False)]
    assert [e["event"] for e in events if e["event"] in ("down", "up")] == ["down", "up"]


def test_confirm_keys_cannot_bypass_choice_or_move_pointer(port):
    game, s, out, events = port
    s.update("pending")
    for i, key in enumerate(["LMB", "enter", "space", "f", "esc"]):
        out.send(s.epoch, 3, i, ((40, 1, 3), [key]))
    assert not game.events
    assert all(e["mouse"] == [0, 0, 0] for e in events if e["event"] == "slice")
    s.update("choice", "a", ("1", "2"))
    assert s.answer(s.choice, "2")
    assert out.confirm(4, "2", lambda: True)
    assert not out.confirm(5, "2", lambda: True)
    assert game.events == [("LMB", True), ("LMB", False)]
    assert [e["batch"] for e in events if e["event"] == "confirm"] == [4]


def test_pause_during_slice_prevents_press(port):
    game, s, out, events = port
    game.before = s.interrupt
    with pytest.raises(Revoked):
        out.send(s.epoch, 1, 0, ((0, 0, 0), ["e"]))
    assert not game.events


def test_cursor_recheck_and_partial_write(port):
    game, s, out, events = port
    s.update("choice", "a", ("1",))
    s.answer(s.choice, "1")
    with pytest.raises(Revoked):
        out.confirm(4, "1", lambda: False)
    assert not game.events
    assert s.target is None
    s.update("choice", "b", ("1",))
    s.answer(s.choice, "1")
    game.fail = True
    with pytest.raises(OSError):
        out.confirm(5, "1", lambda: True)
    assert not any(e["event"] == "confirm" for e in events)
    assert not game.active_keys


def test_teardown_releases_held_keys_even_on_interruption():
    game, s = Window(), Session()
    with pytest.raises(RuntimeError):
        with Inputs(game, s, lambda: True, lambda event: None) as out:
            out.send(s.epoch, 1, 0, ((0, 0, 0), ["w"]), keep=True)
            raise RuntimeError("stream disconnected")
    assert game.events[-1] == ("w", False)


def test_new_capture_before_auxiliary_press_preserves_only_unspent_target():
    from paimonvox.control import Refresh

    game, s = Window(), Session()
    s.update("choice", "a", ("1",))
    s.answer(s.choice, "1")
    fresh = True

    def invalidate():
        nonlocal fresh
        fresh = False

    game.before = invalidate
    with Inputs(game, s, lambda: True, lambda _: None, fresh=lambda: fresh) as out:
        with pytest.raises(Refresh):
            out.confirm(1, "1", lambda: True)
        assert not game.events and s.target == "1"
        with pytest.raises(Refresh):
            out.point(1, (4, 4))
        game.before = lambda: None
        fresh = True
        assert out.confirm(2, "1", lambda: True)
        assert not out.confirm(3, "1", lambda: True)
    assert game.events == [("LMB", True), ("LMB", False)]
