"""Read persisted backtest metrics for the strategy page (ports.BacktestMetricsPort).

Artifacts are the ones application/backtest/single_artifacts.py already writes
(metrics.json under root/strategy_id/).  This module only reads: it never
recomputes a metric and never fills a gap with an estimate, so the page can say
"not wired" instead of drawing an invented curve.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Mapping

from inv_trend.infra.json_io import read_json_object

# Displayed metrics: (key, label, unit). Anything else stays in the artifact.
DISPLAY_METRICS: tuple[tuple[str, str, str], ...] = (
    ("total_return", "累计净收益", "pct"),
    ("annualized_return", "年化净收益", "pct"),
    ("max_drawdown", "最大回撤", "pct"),
    ("sharpe_ratio", "Sharpe", "ratio"),
    ("mar_ratio", "Calmar", "ratio"),
    ("profit_factor", "Profit Factor", "ratio"),
    ("win_rate", "胜率", "pct"),
    ("trade_count", "成交笔数", "count"),
    ("exposure", "平均暴露", "ratio"),
)

_DEFAULT_STRATEGY = "default"


class BacktestMetricsReader:
    """Read metrics.json under a backtest root and normalise it for display."""

    def __init__(self, root: str | Path = "outputs/backtests") -> None:
        self.root = Path(root)

    def artifact_path(self, strategy_id: str = _DEFAULT_STRATEGY) -> Path:
        return self.root / strategy_id / "metrics.json"

    def strategy_metrics(self, strategy_id: str = _DEFAULT_STRATEGY) -> Mapping[str, Any] | None:
        path = self.artifact_path(strategy_id)
        if not path.is_file():
            return None
        payload = read_json_object(path)
        rows = []
        for key, label, unit in DISPLAY_METRICS:
            if key not in payload:
                continue
            value = _number(payload[key])
            if value is None:
                continue
            rows.append({"key": key, "label": label, "unit": unit, "value": value})
        return {
            "strategy_id": strategy_id,
            "source_path": str(path),
            "rows": rows,
            "unavailable": [str(item) for item in payload.get("unavailable") or []],
            "generated_at": payload.get("generated_at") or payload.get("generated_at_utc"),
            "window": payload.get("window") or payload.get("period") or {},
        }


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


__all__ = ["BacktestMetricsReader", "DISPLAY_METRICS"]
