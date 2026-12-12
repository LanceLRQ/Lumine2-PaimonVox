"""Last input check for the desktop client. A single worker owns all writes."""

import time

from .runtime import Session


class Revoked(Exception):
    """The action no longer belongs to the current screen or operator."""


class Refresh(Exception):
    """An unseen capture must be evaluated before another interaction."""


class Inputs:
    def __init__(self, game, session: Session, allowed, emit, *, fresh=None):
        self.game = game
        self.session = session
        self.allowed = allowed
        self.emit = emit
        self.fresh = fresh
        self.batch = self.index = None
        self._confirming = None
        self._current = None

    def __enter__(self):
        # on_slice runs after the complete slice, too late to record a partial press.
        # Scope the receipt callback to this one client instance and restore on exit.
        self._instance_key = vars(self.game).get("_set_key")
        self._write_key = self.game._set_key
        self.game._set_key = self._record_key
        return self

    def __exit__(self, *_):
        try:
            self.release()
        finally:
            if self._instance_key is None:
                del self.game._set_key
            else:
                self.game._set_key = self._instance_key

    def release(self):
        if self.game.active_keys:
            self.game.release_session_inputs()

    def _event(self, event, **details):
        self.emit(
            {
                "at_ms": time.monotonic_ns() // 1_000_000,
                "event": event,
                "batch": self.batch,
                "index": self.index,
                **details,
            }
        )

    def _record_key(self, key, pressed):
        if pressed:
            try:
                self._check()
            except BaseException:
                # The client adds a key to active_keys before asking us to
                # write it. Do not send a release for a press that never ran.
                self.game.active_keys.discard(key)
                raise
            if key == "LMB" and self._confirming is not None:
                self.session.consume()
                self._guard_frame = False
                self._current = None
        result = self._write_key(key, pressed)
        if result is False or result is None:
            raise OSError("Client failed to write input")
        self._event("down" if pressed else "up", key=key)
        if pressed and key == "LMB" and self._confirming is not None:
            self._event("confirm", choice=self.session.choice, target=self._confirming)
        if pressed and key in ("w", "a", "s", "d") and not self.session.protected:
            self._event("move")
        return result

    def _check(self):
        if self._epoch != self.session.epoch or not self.allowed():
            raise Revoked
        aligned = self._current is None or self._current()
        if self._guard_frame and self.fresh is not None and not self.fresh():
            raise Refresh
        if not aligned:
            raise Revoked

    def _step(self, epoch, batch, index, action, keep=False, *, guard_frame=True):
        self._guard_frame = guard_frame
        self._epoch, self.batch, self.index = epoch, batch, index
        try:
            self._check()
            self.game.step([action], check_action=self._check, keep_inputs=lambda: keep)
            self._event("slice", mouse=list(action[0]), keys=list(action[1]))
        except BaseException:
            self.release()
            raise

    def send(self, epoch, batch, index, action, *, keep=False):
        if self.session.protected:
            # Do not let a model move the pointer, change the row or submit it.
            keys = [key for key in action[1] if key in ("w", "a", "s", "d")]
            action = ((0, 0, 0), keys)
        interacting = not {"LMB", "RMB", "MMB", "enter", "space", "esc", "f"}.isdisjoint(action[1])
        self._step(epoch, batch, index, action, keep, guard_frame=interacting)

    def point(self, frame_id, delta):
        if self.session.target is not None:
            self._step(self.session.epoch, frame_id, 0, ((*delta, 0), []))

    def confirm(self, frame_id, target, current):
        if self.session.target != target or target is None:
            return False
        self.release()
        self._confirming = target
        self._current = current
        try:
            self._step(self.session.epoch, frame_id, 0, ((0, 0, 0), ["LMB"]))
        except Revoked:
            self.session.consume()
            raise
        finally:
            self._current = self._confirming = None
        return True
