"""The observer must never replace the client's actions or guess their source."""

import io
import json
import sys
from types import ModuleType, SimpleNamespace

import pytest


class Window:
    def __init__(self):
        self.active_keys = set()
        self.actions = []

    def observe(self):
        return b"private pixels", {"observation_frame_id": 14, "observation_captured_at_unix": 23.5}

    def step(self, actions, *, on_slice, on_batch_complete, keep_inputs, **kwargs):
        for action in actions:
            self.actions.append(action)
            self.active_keys = set(action[1]) - {"f12"}
            if on_slice is not None:
                on_slice(action)
        on_batch_complete()
        return keep_inputs()


def install_client(monkeypatch, run_loop, window, log):
    package = ModuleType("lumine2_client")
    cli = ModuleType("lumine2_client.cli")
    run = ModuleType("lumine2_client.run")

    def evaluate(loop, argv):
        args = SimpleNamespace(execution_data_path="explicit" if argv else None)
        return loop(
            window, "model", args, log, system_prompt="private prompt", controller="controller"
        )

    cli.run_evaluation = evaluate
    run.run_loop = run_loop
    for module in [package, cli, run]:
        monkeypatch.setitem(sys.modules, module.__name__, module)


@pytest.mark.parametrize("stream", [False, True])
def test_overlap_preserves_action_and_links_completed_slices(monkeypatch, stream):
    from paimonvox.lumine import observe

    actions = [((1, 2, 0), ["w", "f12"]), ((0, 0, 0), ["d"])]
    client_callbacks = []
    window = Window()
    native = io.StringIO()

    def run(game, model, args, log, *, system_prompt, controller):
        assert (model, system_prompt, controller) == ("model", "private prompt", "controller")
        game.reserve_pause_chord = True
        pixels, first = game.observe()
        assert pixels == b"private pixels"
        game.observe()  # A newer frame is captured before this response is dispatched.
        timing = {"action_started_at_unix": 71.1}

        def completed():
            timing["action_slices_duration_ms"] = 65

        assert game.step(
            iter(actions) if stream else actions,
            on_slice=client_callbacks.append,
            on_batch_complete=completed,
            keep_inputs=lambda: True,
        )
        log.write(
            json.dumps(
                dict(
                    first,
                    **timing,
                    observation_index=5,
                    executed_action_observation_index=5,
                    action_status="executed",
                    stream_actions=stream,
                    processed_frame="private pixels",
                    raw_output="private reply",
                )
            )
            + "\n"
        )
        log.flush()

    install_client(monkeypatch, run, window, native)
    events = []
    observe([], events.append)
    assert window.reserve_pause_chord and window.actions == client_callbacks == actions
    assert native.getvalue() == ""
    assert len(events) == 1
    (event,) = events
    assert "private" not in json.dumps(event)
    assert event["event"] == "observation"
    assert event["observed_ms"] <= event["at_ms"]
    assert (event["observation"], event["batch"], event["frame_id"]) == (5, 5, 14)
    assert event["stream"] is stream
    assert [item["keys"] for item in event["slices"]] == [["w"], ["d"]]
    assert event["slices"][0]["mouse"] == [1, 2, 0]


def test_interrupted_batch_has_only_completed_slices_and_discards_unmatched(monkeypatch):
    from paimonvox.lumine import observe

    native = io.StringIO()
    events = []

    def run(game, model, args, log, **kwargs):
        def broken():
            yield ((0, 0, 0), ["f"])
            raise InterruptedError

        timing = {"action_started_at_unix": 99.1}

        def completed():
            timing["done"] = True

        with pytest.raises(InterruptedError):
            game.step(broken(), on_slice=None, on_batch_complete=completed, keep_inputs=None)
        log.write(
            json.dumps(
                dict(
                    timing,
                    observation_index=6,
                    executed_action_observation_index=6,
                    action_status="interrupted",
                    raw_output="private",
                )
            )
            + "\n"
        )
        log.write(
            json.dumps(
                {
                    "observation_index": 7,
                    "action_status": "discarded",
                    "executed_action_observation_index": None,
                }
            )
            + "\n"
        )
        log.flush()

    install_client(monkeypatch, run, Window(), native)
    observe(["--execution-data-path", "explicit"], events.append)
    assert json.loads(native.getvalue().splitlines()[0])["raw_output"] == "private"
    assert "private" not in json.dumps(events)
    assert events[0]["status"] == "interrupted"
    assert [item["keys"] for item in events[0]["slices"]] == [["f"]]
    assert events[1]["batch"] is events[1]["slices"] is None


def test_unknown_client_callback_never_borrows_a_different_observation(monkeypatch):
    from paimonvox.lumine import observe

    events = []

    def run(game, model, args, log, **kwargs):
        game.step(
            [((0, 0, 0), ["f"])],
            on_slice=None,
            on_batch_complete=lambda: None,
            keep_inputs=lambda: False,
        )
        log.write(
            json.dumps(
                {
                    "observation_index": 8,
                    "executed_action_observation_index": 8,
                    "action_status": "executed",
                }
            )
            + "\n"
        )

    window = Window()
    install_client(monkeypatch, run, window, None)
    observe([], events.append)
    assert window.actions == [((0, 0, 0), ["f"])]
    assert events[0]["slices"] is None


def test_desktop_disables_native_log_by_default(monkeypatch):
    from paimonvox.lumine import observe

    install_client(monkeypatch, None, None, None)
    received = []

    def desktop(callback, argv, *, controller=None):
        received.extend(argv)

    monkeypatch.setattr(sys.modules["lumine2_client.cli"], "run_evaluation", desktop)
    observe(["--game", "example"], lambda row: None)
    assert "--no-execution-log" in received
