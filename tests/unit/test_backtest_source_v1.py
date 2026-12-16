"""application/backtest/source：把一次日运行目录解析成回测输入（含身份/哈希校验）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from inv_trend.application.backtest.models import BacktestPlan
from inv_trend.application.backtest.source import (
    _formal_signals,
    _read_json,
    _read_optional,
    load_source_bundle,
)

REPO = Path(__file__).resolve().parents[2]
STRATEGY_YAML = REPO / "src" / "inv_trend" / "config" / "strategy.yaml"
HASH = "a" * 64


def _payload(**overrides) -> dict:
    base = {
        "symbol": "AAA",
        "timeframe": "D1",
        "instrument_id": "AAA",
        "dataset_version": "dsv-1",
        "result_hash": HASH,
    }
    base.update(overrides)
    return base


def _run_dir(tmp_path: Path, *, data=None, screening=None, decision=None) -> Path:
    canonical = tmp_path / "run" / "AAA" / "01_canonical"
    canonical.mkdir(parents=True)
    (canonical / "data_update_result.json").write_text(json.dumps(data or _payload()), encoding="utf-8")
    (canonical / "strategy_screening_result.json").write_text(
        json.dumps(screening if screening is not None else _payload()), encoding="utf-8")
    (canonical / "trend_decision_result.json").write_text(
        json.dumps(decision if decision is not None else _payload()), encoding="utf-8")
    return tmp_path / "run"


def _plan() -> BacktestPlan:
    return BacktestPlan(symbols=("AAA",), strategy_config_path=str(STRATEGY_YAML))


def test_missing_run_directory_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="source run directory is missing"):
        load_source_bundle(tmp_path / "nope", _plan())


def test_missing_canonical_directory_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "run").mkdir()

    with pytest.raises(FileNotFoundError, match="no canonical directory"):
        load_source_bundle(tmp_path / "run", _plan())


def test_bundle_collects_hashes_and_strategy_versions(tmp_path: Path) -> None:
    run = _run_dir(tmp_path)

    bundle = load_source_bundle(run, _plan())

    assert bundle.source_run_id == "run"
    assert len(bundle.instruments) == 1
    instrument = bundle.instruments[0]
    assert instrument.symbol == "AAA"
    assert instrument.dataset_version == "dsv-1"
    assert instrument.data_result_hash == HASH
    assert bundle.strategy_version
    assert bundle.code_version


def test_result_hash_must_be_a_full_sha256(tmp_path: Path) -> None:
    run = _run_dir(tmp_path, data=_payload(result_hash="short"))

    with pytest.raises(ValueError, match="result hash is invalid"):
        load_source_bundle(run, _plan())


def test_symbol_identity_mismatch_is_rejected(tmp_path: Path) -> None:
    run = _run_dir(tmp_path, screening=_payload(symbol="BBB"))

    with pytest.raises(ValueError, match="identity mismatch"):
        load_source_bundle(run, _plan())


def test_non_d1_timeframe_is_rejected(tmp_path: Path) -> None:
    run = _run_dir(tmp_path, decision=_payload(timeframe="H4"))

    with pytest.raises(ValueError, match="requires D1 input"):
        load_source_bundle(run, _plan())


def test_missing_dataset_version_is_rejected(tmp_path: Path) -> None:
    run = _run_dir(tmp_path, data=_payload(dataset_version=""))

    with pytest.raises(ValueError, match="no dataset_version"):
        load_source_bundle(run, _plan())


def test_formal_signals_merge_every_evidence_source() -> None:
    screening = {
        "raw_events": [{"id": 1}, "ignored"],
        "turtle_breakouts": [{"id": 2}],
    }
    decision = {"commit_projection": {"formal_signal_events": [{"id": 3}, None]}}

    rows = _formal_signals(screening, decision)

    assert [row["id"] for row in rows] == [1, 2, 3]


def test_read_helpers_keep_their_error_contract(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"a": 1}), encoding="utf-8")
    broken = tmp_path / "broken.json"
    broken.write_text("[1, 2]", encoding="utf-8")

    assert _read_json(good) == {"a": 1}
    assert _read_optional(tmp_path / "absent.json") is None
    with pytest.raises(FileNotFoundError, match="required source artifact is missing"):
        _read_json(tmp_path / "absent.json")
    with pytest.raises(ValueError, match="must contain a JSON object"):
        _read_json(broken)
