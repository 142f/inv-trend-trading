"""候选比较：无足够折时的封堵路径与结果落盘（此前 10.5% 覆盖）。"""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd

from inv_trend.application.perpetual_audit import 候选比较 as cmp
from inv_trend.application.perpetual_audit.研究协议 import candidates


class FakeRegistry:
    """只实现 run_comparison 用到的三件事。"""

    def __init__(self):
        self.events: list[dict] = []

    def start(self, spec, *, code_hash, data_hash, sample_status, parent=None, kind="RESEARCH"):
        run_id = f"run-{len(self.events)}"
        self.events.append({"event": "START", "run_id": run_id, "sample_status": sample_status})
        return run_id

    def finish(self, run_id, status, **result):
        self.events.append({"event": "FINISH", "run_id": run_id, "status": status, **result})

    def summary(self):
        return {"total_runs": len(self.events) // 2, "statistical_trials": 0}


def _bundle(days: int = 100) -> SimpleNamespace:
    index = pd.date_range("2026-01-01", periods=days, freq="D", tz="UTC")
    series = pd.Series(range(days), index=index, dtype=float)
    return SimpleNamespace(
        daily={"BTC-USDT-SWAP": series, "ETH-USDT-SWAP": series},
        start=index[0],
        end=index[-1],
        specs=[],
        data_hash="data-hash",
        status="CONTAMINATED_TEST",
    )


def test_run_comparison_blocks_every_candidate_without_enough_folds(tmp_path):
    registry = FakeRegistry()
    result = cmp.run_comparison(_bundle(), registry, tmp_path / "out", "code-hash")

    assert result["validation_status"] == "INSUFFICIENT_WARMUP"
    assert result["windows"] == []
    assert len(result["results"]) == len(candidates())
    assert all(row["status"] == "BLOCKED" for row in result["results"])
    assert all(row["reason"] == "INSUFFICIENT_FOLDS" for row in result["results"])
    assert all(row["evidence_level"] == "E0" for row in result["results"])
    assert result["selected_id"] is None and result["selected_trial_rank"] is None
    assert result["test"] is None and result["diagnostics"] == []
    assert result["original_baseline"] == {"status": "BLOCKED"}
    # 每个候选都登记了 START + FINISH(BLOCKED)
    starts = [e for e in registry.events if e["event"] == "START"]
    finishes = [e for e in registry.events if e["event"] == "FINISH"]
    assert len(starts) == len(finishes) == len(candidates())
    assert {e["status"] for e in finishes} == {"BLOCKED"}
    assert result["registry"]["statistical_trials"] == 0


def test_run_comparison_records_ids_deterministically(tmp_path):
    first = cmp.run_comparison(_bundle(), FakeRegistry(), tmp_path / "a", "code-hash")
    second = cmp.run_comparison(_bundle(), FakeRegistry(), tmp_path / "b", "code-hash")
    assert [r["id"] for r in first["results"]] == [r["id"] for r in second["results"]]
    assert all(len(r["id"]) == 16 for r in first["results"])


def test_serialize_result_writes_all_artifacts(tmp_path):
    directory = tmp_path / "run-1"
    equity = pd.Series([100.0, 101.0], index=pd.date_range("2026-01-01", periods=2, freq="D", tz="UTC"))
    result = {
        "equity": equity,
        "trades": [{"pnl": 1.0}],
        "events": [{"notional": 10.0}],
        "signals": [{"id": "s1"}],
        "ambiguities": [],
    }
    cmp._serialize_result(result, directory)
    written = sorted(p.name for p in directory.iterdir())
    assert written == ["信号证据.csv", "执行事件.csv", "权益曲线.csv", "盘内歧义.csv", "逐笔交易.csv"]
    assert "equity" in (directory / "权益曲线.csv").read_text(encoding="utf-8-sig")


def test_serialize_result_is_idempotent_for_existing_directory(tmp_path):
    directory = tmp_path / "run-2"
    directory.mkdir()
    result = {"equity": pd.Series([1.0]), "trades": [], "events": [], "signals": [], "ambiguities": []}
    cmp._serialize_result(result, directory)
    cmp._serialize_result(result, directory)  # 再写一次不应抛错
    assert (directory / "权益曲线.csv").exists()
