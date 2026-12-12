"""One calibrated, fixed-size dialogue layout. No OCR or input injection."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Literal

import cv2
import numpy as np


@dataclass(frozen=True)
class View:
    kind: Literal["choice", "pending", "hud", "unknown"]
    identity: str = ""
    targets: dict[str, tuple[int, int]] = field(default_factory=dict)
    jpeg: bytes = b""


Rect = tuple[int, int, int, int]


def _rect(value, width: int, height: int) -> Rect:
    if not isinstance(value, list) or len(value) != 4 or any(type(n) is not int for n in value):
        raise ValueError("Expected [x, y, width, height] in integer pixels")
    x, y, w, h = value
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > width or y + h > height:
        raise ValueError(f"Rectangle outside {width}x{height}: {value}")
    return x, y, w, h


def _crop(frame: np.ndarray, box: Rect) -> np.ndarray:
    x, y, w, h = box
    return frame[y : y + h, x : x + w]


def _gray(frame: np.ndarray, box: Rect) -> np.ndarray:
    return cv2.cvtColor(_crop(frame, box), cv2.COLOR_BGR2GRAY)


def _lettering(row: np.ndarray, box: Rect) -> np.ndarray:
    # Suppress scenery visible behind the translucent panel, keeping the light glyphs.
    gray = _gray(row, box)
    if np.count_nonzero(gray > 185) > gray.size // 2:
        gray = 255 - gray
    return np.maximum(gray, 185)


def _matches(sample: np.ndarray, reference: np.ndarray, threshold: float) -> bool:
    # A highlighted row can invert its icon and lettering.
    score = cv2.matchTemplate(sample, reference, cv2.TM_CCOEFF_NORMED)[0, 0]
    return abs(score) >= threshold


@dataclass
class Profile:
    """Load a fresh profile per session. Observe frames in capture order."""

    size: tuple[int, int]
    rows: list[Rect]
    marker: Rect
    text: Rect
    hud: Rect
    _icons: list[np.ndarray]
    _hud_icon: np.ndarray
    _results: dict[str, tuple[Rect, np.ndarray]] = field(default_factory=dict, init=False)
    _previous: list[np.ndarray] = field(default_factory=list, init=False)
    _active: list[np.ndarray] = field(default_factory=list, init=False)
    _sequence: int = field(default=0, init=False)

    @classmethod
    def load(cls, path: Path) -> Profile:
        cfg = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(cfg, dict) or not isinstance(cfg.get("rows"), list) or not cfg["rows"]:
            raise ValueError("Provide a nonempty list of choice rows")

        def image(name: str, source: dict) -> np.ndarray:
            if not isinstance(source.get(name), str) or not source[name]:
                raise ValueError(f"Missing image path: {name}")
            data = (path.parent / source[name]).read_bytes()
            result = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None
            if result is None:
                raise ValueError(f"Cannot decode {name}")
            return result

        choices = image("choice_image", cfg)
        free = image("hud_image", cfg)
        if free.shape != choices.shape:
            raise ValueError("Calibration images must have identical dimensions")
        height, width = choices.shape[:2]
        rows = [_rect(row, width, height) for row in cfg["rows"]]
        for upper, lower in pairwise(rows):
            if upper[1] + upper[3] > lower[1] or upper[2:] != lower[2:]:
                raise ValueError("Use equal-size, non-overlapping rows from top to bottom")
        marker = _rect(cfg.get("marker"), *rows[0][2:])
        text = _rect(cfg.get("text"), *rows[0][2:])
        hud = _rect(cfg.get("hud"), width, height)
        icons = [_gray(_crop(choices, row), marker) for row in rows]
        hud_icon = _gray(free, hud)
        # Uniform templates would match even an unrelated, featureless screen.
        if any(icon.std() < 8 for icon in [*icons, hud_icon]):
            raise ValueError("Choose distinctive marker and HUD icons with higher contrast")
        if _matches(_gray(choices, hud), hud_icon, 0.9) or any(
            _matches(_gray(_crop(free, row), marker), icon, 0.85) for row, icon in zip(rows, icons)
        ):
            raise ValueError("Choice and HUD markers must distinguish the two screens")
        if any(_lettering(_crop(choices, row), text).std() < 4 for row in rows):
            raise ValueError("The text region must include the lettering in every row")
        profile = cls((height, width), rows, marker, text, hud, icons, hud_icon)
        results = cfg.get("results", {})
        valid_ids = {str(i) for i in range(1, len(rows) + 1)}
        if not isinstance(results, dict) or not results.keys() <= valid_ids:
            raise ValueError("Expected results keyed by choice ID")
        images = {}
        for target, entry in results.items():
            if not isinstance(entry, dict) or "region" not in entry:
                raise ValueError(f"Invalid result for choice {target}")
            region = _rect(entry["region"], width, height)
            result = image("image", entry)
            profile._check_frame(result)
            template = _gray(result, region)
            if template.std() < 8 or any(
                _matches(_gray(base, region), template, 0.95) for base in (choices, free)
            ):
                raise ValueError(f"Choose a distinctive result marker for choice {target}")
            profile._results[target] = (region, template)
            images[target] = result
        if any(profile.result(frame) != target for target, frame in images.items()):
            raise ValueError("Result markers must distinguish all calibrated outcomes")
        return profile

    def result(self, frame: np.ndarray) -> str | None:
        """Identify a unique visible outcome. The caller correlates it to a click."""
        if not self._results:
            return None
        self._check_frame(frame)
        found = None
        for target, (region, template) in self._results.items():
            sample = _gray(frame, region)
            score = cv2.matchTemplate(sample, template, cv2.TM_CCOEFF_NORMED)[0, 0]
            if score >= 0.95 and sample.std() >= 8:
                if found is not None:
                    return None
                found = target
        return found

    def _check_frame(self, frame: np.ndarray) -> None:
        if (
            frame.dtype != np.uint8
            or frame.ndim != 3
            or frame.shape[:2] != self.size
            or frame.shape[2] not in (3, 4)
        ):
            self._previous = []
            raise ValueError("Expected BGR or BGRA pixels at the calibrated capture size")

    def observe(self, frame: np.ndarray) -> View:
        self._check_frame(frame)
        rows = [_crop(frame, row) for row in self.rows]
        hits = [
            _matches(_gray(row, self.marker), icon, 0.85) for row, icon in zip(rows, self._icons)
        ]
        hud_visible = _matches(_gray(frame, self.hud), self._hud_icon, 0.9)
        if not all(hits) or hud_visible:
            self._previous = []
            if any(hits):
                return View("pending")
            if hud_visible:
                self._active = []
                return View("hud")
            return View("unknown")

        labels = [_lettering(row, self.text) for row in rows]
        if any(label.std() < 4 for label in labels):
            self._previous = []
            return View("pending")

        def same(previous: list[np.ndarray]) -> bool:
            return bool(previous) and all(
                _matches(label, ref, 0.97) for label, ref in zip(labels, previous)
            )

        stable = same(self._previous)
        self._previous = labels
        if not stable:
            return View("pending")
        if not same(self._active):
            self._sequence += 1
        self._active = labels
        targets = {str(i): (x + w // 2, y + h // 2) for i, (x, y, w, h) in enumerate(self.rows, 1)}
        ok, data = cv2.imencode(".jpg", np.vstack([row[:, :, :3] for row in rows]))
        if not ok:
            raise ValueError("Cannot encode the choice rows")
        return View("choice", str(self._sequence), targets, data.tobytes())
