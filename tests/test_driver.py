import threading
import time
from types import SimpleNamespace

import pytest

from paimonvox.runtime import Session


class Game:
    game_hwnd = 12
    capture_error = None
    _monitor_rect = (300, 0, 500, 200)

    def __init__(self):
        self.frame_lock = threading.Lock()
        self.capture_closed = threading.Event()
        self.stop_event = threading.Event()
        self.frame_num = 0
        self.active_keys = set()
        self.sent = []
        self.first = threading.Event()
        self.paused = False
        self.focus = 12
        self.before_input = lambda: None

    def advance(self):
        with self.frame_lock:
            self.frame_num += 1
            self.frame_captured_monotonic = time.monotonic()
            self.frame_buffer = self.frame_num

    def continuity_focus(self):
        return self.focus

    def step(self, actions, *, check_action, keep_inputs):
        for action in actions:
            self.before_input()
            check_action()
            self.sent.append(action)
            self.active_keys = set(action[1])
            self.first.set()
        if not keep_inputs():
            self.release_session_inputs()

    def release_session_inputs(self):
        self.active_keys.clear()

    def _set_key(self, key, pressed):
        pass


class Director:
    def __init__(self):
        self.session = Session()
        self.seen = []
        self.interruptions = []
        self.on_frame = lambda image: None

    def frame(self, image, frame_id, cursor, output):
        self.seen.append((image, frame_id))
        self.on_frame(image)
        return False

    def interrupt(self, event="takeover"):
        self.interruptions.append(event)
        self.session.interrupt()


def drive(game, director, request, *, stream=False, max_steps=1):
    from paimonvox.driver import _drive

    controller = SimpleNamespace(request_settings=lambda: (0, None), accepts=lambda _: True)
    mouse = SimpleNamespace(is_paused=lambda: game.paused, _hook=1)
    window = SimpleNamespace(crop=lambda x: x, cursor=lambda: (0, 0))
    game.advance()
    finished = threading.Timer(2, game.stop_event.set)
    finished.start()
    try:
        _drive(
            game,
            controller,
            mouse,
            director,
            lambda row: None,
            request,
            window,
            stream=stream,
            max_steps=max_steps,
        )
    finally:
        finished.cancel()


W = ((0, 0, 0), ["w"])
F = ((0, 0, 0), ["f"])


def test_stream_starts_early_and_does_not_replay_the_first_slice():
    game, director = Game(), Director()

    def request(image, batch, stream, generation):
        stream.publish([W])
        assert game.first.wait(1)
        assert not game.active_keys  # waiting for the next delta cannot prolong a hold
        stream.finish([W, F], {})
        return "", [W, F], {}

    drive(game, director, request, stream=True)
    assert game.sent == [W, F]
    assert director.interruptions == ["stop"]
    assert not game.active_keys


def test_new_capture_revokes_old_source_even_while_waiting_for_model():
    game, director = Game(), Director()
    observed = threading.Event()

    def update(image):
        if image == 2:
            director.session.update("pending")
            observed.set()

    director.on_frame = update

    def request(image, batch, stream, generation):
        game.advance()
        assert observed.wait(1)
        return "", [W, F], {}

    drive(game, director, request)
    assert director.seen == [(1, 1), (2, 2)]
    assert not game.sent


def test_early_slice_cancelled_on_focus_loss_and_stop():
    game, director = Game(), Director()

    def request(image, batch, stream, generation):
        stream.publish([W, F])
        assert game.first.wait(1)
        assert game.stop_event.wait(1)
        return "", [], {"discarded": True}

    def lose_focus():
        if game.sent:
            game.focus = None
            game.stop_event.set()

    game.before_input = lose_focus
    drive(game, director, request, stream=True)
    assert game.sent == [W]
    assert not game.active_keys and director.session.epoch > 0


def test_input_stops_if_stream_fails_after_first_slice():
    game, director = Game(), Director()

    def request(image, batch, stream, generation):
        stream.publish([W])
        assert game.first.wait(1)
        stream.finish([], {"error": "interrupted"})
        return "", [], {"error": "interrupted"}

    with pytest.raises(RuntimeError, match="inference"):
        drive(game, director, request, stream=True)
    assert game.sent == [W]
    assert not game.active_keys


def test_calibration_checks_client_area_and_monitor_bounds():
    from paimonvox.driver import _Window

    gui = SimpleNamespace(
        GetClientRect=lambda _: (0, 0, 100, 90),
        ClientToScreen=lambda *_: (340, 50),
        GetCursorPos=lambda: (378, 99),
    )
    window = _Window(Game(), gui)
    assert window.cursor() == (38, 49)
    with pytest.raises(RuntimeError):
        window.crop(SimpleNamespace(shape=(250, 200, 3)))
    gui.ClientToScreen = lambda *_: (240, 50)
    with pytest.raises(RuntimeError):
        window.cursor()


def test_non_windows_never_enters_live_control(monkeypatch):
    from paimonvox import driver

    monkeypatch.setattr(driver.sys, "platform", "darwin")
    with pytest.raises(RuntimeError, match="Windows"):
        driver.run([], None, None)


def test_takeover_requires_a_capture_after_reacquiring_focus():
    from paimonvox.driver import _drive

    game, director = Game(), Director()
    game.advance()
    game.focus = None
    unfocused = threading.Event()
    refocused = threading.Event()

    def focus():
        if game.focus is None:
            unfocused.set()
        else:
            refocused.set()
        return game.focus

    game.continuity_focus = focus

    def refocus():
        if unfocused.wait(1):
            game.focus = 12
            if refocused.wait(1):
                time.sleep(0.02)
                game.advance()

    t = threading.Thread(target=refocus)
    t.start()
    game.advance()
    controller = SimpleNamespace(request_settings=lambda: (0, None), accepts=lambda _: True)
    mouse = SimpleNamespace(_hook=1, is_paused=lambda: False)
    window = SimpleNamespace(crop=lambda x: x, cursor=lambda: (1, 2))
    received = []

    def request(image, batch, stream, generation):
        received.append(image)
        return "", [W], {}

    timer = threading.Timer(2, game.stop_event.set)
    timer.start()
    try:
        _drive(
            game,
            controller,
            mouse,
            director,
            lambda _: None,
            request,
            window,
            stream=False,
            max_steps=1,
        )
    finally:
        t.join()
        timer.cancel()
    assert received == [3]
    assert game.sent == [W]


def test_stream_drops_slices_when_source_epoch_changes_between_steps():
    game, director = Game(), Director()
    original_step = game.step

    def step(*args, **kwargs):
        original_step(*args, **kwargs)
        game.advance()

    game.step = step
    director.on_frame = lambda image: director.session.update("pending") if image == 2 else None

    def request(image, batch, stream, generation):
        stream.publish([W, F])
        stream.finish([W, F], {})
        return "", [W, F], {}

    drive(game, director, request, stream=True)
    assert game.sent == [W]
    assert not game.active_keys


def test_missing_mouse_hook_keeps_input_disarmed():
    from paimonvox.driver import _drive

    game, director = Game(), Director()
    with pytest.raises(RuntimeError, match="mouse guard"):
        _drive(
            game,
            None,
            SimpleNamespace(_hook=None),
            director,
            None,
            None,
            None,
            stream=False,
            max_steps=1,
        )
    assert not game.sent


def test_never_sends_pre_start_pixels_to_model():
    from paimonvox.driver import _drive

    game, director = Game(), Director()
    game.advance()
    controller = SimpleNamespace(request_settings=lambda: (0, None), accepts=lambda _: True)
    mouse = SimpleNamespace(_hook=1, is_paused=lambda: False)
    window = SimpleNamespace(crop=lambda x: x, cursor=lambda: (1, 2))
    received = []

    def request(image, batch, stream, generation):
        received.append(image)
        return "", [W], {}

    startup = time.monotonic()
    timer = threading.Timer(0.03, game.advance)
    stop = threading.Timer(1, game.stop_event.set)
    timer.start()
    stop.start()
    try:
        _drive(
            game,
            controller,
            mouse,
            director,
            lambda _: None,
            request,
            window,
            stream=False,
            max_steps=1,
            after=startup,
        )
    finally:
        timer.cancel()
        stop.cancel()
    assert received == [2]
    assert director.interruptions == ["stop"]


def test_capture_failure_has_its_own_stop_reason():
    game, director = Game(), Director()
    game.capture_closed.set()
    with pytest.raises(RuntimeError, match="capture"):
        drive(game, director, None)
    assert not game.sent
    assert director.interruptions == ["capture_lost"]
