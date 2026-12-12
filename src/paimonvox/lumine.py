"""Pass-through observation of the Lumine client. No client imports during replay."""

import inspect
import json
import time
from collections.abc import Callable


def _ms() -> int:
    return time.monotonic_ns() // 1_000_000


class _ObservedGame:
    """Delegate every input to the original game, including its handoff callbacks."""

    def __init__(self, game):
        self.game = game

    def __getattr__(self, name):
        return getattr(self.game, name)

    @property
    def reserve_pause_chord(self):
        return self.game.reserve_pause_chord

    @reserve_pause_chord.setter
    def reserve_pause_chord(self, value):
        self.game.reserve_pause_chord = value

    def observe(self):
        frame, metadata = self.game.observe()
        return frame, dict(metadata, pv_observed_ms=_ms())

    def step(self, actions, *, on_slice=None, on_batch_complete=None, **options):
        # Both supported loops carry this batch's own timing dictionary into
        # the final step record, even if the stream is interrupted. A later
        # frame may already be in flight. Never infer the source from order.
        timing = None
        if inspect.isfunction(on_batch_complete):
            timing = inspect.getclosurevars(on_batch_complete).nonlocals.get("timing")
        if isinstance(timing, dict) and "action_started_at_unix" in timing:
            receipts = []
            timing["pv_slices"] = receipts
            original = on_slice

            def on_slice(action):
                receipts.append(
                    {
                        "completed_ms": _ms(),
                        "mouse": list(action[0]),
                        "keys": sorted(self.game.active_keys),
                    }
                )
                if original is not None:
                    original(action)

        return self.game.step(
            actions, on_slice=on_slice, on_batch_complete=on_batch_complete, **options
        )


class _EventLog:
    """Runs on the client's log writer, never on the action thread."""

    def __init__(self, emit, native):
        self.emit = emit
        self.native = native

    def write(self, line):
        row = json.loads(line)
        observed = row.pop("pv_observed_ms", None)
        receipts = row.pop("pv_slices", None)
        if self.native is not None:
            self.native.write(json.dumps(row, ensure_ascii=False) + "\n")
        source = row.get("executed_action_observation_index")
        self.emit(
            {
                "event": "observation",
                "at_ms": _ms(),
                "observed_ms": observed,
                "observation": row["observation_index"],
                "frame_id": row.get("observation_frame_id"),
                "captured_at_unix": row.get("observation_captured_at_unix"),
                "status": row.get("action_status", "unknown"),
                "batch": source,
                "stream": row.get("stream_actions", False),
                "slices": receipts if source is not None else None,
            }
        )
        return len(line)

    def flush(self):
        if self.native is not None:
            self.native.flush()


def observe(argv: list[str], emit: Callable[[dict], None]) -> None:
    """Run Lumine normally. Only explicitly requested native logs retain images."""
    from lumine2_client.cli import run_evaluation
    from lumine2_client.run import run_loop

    def observed_loop(game, model, args, fout, **kwargs):
        log = _EventLog(emit, fout if args.execution_data_path else None)
        return run_loop(_ObservedGame(game), model, args, log, **kwargs)

    if "controller" in inspect.signature(run_evaluation).parameters and not any(
        arg.split("=", 1)[0] in ("--execution-data-path", "--no-execution-log") for arg in argv
    ):
        argv = [*argv, "--no-execution-log"]
    run_evaluation(observed_loop, argv)
