"""webapi 测试夹具：一律使用本地快照夹具，不触碰网络与真实数据目录。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

FIXTURE_SNAPSHOT = Path(__file__).resolve().parents[1] / "fixtures" / "snapshot_mini"


@pytest.fixture(scope="session")
def fixture_snapshot() -> Path:
    assert FIXTURE_SNAPSHOT.is_dir(), f"夹具快照缺失: {FIXTURE_SNAPSHOT}"
    return FIXTURE_SNAPSHOT


@pytest.fixture()
def settings(fixture_snapshot: Path):
    from inv_trend.webapi.settings import WebApiSettings

    return WebApiSettings(snapshot_root=fixture_snapshot.parent, snapshot_name=fixture_snapshot.name)


@pytest.fixture()
def client(settings):
    from fastapi.testclient import TestClient

    from inv_trend.webapi.app import create_app

    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture()
def empty_snapshot_dir(tmp_path: Path) -> Path:
    target = tmp_path / "empty"
    target.mkdir()
    return target


@pytest.fixture()
def quote_rows(fixture_snapshot: Path) -> list[dict]:
    return json.loads((fixture_snapshot / "quotes.json").read_text(encoding="utf-8"))["rows"]
