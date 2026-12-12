"""Opt-in desktop loop. Only the foreground thread owns game inputs."""

import inspect
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from .control import Inputs, Refresh, Revoked


class _Window:
    """Keep one physical client area inside the captured monitor."""

    def __init__(self, game, gui):
        self.hwnd = game.game_hwnd
        self.gui = gui
        self.monitor = game._monitor_rect
        self.origin = gui.ClientToScreen(self.hwnd, (0, 0))
        self.size = gui.GetClientRect(self.hwnd)[2:]
        x, y = self.origin
        w, h = self.size
        l, t, r, b = self.monitor
        if not (l <= x < x + w <= r and t <= y < y + h <= b):
            raise RuntimeError("Keep the game client fully inside the selected monitor")

    def check(self):
        if (
            self.gui.GetClientRect(self.hwnd)[2:] != self.size
            or self.gui.ClientToScreen(self.hwnd, (0, 0)) != self.origin
        ):
            raise RuntimeError("Game client moved or resized. Restart with the matching layout")

    def crop(self, frame):
        self.check()
        l, t, r, b = self.monitor
        if frame.shape[:2] != (b - t, r - l):
            raise RuntimeError("Capture dimensions do not match the selected monitor")
        x, y = self.origin[0] - l, self.origin[1] - t
        w, h = self.size
        return frame[y : y + h, x : x + w]

    def cursor(self):
        self.check()
        x, y = self.gui.GetCursorPos()
        return x - self.origin[0], y - self.origin[1]


class _Batch:
    """One inference worker appends validated slices. One consumer advances index."""

    def __init__(self, number, epoch):
        self.number, self.epoch = number, epoch
        self.actions = []
        self.index = 0
        self.failed = False

    def publish(self, slices, **kwargs):
        self.actions.extend(slices)

    def finish(self, actions, record):
        self.failed = not actions or "error" in record or record.get("discarded", False)
        if not self.failed:
            self.actions.extend(actions[len(self.actions) :])


def _drive(
    game, controller, mouse, director, emit, request, window, *, stream, max_steps, after=0.0
):
    session = director.session
    generation = None
    current = pending = None
    batches = deque()
    submitted = 0
    seen = requested = -1
    captured = 0.0
    interrupted = False
    exit_reason = "stop"

    def fresh():
        window.check()
        with game.frame_lock:
            return game.frame_num == seen

    def allowed():
        if game.stop_event.is_set() or not controller.accepts(generation):
            return False
        if batches and batches[0].epoch == session.epoch and batches[0].failed:
            raise RuntimeError("Lumine inference failed. Check the executor and restart")
        return (
            mouse._hook
            and not mouse.is_paused()
            and game.continuity_focus() == game.game_hwnd
            and not game.capture_closed.is_set()
            and game.capture_error is None
            and time.monotonic() - captured <= 0.25
        )

    with (
        ThreadPoolExecutor(max_workers=1) as worker,
        Inputs(game, session, allowed, emit, fresh=fresh) as output,
    ):
        # The desktop client serializes release_session_inputs against writes.
        # Pause must release held keys even during the client's slice timer.
        controller.bind_input_release(game.release_session_inputs)
        try:
            while not game.stop_event.is_set():
                if (
                    game.capture_error is not None
                    or game.capture_closed.is_set()
                    or not mouse._hook
                ):
                    exit_reason = "capture_lost" if mouse._hook else "guard_lost"
                    raise RuntimeError("Screen capture or physical mouse guard stopped")
                if pending is not None and pending.done():
                    _, actions, record = pending.result()
                    pending = None
                    if not stream:
                        current.finish(actions, record)
                    if (
                        current.failed
                        and current.epoch == session.epoch
                        and controller.accepts(generation)
                    ):
                        raise RuntimeError(
                            "Lumine inference failed. Check the executor and restart"
                        )
                if max_steps and submitted >= max_steps and not batches and pending is None:
                    break
                with game.frame_lock:
                    raw, frame_id, captured = (
                        game.frame_buffer,
                        game.frame_num,
                        game.frame_captured_monotonic,
                    )
                settings = controller.request_settings()
                if generation is None and settings:
                    generation = settings[0]
                if raw is None or captured is None or not allowed():
                    if not interrupted:
                        output.release()
                        if seen >= 0:
                            director.interrupt()
                        batches.clear()
                        interrupted = True
                    generation = None
                    game.stop_event.wait(0.01)
                    continue
                if interrupted:
                    interrupted = False
                    after = time.monotonic()
                if captured <= after:
                    game.stop_event.wait(0.003)
                    continue
                try:
                    assisted = False
                    if seen != frame_id:
                        seen = frame_id
                        frame = window.crop(raw)
                        assisted = director.frame(frame, frame_id, window.cursor, output)
                    while batches and batches[0].epoch != session.epoch:
                        output.release()
                        batches.popleft()
                    if (
                        pending is None
                        and len(batches) < 2
                        and requested != seen
                        and (not max_steps or submitted < max_steps)
                    ):
                        if not allowed():
                            raise Revoked
                        current = _Batch(submitted, session.epoch)
                        batches.append(current)
                        requested = seen
                        emit(
                            {
                                "event": "observation",
                                "at_ms": time.monotonic_ns() // 1_000_000,
                                "frame_id": seen,
                                "batch": submitted,
                                "epoch": current.epoch,
                            }
                        )
                        pending = worker.submit(
                            request, frame, submitted, current if stream else None, generation
                        )
                        submitted += 1
                    if not assisted and batches:
                        batch = batches[0]
                        if not batch.failed and batch.index < len(batch.actions):
                            idx = batch.index
                            batch.index += 1
                            output.send(
                                batch.epoch,
                                batch.number,
                                idx,
                                batch.actions[idx],
                                keep=batch.index < len(batch.actions),
                            )
                            continue
                        if pending is None or batch is not current:
                            batches.popleft()
                            continue
                    output.release()
                    game.stop_event.wait(0.003)
                except Refresh:
                    # The client may already have written part of a slice.
                    # Re-evaluate the capture without replaying the dequeued input.
                    continue
                except Revoked:
                    output.release()
                    director.interrupt()
                    batches.clear()
                    generation = None
                    interrupted = True
        finally:
            game.stop_event.set()
            controller.bind_input_release(None)
            output.release()
            director.interrupt(exit_reason)


def run(argv: list[str], director, emit):
    """Start the Windows client with mandatory pause, mouse takeover and cropping."""
    if sys.platform != "win32":
        raise RuntimeError("Assist requires the Windows desktop client")
    import win32gui
    from lumine2_client import cli
    from lumine2_client.env.game_env import GeneralGameEnv
    from lumine2_client.env.mouse_guard import UserMouseGuard
    from lumine2_client.model.action_protocol import parse_output
    from lumine2_client.model.frame_size import parse_frame_size
    from lumine2_client.model.inference import infer_action, process_frame
    from lumine2_client.session import SessionController

    if (
        "check_action" not in inspect.signature(GeneralGameEnv.step).parameters
        or "stream_batch" not in inspect.signature(infer_action).parameters
        or "controller" not in inspect.signature(cli.run_evaluation).parameters
        or not hasattr(GeneralGameEnv, "release_session_inputs")
    ):
        raise RuntimeError("This client does not support cancellable desktop input")
    argv = [*argv, "--no-execution-log", "--pause-hotkey", "--action-continuity", "off"]
    opts = cli.parse_args(argv)
    if not opts.game or not (opts.process_name or opts.window_id) or opts.no_crop_window:
        raise ValueError("Assist requires --game and --process-name or --window-id, with cropping")
    if opts.frame_size == "dynamic":
        raise ValueError("Use a fixed resolution or auto in assist mode")
    if opts.execution_data_path:
        raise ValueError("Assist only supports metadata traces")

    def loop(game, model, args, fout, *, system_prompt, controller, **kwargs):
        if not game.crop_to_window:
            raise RuntimeError("Assist requires game window cropping")
        if game.window_id is not None:
            game.game_hwnd = game.window_id
        else:
            game._attach_game()
        game.reserve_pause_chord = True
        window = _Window(game, win32gui)
        size = parse_frame_size(args.frame_size)

        def request(image, batch, stream, generation):
            return infer_action(
                model,
                image,
                args.instruction,
                {"role": "system", "content": system_prompt},
                batch,
                process_frame,
                parse_output,
                stream_batch=stream,
                frame_options=(size, "fixed"),
                admit_request=lambda: controller.admit_request(generation),
            )

        with UserMouseGuard(pause_seconds=(args.user_mouse_pause_ms or 750) / 1000) as mouse:
            _drive(
                game,
                controller,
                mouse,
                director,
                emit,
                request,
                window,
                stream=args.stream_actions,
                max_steps=args.max_steps,
                after=time.monotonic(),
            )

    cli.run_evaluation(loop, argv, controller=SessionController())
