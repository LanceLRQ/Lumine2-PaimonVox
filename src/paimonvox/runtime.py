"""Single-owner session state. Only the client loop may grant a confirmation."""


class Session:
    def __init__(self):
        self.epoch = 0
        self.protected = False
        self.choice = 0
        self.identity = ""
        self.candidates = ()
        self.target = None
        self._manual = False
        self._waiting = False
        self._visible = False

    def update(self, kind: str, identity: str = "", candidates: tuple[str, ...] = ()) -> int | None:
        """Return a request number only on entry to a new, stable choice."""
        if kind == "hud":
            if self.protected:
                self.interrupt()
                self.identity = ""
                self.protected = False
                self._manual = False
            return None
        if kind in ("choice", "pending") and not self.protected:
            self.protected = True
            self.epoch += 1
        self._visible = kind == "choice"
        if not self._visible or self._manual:
            self.target = None
            return None
        if identity == self.identity and candidates == self.candidates:
            return None
        self.epoch += 1
        self.choice += 1
        self.identity, self.candidates = identity, candidates
        self.target = None
        self._waiting = True
        return self.choice

    def answer(self, choice: int, target: str) -> bool:
        if (
            choice != self.choice
            or not self._waiting
            or not self._visible
            or target not in self.candidates
        ):
            return False
        self.target = target
        self._waiting = False
        return True

    def abstain(self, choice: int) -> None:
        if choice == self.choice:
            self._waiting = False

    def consume(self) -> str | None:
        target, self.target = self.target, None
        return target

    def submitted(self) -> None:
        # Pointer occlusion, highlights and animated text can change a visual ID.
        # An input receipt alone cannot prove the next row belongs to a new choice.
        self._manual = True

    def interrupt(self) -> None:
        """A visible or forming choice stays manual until the control HUD returns."""
        self._manual = self.protected
        self.epoch += 1
        self._visible = self._waiting = False
        self.target = None
