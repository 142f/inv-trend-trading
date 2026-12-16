"""CLI 校验分支补充：不改生产代码，只把 parser 的拒绝路径跑出来。"""

from __future__ import annotations

import sys

import pytest

from inv_trend.cli import 存储治理_v1 as storage_cli
from inv_trend.cli import 分阶段研究_v1 as stage_cli
from inv_trend.cli import 静态展示 as static_cli
from inv_trend.cli import 监控运行 as monitoring_cli


def _run(entry, argv: list[str]) -> tuple[int, str]:
    with pytest.raises(SystemExit) as excinfo:
        entry(argv)
    return int(excinfo.value.code or 0), ""


def test_monitoring_requires_a_subcommand(capsys: pytest.CaptureFixture[str]) -> None:
    code, _ = _run(monitoring_cli.main, [])
    assert code == 2
    assert "required" in capsys.readouterr().err


def test_static_pages_export_requires_output() -> None:
    code, _ = _run(static_cli.main, ["export"])
    assert code == 2


def test_static_pages_rejects_unknown_page(capsys: pytest.CaptureFixture[str]) -> None:
    code, _ = _run(static_cli.main, ["export", "--output", "x.html", "--page", "nope"])
    assert code == 2
    assert "invalid choice" in capsys.readouterr().err


def test_stage_research_requires_study_id() -> None:
    code, _ = _run(stage_cli.main, ["study"])
    assert code == 2


def test_stage_research_rejects_unknown_stage(capsys: pytest.CaptureFixture[str]) -> None:
    code, _ = _run(stage_cli.main, ["stage", "--stage", "nope"])
    assert code == 2
    assert "invalid choice" in capsys.readouterr().err


def test_storage_governance_backup_requires_destination(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["prog", "backup"])

    with pytest.raises(SystemExit) as excinfo:
        storage_cli.main()

    assert excinfo.value.code == 2
    assert "requires --destination" in capsys.readouterr().err
