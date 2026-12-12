"""Offline integration check for the installed Lumine client.

Run with 'python tools/check_client.py' in an environment with both packages.
The real client runs with an in-memory test window and a fixed model response.
"""

import inspect
import io
import json
import threading
from types import SimpleNamespace
from unittest.mock import patch

from lumine2_client import cli, run
from lumine2_client.model.action_protocol import parse_output

from paimonvox.lumine import observe


class TestWindow:
    action_duration = 1 / 30

    def __init__(self):
        self.stop_event = threading.Event()
        self.active_keys = set()
        self.first_slice = threading.Event()
        self.frames = []
        self.index = 0

    def reset(self):
        pass

    _check_stop = _check_realtime_input = _execute_no_op_action = reset

    def observe(self):
        self.index += 1
        return None, {"observation_frame_id": 10 * self.index}

    def step(self, actions, *, on_slice, on_batch_complete, keep_inputs, **options):
        for action in actions:
            if "check_action" in options:
                options["check_action"]()
            self.frames.append(action)
            self.active_keys = set(action[1])
            self.first_slice.set()
            if on_slice:
                on_slice(action)
        on_batch_complete()
        keep_inputs()

    def _release_keys(self, keys):
        self.active_keys.difference_update(keys)


class Model:
    first = "<|action_start|>8 -3 0<|action_sep|>W<|action_sep|>"
    rest = "LB<|action_end|>"

    def __init__(self, game):
        self.game = game

    def reset(self):
        pass

    def complete(self, messages, *, observation_index):
        return self.first + self.rest

    def complete_stream(self, messages, *, observation_index, on_delta):
        on_delta(self.first)
        if not self.game.first_slice.wait(3):
            raise RuntimeError("The first slice waited for the whole reply")
        on_delta(self.rest)
        return self.first + self.rest


def check(stream):
    events = []
    args = SimpleNamespace(
        instruction="demo",
        max_steps=2,
        frame_size="1280x720",
        stream_actions=stream,
        handoff_release_keys=set(),
        execution_data_path=None,
    )
    game = TestWindow()

    def evaluate(loop, argv):
        return loop(game, Model(game), args, io.StringIO(), system_prompt="demo")

    inspect.signature(cli.run_evaluation).bind(evaluate, [])
    with patch.object(cli, "run_evaluation", evaluate):
        observe([], events.append)
    expected = parse_output(Model.first + Model.rest)[1]
    assert game.frames == expected * 2, game.frames
    assert len(events) == 2, events
    for index, event in enumerate(events):
        assert event["frame_id"] == 10 * (index + 1)
        assert event["batch"] == event["observation"] == index
        assert event["stream"] is stream
        assert event["status"] == "executed"
        assert [(tuple(item["mouse"]), item["keys"]) for item in event["slices"]] == expected
    print(json.dumps({"stream": stream, "batches": len(events), "slices": len(game.frames)}))


if __name__ == "__main__":
    check(False)
    if hasattr(run, "StreamingActionBatch"):
        check(True)
