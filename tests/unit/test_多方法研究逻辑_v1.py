"""多方法研究：版本指纹/窗口表/候选挑选/训练窗守卫（此前 31.7% 覆盖）。"""

from __future__ import annotations

import pytest

from inv_trend.application import 多方法研究_v1 as mm


def test_code_hash_is_deterministic_sha256():
    first = mm.code_hash()
    assert first == mm.code_hash()
    assert len(first) == 64 and all(c in "0123456789abcdef" for c in first)


def test_calendar_windows_are_half_year_blocks():
    windows = mm._calendar_windows()
    assert [w["id"] for w in windows] == [f"窗口{i:02d}" for i in range(1, 11)]
    first = windows[0]
    assert first["start"] == "2020-01-01T00:00:00+00:00"
    assert first["end"] == "2020-07-01T00:00:00+00:00"
    second = windows[1]
    assert second["start"] == "2020-07-01T00:00:00+00:00"
    assert second["end"] == "2021-01-01T00:00:00+00:00"
    # 每个窗口首尾相接、不重叠
    for earlier, later in zip(windows, windows[1:]):
        assert earlier["end"] == later["start"]


def test_pick_falls_back_to_cash_when_no_candidate_is_eligible():
    chosen, record = mm.pick([{"family": "trend", "eligible": False, "score": 1.0,
                               "candidate_id": "a"}], "trend", [])
    assert isinstance(chosen, mm.Candidate)
    assert chosen.family == "cash" and chosen.id.startswith("cash-")
    assert record == {"candidate_id": "cash", "reason": "all training gates failed"}


def test_pick_takes_the_highest_score_and_breaks_ties_by_id():
    slow = mm.Candidate("momentum", 80)
    fast = mm.Candidate("momentum", 20)
    candidates = [slow, fast]
    ranking = [
        {"family": "momentum", "eligible": True, "score": 0.5, "candidate_id": slow.id},
        {"family": "momentum", "eligible": True, "score": 0.9, "candidate_id": fast.id},
        {"family": "reversion", "eligible": True, "score": 2.0, "candidate_id": slow.id},
    ]
    chosen, record = mm.pick(ranking, "momentum", candidates)
    assert chosen.id == fast.id and record["candidate_id"] == fast.id

    tied = [
        {"family": "momentum", "eligible": True, "score": 0.9, "candidate_id": slow.id},
        {"family": "momentum", "eligible": True, "score": 0.9, "candidate_id": fast.id},
    ]
    chosen, record = mm.pick(tied, "momentum", candidates)
    assert chosen.id == min(slow.id, fast.id)          # 平分按 candidate_id 升序


def test_train_grid_refuses_a_too_short_history():
    with pytest.raises(ValueError, match="insufficient historical training window"):
        mm.train_grid((), [], execution=None, warmup=126, folds=3)


def test_publish_refuses_an_empty_oos_window():
    runtime = mm.WindowRuntime.__new__(mm.WindowRuntime)
    runtime.snapshots = []
    with pytest.raises(ValueError, match="empty OOS window"):
        runtime.publish(repository=None, study="s", symbol="A", family="f",
                        window={"id": "w"}, scenario="base")
