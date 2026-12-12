"""Calibrated, synthetic desktop frames. Nothing here needs a game window."""

import json

import cv2
import numpy as np
import pytest

from paimonvox.games.genshin import Profile


@pytest.fixture
def layout(tmp_path):
    cfg = {
        "choice_image": "choices.png",
        "hud_image": "hud.png",
        "rows": [[30, 18, 100, 24], [30, 58, 100, 24]],
        "marker": [2, 4, 14, 16],
        "text": [20, 2, 76, 20],
        "hud": [6, 88, 18, 18],
    }
    options = np.full((120, 160, 3), 20, np.uint8)
    for y, label in ((18, "North"), (58, "South")):
        cv2.circle(options, (39, y + 12), 5, (255, 255, 255), 2)
        cv2.putText(options, label, (51, y + 16), 0, 0.5, (225, 225, 225), 1)
    hud = np.zeros_like(options)
    hud[90:104, 12:18] = 255
    hud[94:100, 8:22] = 255
    path = tmp_path / "layout.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    assert cv2.imwrite(str(tmp_path / "choices.png"), options)
    assert cv2.imwrite(str(tmp_path / "hud.png"), hud)
    return path, options, hud


def test_pending_then_confirmed_centres_bgra_and_minimum_crop(layout):
    path, frame, _ = layout
    profile = Profile.load(path)
    pending = profile.observe(frame)
    assert pending.kind == "pending"
    assert not pending.targets and not pending.jpeg
    view = profile.observe(cv2.cvtColor(frame, cv2.COLOR_BGR2BGRA))
    assert view.kind == "choice"
    assert view.targets == {"1": (80, 30), "2": (80, 70)}
    decoded = cv2.imdecode(np.frombuffer(view.jpeg, np.uint8), cv2.IMREAD_COLOR)
    assert decoded.shape == (48, 100, 3)
    assert np.mean(cv2.absdiff(decoded[:24], frame[18:42, 30:130])) < 3
    assert np.mean(cv2.absdiff(decoded[24:], frame[58:82, 30:130])) < 3


def test_reorder_requires_new_evidence_highlight_does_not(layout):
    path, frame, _ = layout
    profile = Profile.load(path)
    profile.observe(frame)
    first = profile.observe(frame)
    highlighted = frame.copy()
    highlighted[18:42] = 255 - highlighted[18:42]
    assert profile.observe(highlighted).identity == first.identity
    swapped = frame.copy()
    swapped[18:42], swapped[58:82] = frame[58:82], frame[18:42]
    assert profile.observe(swapped).kind == "pending"
    second = profile.observe(swapped)
    assert second.kind == "choice" and second.identity != first.identity


def test_occlusion_keeps_identity_hud_ends_it(layout):
    path, frame, hud = layout
    profile = Profile.load(path)
    profile.observe(frame)
    first = profile.observe(frame)
    assert profile.observe(np.zeros_like(frame)).kind == "unknown"
    assert profile.observe(frame).kind == "pending"
    assert profile.observe(frame).identity == first.identity
    restored = profile.observe(hud)
    assert restored.kind == "hud" and not restored.targets and not restored.jpeg
    assert profile.observe(frame).kind == "pending"
    assert profile.observe(frame).identity != first.identity


def test_missing_row_or_unrendered_text_never_authorizes_click(layout):
    path, frame, hud = layout
    profile = Profile.load(path)
    for rect in (np.s_[58:82, :], np.s_[58:82, 50:126]):
        partial = frame.copy()
        partial[rect] = 20
        partial[88:106] = hud[88:106]
        for _ in range(3):
            view = profile.observe(partial)
            assert view.kind == "pending"
            assert not view.targets and not view.jpeg


@pytest.mark.parametrize(
    "changes",
    [
        {"rows": []},
        {"rows": [[30, 18, 100, 24], [30, 20, 100, 24]]},
        {"marker": [-2, 0, 20, 20]},
        {"text": [20, 2, 85, 20]},
        {"hud": [145, 82, 25, 15]},
        {"hud": [6, 88, 0, 12]},
        {"hud": [6, 88, 4.5, 12]},
        {"hud": [121, 83, 10, 10]},
        {"choice_image": "hud.png"},
        {"hud_image": 123},
    ],
)
def test_rejects_unsafe_layout_or_unusable_reference(layout, changes):
    path, _, _ = layout
    cfg = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(cfg | changes), encoding="utf-8")
    with pytest.raises(ValueError):
        Profile.load(path)


def test_refuses_size_or_format_changes(layout):
    path, frame, _ = layout
    profile = Profile.load(path)
    for bad in [frame[1:], frame[:, :, 0], frame.astype(np.float32)]:
        with pytest.raises(ValueError):
            profile.observe(bad)


def test_conflicting_hud_and_all_choices_are_never_actionable(layout):
    path, frame, hud = layout
    profile = Profile.load(path)
    frame[88:106] = hud[88:106]
    for _ in range(3):
        view = profile.observe(frame)
        assert view.kind == "pending" and not view.targets and not view.jpeg


def test_rejects_a_reference_with_mismatched_resolution(layout):
    path, _, hud = layout
    assert cv2.imwrite(str(path.parent / "hud.png"), hud[:90])
    with pytest.raises(ValueError):
        Profile.load(path)


def test_unknown_layout_requires_fresh_frames_before_reusing_evidence(layout):
    path, frame, _ = layout
    profile = Profile.load(path)
    profile.observe(frame)
    with pytest.raises(ValueError):
        profile.observe(frame[1:])
    assert profile.observe(frame).kind == "pending"


def test_moving_background_behind_translucent_buttons_keeps_option_identity(layout):
    path, frame, _ = layout
    profile = Profile.load(path)
    profile.observe(frame)
    original = profile.observe(frame)
    moving = frame.copy()
    for y in (18, 58):
        region = moving[y : y + 24, 50:126]
        background = (region[:, :, 0] == 20) & (np.indices(region.shape[:2])[1] > 36)
        region[background] = 153
    current = profile.observe(moving)
    assert current.kind == "choice" and current.identity == original.identity


@pytest.fixture
def results(layout):
    path, frame, _ = layout
    cfg = json.loads(path.read_text(encoding="utf-8"))
    cfg["results"] = {
        "1": {"image": "north.png", "region": [4, 4, 20, 20]},
        "2": {"image": "south.png", "region": [124, 88, 20, 20]},
    }
    north = np.zeros_like(frame)
    south = np.zeros_like(frame)
    north[7:20, 10:18] = 210
    south[91:99, 126:141] = 190
    assert cv2.imwrite(str(path.parent / "north.png"), north)
    assert cv2.imwrite(str(path.parent / "south.png"), south)
    path.write_text(json.dumps(cfg), encoding="utf-8")
    return path, north, south


def test_no_result_without_independent_visual_evidence(layout):
    path, options, hud = layout
    profile = Profile.load(path)
    assert profile.result(options) is None
    assert profile.result(hud) is None


def test_result_returns_only_one_distinct_observed_id(results, layout):
    path, north, south = results
    _, options, hud = layout
    profile = Profile.load(path)
    assert profile.result(north) == "1"
    assert profile.result(cv2.cvtColor(south, cv2.COLOR_BGR2BGRA)) == "2"
    assert profile.result(options) is None
    assert profile.result(hud) is None
    assert profile.result(north + south) is None
    assert profile.result(north // 32) is None
    assert profile.result(255 - north) is None
    with pytest.raises(ValueError):
        profile.result(north[:40])


@pytest.mark.parametrize(
    "result",
    [
        {"3": {"image": "north.png", "region": [4, 4, 20, 20]}},
        {"1": {"image": "north.png", "region": [40, 4, 20, 20]}},
        {"1": {"image": "choices.png", "region": [32, 22, 14, 16]}},
        {"1": {"image": "hud.png", "region": [6, 88, 18, 18]}},
        {
            "1": {"image": "north.png", "region": [4, 4, 20, 20]},
            "2": {"image": "north.png", "region": [4, 4, 20, 20]},
        },
        {"1": {}},
        [],
    ],
)
def test_rejects_ambiguous_or_invalid_result_templates(results, result):
    path, _, _ = results
    cfg = json.loads(path.read_text(encoding="utf-8"))
    cfg["results"] = result
    path.write_text(json.dumps(cfg), encoding="utf-8")
    with pytest.raises(ValueError):
        Profile.load(path)
