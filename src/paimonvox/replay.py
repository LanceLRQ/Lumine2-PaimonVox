"""Check emitted inputs independently of the live controller."""

import json
from collections.abc import Iterable


def audit(lines: Iterable[str]) -> dict:
    active = target = resumed = None
    violations, recovery = [], []
    submitted, seen = set(), set()
    previous = -1
    total = 0
    for total, line in enumerate(lines, 1):
        error = ValueError(f"invalid event at line {total}")
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            raise error from None
        if not isinstance(row, dict):
            raise error
        event, now = row.get("event"), row.get("at_ms")
        choice = row.get("choice")
        if not isinstance(event, str) or type(now) is not int or now < max(previous, 0):
            raise error
        previous = now
        if event in ("choice", "answer", "confirm") and type(choice) is not int:
            raise error
        if event in ("answer", "confirm") and (
            not isinstance(row.get("target"), str) or not row["target"]
        ):
            raise error
        if event == "choice":
            if choice in seen:
                raise error
            seen.add(choice)
            active, target, resumed = choice, None, None
        elif event == "answer" and choice == active:
            target = row["target"]
        elif event in (
            "takeover",
            "exit",
            "hud",
            "pause",
            "pending",
            "stop",
            "capture_lost",
            "guard_lost",
        ):
            active = target = None
            resumed = now if event == "hud" else None
        elif event == "move" and resumed is not None:
            recovery.append(now - resumed)
            resumed = None
        elif event == "confirm":
            if type(row.get("batch")) is not int:
                raise error
            reason = None
            if active != choice:
                reason = "stale"
            elif choice in submitted:
                reason = "duplicate"
            elif target is None:
                reason = "premature"
            elif row["target"] != target:
                reason = "wrong_target"
            submitted.add(choice)
            if reason:
                violations.append(
                    {"at_ms": now, "batch": row["batch"], "choice": choice, "reason": reason}
                )
    if not total:
        raise ValueError("empty trace")
    return {"events": total, "violations": violations, "recovery_ms": recovery}
