"""快照仓储单测：缓存、缺失语义、路径安全。"""

from __future__ import annotations

from pathlib import Path

import pytest

from inv_trend.webapi.snapshot import SnapshotMissing, SnapshotStore


def test_reads_fixture_meta(fixture_snapshot: Path) -> None:
    store = SnapshotStore(fixture_snapshot)
    assert store.meta()["schema_version"] == 1
    assert store.exists() is True


def test_second_read_hits_cache(fixture_snapshot: Path) -> None:
    store = SnapshotStore(fixture_snapshot)
    first = store.quotes()
    second = store.quotes()
    assert first is second  # mtime 未变 → 返回同一对象


def test_missing_file_raises(fixture_snapshot: Path) -> None:
    store = SnapshotStore(fixture_snapshot)
    with pytest.raises(SnapshotMissing):
        store.kline("US", "NOT_A_SYMBOL")


def test_missing_root_reports_not_exists(tmp_path: Path) -> None:
    store = SnapshotStore(tmp_path / "nope")
    assert store.exists() is False


@pytest.mark.parametrize("market,symbol", [("../US", "AAPL"), ("US", "../../etc/passwd"), ("US", "AAPL/../AAPL")])
def test_path_traversal_rejected(fixture_snapshot: Path, market: str, symbol: str) -> None:
    store = SnapshotStore(fixture_snapshot)
    with pytest.raises(SnapshotMissing):
        store.kline(market, symbol)


def test_indices_missing_file_is_empty(fixture_snapshot: Path) -> None:
    store = SnapshotStore(fixture_snapshot)
    assert isinstance(store.indices(), list)
