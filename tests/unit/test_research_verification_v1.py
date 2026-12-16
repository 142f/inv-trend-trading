"""storage/研究核验_v1：独立证据核对器的不变量（负向用例为主）。

这是"只读核对"模块，最佳测试方式是**构造违反某条不变量的研究库**，断言它报出对应 issue，
而不是构造一个完美合规的巨型研究（那会变成再实现一遍流水线）。
"""

from __future__ import annotations

import json
import zlib
from pathlib import Path

import pytest

from dataclasses import asdict

from inv_trend.core.阶段协议_v1 import canonical, digest
from inv_trend.core.在线策略_v1 import Candidate
from inv_trend.storage.阶段运行_v1 import StageRepository
from inv_trend.storage.研究核验_v1 import verify_study

STUDY = "study-1"
SYMBOL = "AAA"
FAMILY = "turtle"
WINDOW = "W1"
CUTOFF = "2026-01-01T00:00:00+00:00"
TEST_START = "2026-02-01T00:00:00+00:00"
TEST_END = "2026-03-01T00:00:00+00:00"
HOLDOUT = "2026-12-01T00:00:00+00:00"


def _protocol() -> dict:
    return {
        "windows": [{"id": WINDOW}],
        "symbols": [SYMBOL],
        "holdout_start": HOLDOUT,
        "dataset_version": "dsv-1",
        "code_version": "cv-1",
        "execution": {"initial_cash": 100_000.0},
    }


def _repository(tmp_path: Path) -> tuple[StageRepository, dict]:
    repository = StageRepository(tmp_path, create=True)
    protocol = _protocol()
    with repository.store.connect() as db:
        db.execute(
            "INSERT INTO stage_studies_v1 VALUES(?,?,?,?,?,?,?,0)",
            (STUDY, canonical(protocol).decode(), digest(protocol), "dsv-1", "cv-1",
             "2026-01-01T00:00:00+00:00", "FROZEN"),
        )
    return repository, protocol


def _selection() -> dict:
    candidate = Candidate(family="breakout", lookback=20)
    return {"parameters": asdict(candidate), "candidate_id": candidate.id}


def _insert_lock(db, *, hash_ok: bool = True, committed_at: str = "2026-02-01T00:00:00+00:00") -> dict:
    selection = _selection()
    window = {"id": WINDOW, "cutoff": CUTOFF, "start": TEST_START, "end": TEST_END}
    lock_hash = digest({"window": window, "selection": selection, "symbol": SYMBOL, "family": FAMILY})
    db.execute(
        "INSERT INTO stage_locks_v1 VALUES(?,?,?,?,?,?,?,?,?,?)",
        (STUDY, SYMBOL, FAMILY, WINDOW, CUTOFF, TEST_START, TEST_END,
         json.dumps(selection), lock_hash if hash_ok else "deadbeef", committed_at),
    )
    return {"window": window, "selection": selection, "hash": lock_hash}


def test_unknown_study_raises_key_error(tmp_path: Path) -> None:
    repository, _ = _repository(tmp_path)

    with pytest.raises(KeyError):
        verify_study(tmp_path, "nope")


def test_incomplete_study_reports_every_missing_block(tmp_path: Path) -> None:
    repository, _ = _repository(tmp_path)

    report = verify_study(tmp_path, STUDY)

    assert report["ok"] is False
    issues = report["issues"]
    assert "study not COMPLETE" in issues
    assert "candidate grid incomplete" in issues
    assert "training fold count incomplete" in issues
    assert "parameter locks incomplete" in issues
    assert "OOS/stress/baseline window count incomplete" in issues
    assert report["checked"]["candidates"] == 0
    assert report["checked"]["locks"] == 0


def test_protocol_hash_tampering_is_detected(tmp_path: Path) -> None:
    repository, protocol = _repository(tmp_path)
    with repository.store.connect() as db:
        db.execute("UPDATE stage_studies_v1 SET protocol_hash=? WHERE study_id=?", ("tampered", STUDY))

    report = verify_study(tmp_path, STUDY)

    assert "protocol hash mismatch" in report["issues"]


def test_lock_hash_and_missing_stream_are_detected(tmp_path: Path) -> None:
    repository, _ = _repository(tmp_path)
    with repository.store.connect() as db:
        _insert_lock(db, hash_ok=False)

    report = verify_study(tmp_path, STUDY)

    assert "parameter lock hash mismatch" in report["issues"]
    assert "missing/duplicate current-window stream" in report["issues"]


def test_holdout_and_future_row_queries_are_detected(tmp_path: Path) -> None:
    repository, _ = _repository(tmp_path)
    inside = {"kind": "STREAM", "symbol": SYMBOL, "start": TEST_START, "end_exclusive": TEST_END,
              "max_available_at": TEST_END, "requested_at": "2026-02-01T00:00:00+00:00"}
    beyond = {"kind": "STREAM", "symbol": SYMBOL, "start": TEST_START, "end_exclusive": "2027-01-01T00:00:00+00:00",
              "max_available_at": None, "requested_at": "2026-02-01T00:00:00+00:00"}
    with repository.store.connect() as db:
        db.execute("INSERT INTO stage_queries_v1 VALUES(?,?,?)", (STUDY, 0, json.dumps(inside)))
        db.execute("INSERT INTO stage_queries_v1 VALUES(?,?,?)", (STUDY, 1, json.dumps(beyond)))

    report = verify_study(tmp_path, STUDY)

    assert "holdout query detected" in report["issues"]
    assert "future row consumed" in report["issues"]


def test_stream_must_open_after_the_lock_commits(tmp_path: Path) -> None:
    repository, _ = _repository(tmp_path)
    with repository.store.connect() as db:
        _insert_lock(db, committed_at="2026-02-05T00:00:00+00:00")
        db.execute(
            "INSERT INTO stage_queries_v1 VALUES(?,?,?)",
            (STUDY, 0, json.dumps({"kind": "STREAM", "symbol": SYMBOL, "start": TEST_START,
                                   "end_exclusive": TEST_END, "max_available_at": None,
                                   "requested_at": "2026-02-01T00:00:00+00:00"})),
        )

    report = verify_study(tmp_path, STUDY)

    assert "market cursor opened before parameter lock committed" in report["issues"]


def test_training_that_consumed_out_of_sample_data_is_detected(tmp_path: Path) -> None:
    repository, _ = _repository(tmp_path)
    with repository.store.connect() as db:
        _insert_lock(db)
        db.execute(
            "INSERT INTO stage_candidates_v1 VALUES(?,?,?,?)",
            (STUDY, "cand-1", FAMILY, json.dumps(asdict(Candidate(family="breakout", lookback=20)))),
        )
        db.execute(
            "INSERT INTO stage_trials_v1 VALUES(?,?,?,?,?,?,?,?,?,?)",
            (STUDY, SYMBOL, WINDOW, "cand-1", 0, "2025-01-01T00:00:00+00:00",
             "2026-06-01T00:00:00+00:00", "{}", 0.0, 1),
        )

    report = verify_study(tmp_path, STUDY)

    assert "training consumed OOS data" in report["issues"]


def test_signal_evidence_must_match_its_locks_and_bar(tmp_path: Path) -> None:
    repository, _ = _repository(tmp_path)
    with repository.store.connect() as db:
        _insert_lock(db)
        payload = {"features": {"bar": {"available_at": TEST_START, "symbol": SYMBOL, "close": 10.0}},
                   "ok": True}
        db.execute(
            "INSERT INTO stage_decisions_v1 VALUES(?,?,?,?,?,?,?,?)",
            (STUDY, SYMBOL, FAMILY, WINDOW, TEST_START, "wrong-candidate",
             "nothash", zlib.compress(json.dumps(payload).encode("utf-8"))),
        )

    report = verify_study(tmp_path, STUDY)

    assert "signal evidence hash mismatch" in report["issues"]


def test_review_content_hash_is_verified(tmp_path: Path) -> None:
    repository, _ = _repository(tmp_path)
    with repository.store.connect() as db:
        db.execute(
            "INSERT INTO stage_reviews_v1 VALUES(?,?,?,?,?)",
            (STUDY, "r1", json.dumps({"verdict": "PASS"}), "badhash", "2026-02-01T00:00:00+00:00"),
        )

    report = verify_study(tmp_path, STUDY)

    assert "review hash mismatch" in report["issues"]


def test_curve_ledger_must_reconcile_to_cash_and_marked_position(tmp_path: Path) -> None:
    repository, _ = _repository(tmp_path)
    with repository.store.connect() as db:
        _insert_lock(db)
        db.execute(
            "INSERT INTO stage_curves_v1 VALUES(?,?,?,?,?,?,?,?,?,?)",
            (STUDY, SYMBOL, FAMILY, "oos", TEST_START, 1.0, 1.0, 0.0, 0.0, 0.0),
        )

    report = verify_study(tmp_path, STUDY)

    assert "missing decision/price evidence" in report["issues"]
