"""Coordinate visual observations and optional asynchronous suggestions."""

import time

from .runtime import Session


class Director:
    def __init__(self, profile, emit, planner=None, goal=""):
        self.profile = profile
        self.emit = emit
        self.planner = planner
        self.goal = goal
        self.session = Session()
        self._attempts = 0
        self._aligned = None
        self._last_frame = -1
        self._submitted = None
        self._evidence = None

    def _event(self, event, **details):
        self.emit(
            {
                "event": event,
                "at_ms": time.monotonic_ns() // 1_000_000,
                "frame_id": self._last_frame,
                **details,
            }
        )

    def interrupt(self, event="takeover"):
        if self._submitted:
            self._finish("unknown")
        if self.planner:
            self.planner.cancel_pending()
        self.session.interrupt()
        self._aligned = None
        self._event(event)

    def _finish(self, reason):
        choice, target, _ = self._submitted
        self._event("outcome", choice=choice, target=target, reason=reason)
        self._submitted = self._evidence = None

    def frame(self, image, frame_id, cursor, output):
        """Return True when the input worker has already used this tick."""
        if frame_id <= self._last_frame:
            return False
        self._last_frame = frame_id
        view = self.profile.observe(image)
        s = self.session
        epoch = s.epoch
        ticket = s.update(view.kind, view.identity, tuple(view.targets))
        if self._submitted:
            _, expected, deadline = self._submitted
            result = self.profile.result(image)
            if ticket is not None or time.monotonic() > deadline:
                self._finish("unknown")
            elif result and result == self._evidence:
                self._finish("matched" if result == expected else "wrong_target")
            elif view.kind == "hud" and not result:
                self._finish("unknown")
            else:
                self._evidence = result
        if epoch != s.epoch:
            output.release()
            self._aligned = None
            if view.kind == "hud":
                self._event("hud")
            elif view.kind == "pending":
                self._event("pending")
        if ticket is not None:
            self._event("choice", choice=ticket)
            self._attempts = 0
            if self.planner:
                self.planner.submit(ticket, self.goal, s.candidates, view.jpeg)
        if view.kind != "choice" and self.planner:
            self.planner.cancel_pending()
        if view.kind != "choice" and s.protected:
            s.abstain(s.choice)
            self._aligned = None

        if self.planner:
            while (reply := self.planner.poll()) is not None:
                if reply.request_id != s.choice or not s.protected:
                    self._event("discard", choice=reply.request_id)
                elif reply.target is None:
                    s.abstain(reply.request_id)
                    self._event("abstain", choice=reply.request_id, reason=reply.error or "manual")
                elif s.answer(reply.request_id, reply.target):
                    self._event("answer", choice=reply.request_id, target=reply.target)
                else:
                    self._event("discard", choice=reply.request_id)
        if s.target is None:
            return False

        target = s.target
        x, y = view.targets[target]
        cx, cy = cursor()
        if (x, y) != (cx, cy):
            self._aligned = None
            if self._attempts >= 4:
                s.consume()
                self._event("abstain", choice=s.choice, reason="cursor")
                return False
            self._attempts += 1
            output.point(frame_id, (x - cx, y - cy))
            self._aligned = (x, y)
            return True
        # Require a second capture even when the cursor was already at the target.
        if self._aligned != (x, y):
            self._aligned = (x, y)
            return False
        if output.confirm(frame_id, target, lambda: cursor() == (x, y)):
            s.submitted()
            self._submitted = (s.choice, target, time.monotonic() + 3)
            return True
        return False
