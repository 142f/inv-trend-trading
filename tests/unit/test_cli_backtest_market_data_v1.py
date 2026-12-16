"""CLI 参数分支补充（backtest / market_data）：只跑拒绝路径，不触达数据与网络。"""

from __future__ import annotations

import sys

import pytest

from inv_trend.cli import backtest as backtest_cli
from inv_trend.cli import market_data as market_data_cli


def _run(entry, argv: list[str]) -> int:
    with pytest.raises(SystemExit) as excinfo:
        entry(argv)
    return int(excinfo.value.code or 0)


def test_backtest_requires_a_subcommand(capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(backtest_cli.main, []) == 2
    assert "required" in capsys.readouterr().err


def test_backtest_validate_plan_requires_plan_argument(capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(backtest_cli.main, ["validate-plan"]) == 2
    assert "--plan" in capsys.readouterr().err


def test_backtest_run_requires_source_run(capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(backtest_cli.main, ["run", "--plan", "p.yaml"]) == 2
    assert "--source-run" in capsys.readouterr().err


def test_backtest_rejects_an_unsafe_run_id(capsys: pytest.CaptureFixture[str]) -> None:
    code = _run(backtest_cli.main, ["run", "--source-run", "s", "--plan", "p.yaml", "--run-id", "../escape"])

    assert code == 2
    assert "run-id" in capsys.readouterr().err.lower()


def test_backtest_report_requires_result(capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(backtest_cli.main, ["report"]) == 2
    assert "--result" in capsys.readouterr().err


def _run_sys_argv(entry, argv: list[str], monkeypatch: pytest.MonkeyPatch) -> int:
    """market_data.main() 读 sys.argv，不吃 argv 参数。"""

    monkeypatch.setattr(sys, "argv", ["prog", *argv])
    with pytest.raises(SystemExit) as excinfo:
        entry()
    return int(excinfo.value.code or 0)


def test_market_data_requires_a_subcommand(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run_sys_argv(market_data_cli.main, [], monkeypatch) == 2
    assert "required" in capsys.readouterr().err


def test_market_data_download_rejects_unknown_timeframe(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code = _run_sys_argv(
        market_data_cli.main,
        ["download", "--symbol", "AAA", "--timeframe", "M7", "--start", "2024-01-01"],
        monkeypatch,
    )

    assert code == 2
    assert "invalid choice" in capsys.readouterr().err


def test_market_data_download_requires_start(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run_sys_argv(market_data_cli.main, ["download", "--symbol", "AAA", "--timeframe", "D1"], monkeypatch) == 2
    assert "--start" in capsys.readouterr().err
