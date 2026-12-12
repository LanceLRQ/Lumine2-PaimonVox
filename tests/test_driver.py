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


class Controller:
    paused = False
    release = None

    def request_settings(self):
        return None if self.paused else (0, None)

    def accepts(self, generation):
        return generation == 0 and not self.paused

    def bind_input_release(self, release):
        self.release = release

    def pause(self):
        self.paused = True
        if self.release:
            self.release()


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

    controller = Controller()
    mouse = SimpleNamespace(is_paused=lambda: game.paused, _hook=1)
    window = SimpleNamespace(crop=lambda x: x, check=lambda: None, cursor=lambda: (0, 0))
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
    controller = Controller()
    mouse = SimpleNamespace(_hook=1, is_paused=lambda: False)
    window = SimpleNamespace(crop=lambda x: x, check=lambda: None, cursor=lambda: (1, 2))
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
            Controller(),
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
    controller = Controller()
    mouse = SimpleNamespace(_hook=1, is_paused=lambda: False)
    window = SimpleNamespace(crop=lambda x: x, check=lambda: None, cursor=lambda: (1, 2))
    received = []

    def request(image, batch, stream, generation):
        received.append(image)
        return "", [W], {}

    # The initial capture and startup can share a Windows clock tick.
    startup = game.frame_captured_monotonic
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


@pytest.mark.parametrize("key", ["LMB", "enter", "space", "f", "esc"])
def test_new_frame_just_before_interaction_returns_to_detection(key):
    game, director = Game(), Director()
    game.before_input = game.advance
    director.on_frame = lambda frame: director.session.update("pending") if frame == 2 else None

    def request(image, batch, stream, generation):
        actions = [((0, 0, 0), [key]), W]
        stream.publish(actions)
        stream.finish(actions, {})
        return "", actions, {}

    drive(game, director, request, stream=True)
    assert game.sent == []
    assert director.seen == [(1, 1), (2, 2)]
    assert director.interruptions == ["stop"]


def test_normal_frame_turnover_keeps_continuous_movement():
    game, director = Game(), Director()
    game.before_input = game.advance
    drive(game, director, lambda *_: ("", [W, W], {}))
    assert game.sent == [W, W]
    assert director.interruptions == ["stop"]


def test_stream_failure_at_final_input_check_cancels_the_already_dequeued_slice():
    game, director = Game(), Director()
    finish = threading.Event()
    failed = threading.Event()

    def fail_now():
        finish.set()
        assert failed.wait(1)

    game.before_input = fail_now

    def request(image, batch, stream, generation):
        stream.publish([W])
        assert finish.wait(1)
        stream.finish([], {"error": "truncated"})
        failed.set()
        return "", [], {"error": "truncated"}

    with pytest.raises(RuntimeError, match="inference"):
        drive(game, director, request, stream=True)
    assert not game.sent
    assert director.interruptions == ["stop"]


def test_window_reposition_after_capture_blocks_click():
    from paimonvox.driver import _drive

    game, director = Game(), Director()
    game.advance()
    moved = False

    def move_window():
        nonlocal moved
        moved = True

    def check():
        if moved:
            raise RuntimeError("window moved")

    game.before_input = move_window
    window = SimpleNamespace(crop=lambda x: x, cursor=lambda: (0, 0), check=check)
    ctrl = Controller()
    mouse = SimpleNamespace(_hook=1, is_paused=lambda: False)
    with pytest.raises(RuntimeError, match="moved"):
        _drive(
            game,
            ctrl,
            mouse,
            director,
            lambda _: None,
            lambda *_: ("", [F], {}),
            window,
            stream=False,
            max_steps=1,
        )
    assert not game.sent


def test_pause_releases_held_keys_before_slice_wait_returns():
    from paimonvox.driver import _drive

    game, director, controller = Game(), Director(), Controller()
    game.advance()
    mouse = SimpleNamespace(_hook=1, is_paused=lambda: False)
    window = SimpleNamespace(crop=lambda x: x, cursor=lambda: (0, 0), check=lambda: None)
    held_at_pause = []

    def long_slice(actions, *, check_action, keep_inputs):
        check_action()
        game.active_keys.add("w")
        controller.pause()
        held_at_pause.append(set(game.active_keys))
        game.stop_event.set()

    game.step = long_slice
    _drive(
        game,
        controller,
        mouse,
        director,
        lambda _: None,
        lambda *_: ("", [W, W], {}),
        window,
        stream=False,
        max_steps=1,
    )
    assert held_at_pause == [set()]
    assert controller.release is None
