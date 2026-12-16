"""策略页"历史表现"：端口 + 读取适配器 + 页面两态（有制品/无制品）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from inv_trend.adapters.multi_asset.backtest.metrics_reader import (
    DISPLAY_METRICS,
    BacktestMetricsReader,
)
from inv_trend.observability.静态展示.策略详情 import render_strategy_page
from inv_trend.ports.daily import BacktestMetricsPort


def _write_metrics(root: Path, strategy: str = "default", payload: dict | None = None) -> Path:
    target = root / strategy
    target.mkdir(parents=True, exist_ok=True)
    path = target / "metrics.json"
    path.write_text(
        json.dumps(
            payload
            if payload is not None
            else {
                "total_return": 0.21,
                "annualized_return": 0.11,
                "max_drawdown": -0.18,
                "sharpe_ratio": 1.1,
                "profit_factor": 1.4,
                "trade_count": 295,
                "win_rate": "bad",           # 非数字：必须被丢弃而不是显示 0
                "unavailable": ["sortino_ratio"],
                "window": {"start": "2021-01-01", "end": "2026-11-11"},
            }
        ),
        encoding="utf-8",
    )
    return path


def test_reader_satisfies_the_port_and_returns_none_without_an_artifact(tmp_path: Path) -> None:
    reader = BacktestMetricsReader(tmp_path)

    assert isinstance(reader, BacktestMetricsPort)
    assert reader.strategy_metrics() is None


def test_reader_normalises_only_numeric_display_metrics(tmp_path: Path) -> None:
    path = _write_metrics(tmp_path)

    metrics = BacktestMetricsReader(tmp_path).strategy_metrics()

    assert metrics is not None
    keys = [row["key"] for row in metrics["rows"]]
    assert "total_return" in keys
    assert "win_rate" not in keys, "非数字指标必须被丢弃，不能显示成 0"
    assert metrics["unavailable"] == ["sortino_ratio"]
    assert metrics["window"]["end"] == "2026-11-11"
    assert metrics["source_path"] == str(path)
    assert set(keys) <= {key for key, _, _ in DISPLAY_METRICS}


def test_reader_respects_the_strategy_directory(tmp_path: Path) -> None:
    _write_metrics(tmp_path, "ema-20", {"total_return": 0.05})

    assert BacktestMetricsReader(tmp_path).strategy_metrics("ema-20")["rows"][0]["value"] == 0.05
    assert BacktestMetricsReader(tmp_path).strategy_metrics("other") is None


def test_reader_rejects_a_corrupt_artifact_instead_of_guessing(tmp_path: Path) -> None:
    target = tmp_path / "default"
    target.mkdir(parents=True)
    (target / "metrics.json").write_text("{not json", encoding="utf-8")

    with pytest.raises(ValueError):
        BacktestMetricsReader(tmp_path).strategy_metrics()


# 页面免责声明里也含"未接入"字样，故用小节专属文案区分两态。
_UNWIRED_MARKER = "本快照不含净值序列"


def test_page_keeps_the_unwired_note_when_no_artifact_exists() -> None:
    html = render_strategy_page({}, None, {})

    assert _UNWIRED_MARKER in html
    assert "metrics.json" not in html


def test_page_renders_the_metric_table_and_source_when_artifacts_exist(tmp_path: Path) -> None:
    _write_metrics(tmp_path)
    metrics = BacktestMetricsReader(tmp_path).strategy_metrics()

    html = render_strategy_page({}, None, {}, backtest_metrics=metrics)

    assert _UNWIRED_MARKER not in html
    assert "累计净收益" in html
    assert "21%" in html
    assert "metrics.json" in html
    assert "sortino_ratio" in html  # 缺失指标要显式列出
