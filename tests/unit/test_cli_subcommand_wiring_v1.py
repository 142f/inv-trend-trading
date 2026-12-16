"""CLI market_data / alert 的子命令装配分支：每个子命令跑 --help（不触达数据）。"""

from __future__ import annotations

import sys

import pytest

from inv_trend.cli import alert as alert_cli
from inv_trend.cli import market_data as market_data_cli

SUBCOMMANDS = (
    "download",
    "update",
    "update-gaps",
    "reprocess",
    "update-batch",
    "status",
    "coverage",
    "versions",
    "validate",
    "verify",
    "doctor",
    "audit",
    "missing",
    "rollback",
    "repair-current",
    "review",
    "migrate-legacy",
    "holdings",
    "refresh-official-holdings",
    "qqq-holdings",
    "sync-universe",
)


@pytest.mark.parametrize("name", SUBCOMMANDS)
def test_every_subcommand_exposes_help(
    name: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """market_data.main() 读 sys.argv，因此这里按真实调用方式注入。"""

    monkeypatch.setattr(sys, "argv", ["prog", name, "--help"])

    with pytest.raises(SystemExit) as excinfo:
        market_data_cli.main()

    assert excinfo.value.code == 0
    assert name in capsys.readouterr().out


def test_alert_rejects_non_positive_max_cycles(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["prog", "--max-cycles", "0"])

    with pytest.raises(SystemExit) as excinfo:
        alert_cli.main()

    assert excinfo.value.code == 2
    assert "must be positive" in capsys.readouterr().err


def test_alert_rejects_refresh_official_holdings_without_universe(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["prog", "--refresh-official-holdings"])

    with pytest.raises(SystemExit) as excinfo:
        alert_cli.main()

    assert excinfo.value.code == 2
    assert "requires --universe" in capsys.readouterr().err
