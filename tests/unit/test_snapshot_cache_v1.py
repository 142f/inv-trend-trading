"""data/snapshot：缓存读写与"本地优先"取数契约（全部离线）。"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from inv_trend.data import snapshot


def _frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "timestamp": pd.to_datetime(["2026-11-18", "2026-11-19"], utc=True),
            "open": [1.0, 1.5],
            "high": [2.0, 2.5],
            "low": [0.5, 1.0],
            "close": [1.2, 1.8],
            "volume": [10.0, 20.0],
        }
    )


def test_frame_payload_is_canonical_json_records() -> None:
    payload = snapshot.frame_payload(_frame())

    assert payload.startswith("[")
    assert "2026-11-18T00:00:00+00:00" in payload


def test_frame_digest_is_stable_for_the_same_rows() -> None:
    assert snapshot.frame_digest(_frame()) == snapshot.frame_digest(_frame())
    changed = _frame().assign(close=[9.0, 9.0])
    assert snapshot.frame_digest(changed) != snapshot.frame_digest(_frame())


def test_cache_path_uses_new_york_trading_day(tmp_path: Path) -> None:
    cutoff = datetime(2026, 11, 20, 2, 0, tzinfo=timezone.utc)  # 纽约仍是 11-19

    path = snapshot.cache_path(tmp_path, cutoff, "AAA")

    assert path.parent.name == "2026-11-19"
    assert path.name == "AAA.json"


def test_cache_round_trip_returns_the_same_rows_and_digest(tmp_path: Path) -> None:
    path = tmp_path / "AAA.json"
    digest = snapshot.write_cache(path, _frame())

    frame, read_digest = snapshot.read_cache(path)

    assert read_digest == digest
    assert list(frame["close"]) == [1.2, 1.8]
    assert str(frame["timestamp"].dtype).startswith("datetime64")
    assert frame["timestamp"].dt.tz is not None


def test_load_verified_rejects_missing_or_failing_service() -> None:
    start = datetime(2026, 11, 1, tzinfo=timezone.utc)
    end = datetime(2026, 11, 20, tzinfo=timezone.utc)

    assert snapshot.load_verified(None, "AAA", start, end) is None

    class Boom:
        def load_bars(self, *args, **kwargs):
            raise RuntimeError("db down")

    assert snapshot.load_verified(Boom(), "AAA", start, end) is None

    class Empty:
        def load_bars(self, *args, **kwargs):
            return pd.DataFrame()

    assert snapshot.load_verified(Empty(), "AAA", start, end) is None


def test_load_verified_passes_the_contract_flags() -> None:
    captured = {}

    class Service:
        def load_bars(self, symbol, timeframe, start, end, **kwargs):
            captured.update(kwargs, symbol=symbol, timeframe=timeframe)
            return _frame()

    frame = snapshot.load_verified(
        Service(), "AAA", datetime(2026, 11, 1, tzinfo=timezone.utc), datetime(2026, 11, 20, tzinfo=timezone.utc)
    )

    assert frame is not None and len(frame) == 2
    assert captured["adjusted"] is False
    assert captured["allow_research"] is True
    assert captured["completed_only"] is True
    assert captured["timeframe"] == "D1"


def test_resolve_snapshot_bars_prefers_local_then_cache(tmp_path: Path) -> None:
    start = datetime(2026, 11, 1, tzinfo=timezone.utc)
    end = datetime(2026, 11, 20, tzinfo=timezone.utc)

    class Instrument:
        symbol = "AAA"
        instrument_id = "AAA"
        market = "US"
        data_source = "yahoo"
        timeframes = ("D1",)
        adjustment = "none"

    class Service:
        def load_bars(self, *args, **kwargs):
            return _frame()

    local = snapshot.resolve_snapshot_bars(
        symbol="AAA", instrument=Instrument(), service=Service(), provider=None,
        start=start, end=end, cache_root=tmp_path,
    )
    assert local.source == "local"

    cached_path = snapshot.cache_path(tmp_path, end, "AAA")
    snapshot.write_cache(cached_path, _frame())
    cached = snapshot.resolve_snapshot_bars(
        symbol="AAA", instrument=Instrument(), service=None, provider=None,
        start=start, end=end, cache_root=tmp_path,
    )
    assert cached.source == "yahoo_cache"
    assert len(cached.frame) == 2
