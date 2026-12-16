"""Sector/index reuse the stock judgement path verbatim (Round 2)."""

from __future__ import annotations

import inspect

import pandas as pd

from inv_trend.adapters.detector.indicators.daily_strategy_checks import (
    analyze_prepared_strategy_checks,
    prepare_daily_strategy_checks,
)
from inv_trend.application.strategy_config import DailyChecksConfig
from inv_trend.core.strategy.daily.strategy_checks import daily_strategy_feature_request


def _bars(seed: int, sessions: int = 420) -> pd.DataFrame:
    """Deterministic synthetic series; the same input must yield the same output."""

    index = pd.date_range("2023-01-02", periods=sessions, freq="D", tz="UTC")
    step = 0.4 if seed % 2 == 0 else 0.3
    closes = [100.0 + step * value + (value % 7) * 0.05 for value in range(sessions)]
    values = pd.Series(closes, index=index, dtype=float)
    return pd.DataFrame(
        {
            "open": values.shift(1).fillna(values.iloc[0]),
            "high": values + 1.2,
            "low": values - 1.1,
            "close": values,
            "volume": 1_000_000.0 + pd.Series(range(sessions), index=index, dtype=float) * 10.0,
        },
        index=index,
    )


def _shape(value, depth: int = 0):
    if isinstance(value, dict):
        return {key: _shape(item, depth + 1) for key, item in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [ _shape(item, depth + 1) for item in value ]
    return type(value).__name__


def test_strategy_checks_signature_has_no_instrument_specific_input():
    params = inspect.signature(prepare_daily_strategy_checks).parameters
    assert set(params) == {"bars", "config", "session_anchor", "prepared_base"}
    assert "role" not in params and "instrument" not in params


def test_feature_contract_is_shared_across_stock_sector_and_index():
    config = DailyChecksConfig()
    request = daily_strategy_feature_request(config)
    columns = set(request.required_columns())
    for expected in ("atr", "dif", "dea", "adx", "plus_di", "minus_di"):
        assert expected in columns
    # No per-scope branch may exist in the feature contract itself.
    assert not any("sector" in column or "index" in column for column in columns)


def test_sector_and_index_rows_produce_the_same_schema_as_stocks():
    config = DailyChecksConfig()
    outputs = []
    for seed in (11, 12, 13):
        bars = _bars(seed)
        prepared = prepare_daily_strategy_checks(
            bars, config, session_anchor=bars.index[0]
        )
        outputs.append(analyze_prepared_strategy_checks(prepared))
    assert _shape(outputs[0]) == _shape(outputs[1]) == _shape(outputs[2])
    for output in outputs:
        assert output["rating"]["grade"] in {"A", "B", "C", "CONFLICT", "NONE"}
        assert 0.0 <= output["rating"]["score"] <= 11.0
        assert set(output) >= {
            "sma_alignment", "ema_trend", "macd", "macd_summary",
            "trend_quality", "volatility", "volume", "rating", "signals",
        }


def test_identical_bars_produce_identical_judgement_regardless_of_scope():
    config = DailyChecksConfig()
    bars = _bars(21)
    first = analyze_prepared_strategy_checks(
        prepare_daily_strategy_checks(bars, config, session_anchor=bars.index[0])
    )
    second = analyze_prepared_strategy_checks(
        prepare_daily_strategy_checks(bars.copy(), config, session_anchor=bars.index[0])
    )
    assert first["rating"] == second["rating"]
    assert first["volatility"] == second["volatility"]
    assert first["volume"] == second["volume"]
