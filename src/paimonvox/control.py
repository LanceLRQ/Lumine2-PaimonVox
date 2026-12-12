"""Last input check for the desktop client. A single worker owns all writes."""

import time

from .runtime import Session


class Revoked(Exception):
    """The action no longer belongs to the current screen or operator."""


class Inputs:
    def __init__(self, game, session: Session, allowed, emit):
        self.game = game
        self.session = session
        self.allowed = allowed
        self.emit = emit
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
            self._check()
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
        if self._current is not None and not self._current():
            raise Revoked

    def _step(self, epoch, batch, index, action, keep=False):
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
        self._step(epoch, batch, index, action, keep)

    def point(self, frame_id, delta):
        if self.session.target is not None:
            self._step(self.session.epoch, frame_id, 0, ((*delta, 0), []))

    def confirm(self, frame_id, target, current):
        if self.session.target != target or target is None:
            return False
        self.release()
        self._confirming = self.session.consume()
        self._current = current
        try:
            self._step(self.session.epoch, frame_id, 0, ((0, 0, 0), ["LMB"]))
        finally:
            self._current = self._confirming = None
        return True
