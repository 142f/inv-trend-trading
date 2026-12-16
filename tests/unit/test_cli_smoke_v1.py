"""CLI 冒烟：只验证参数解析与校验分支，不触达数据与网络。

CLI 覆盖率此前只有 42%，主要因为入口靠子进程间接触达（coverage 不计）。
这里在**同进程**内跑 --help 与非法参数路径，覆盖 argparse 装配与前置校验，
不产生任何落盘或网络副作用。
"""

from __future__ import annotations

import sys
from typing import Callable

import pytest

from inv_trend.cli import alert as alert_cli
from inv_trend.cli import backtest as backtest_cli
from inv_trend.cli import daily as daily_cli
from inv_trend.cli import data as data_cli
from inv_trend.cli import detect as detect_cli
from inv_trend.cli import market_data as market_data_cli
from inv_trend.cli import 分阶段研究_v1 as stage_research_cli
from inv_trend.cli import 存储治理_v1 as storage_cli
from inv_trend.cli import 监控运行 as monitoring_cli
from inv_trend.cli import 静态展示 as static_pages_cli


ARGV_STYLE: tuple[tuple[str, Callable[..., object]], ...] = (
    ("backtest", backtest_cli.main),
    ("daily", daily_cli.main),
    ("分阶段研究_v1", stage_research_cli.main),
    ("存储治理_v1", storage_cli.main),
    ("监控运行", monitoring_cli.main),
    ("静态展示", static_pages_cli.main),
)

SYS_ARGV_STYLE: tuple[tuple[str, Callable[..., object]], ...] = (
    ("alert", alert_cli.main),
    ("data", data_cli.main),
    ("detect", detect_cli.main),
    ("market_data", market_data_cli.main),
)


@pytest.mark.parametrize(("name", "entry"), ARGV_STYLE)
def test_argv_style_entries_print_help_and_exit_zero(
    name: str, entry: Callable[..., object], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        entry(["--help"])

    assert excinfo.value.code == 0
    assert capsys.readouterr().out.strip(), f"{name} --help produced no output"


@pytest.mark.parametrize(("name", "entry"), SYS_ARGV_STYLE)
def test_sys_argv_style_entries_print_help_and_exit_zero(
    name: str,
    entry: Callable[..., object],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "argv", ["prog", "--help"])

    with pytest.raises(SystemExit) as excinfo:
        entry()

    assert excinfo.value.code == 0
    assert capsys.readouterr().out.strip(), f"{name} --help produced no output"


def test_alert_rejects_out_of_range_interval(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["prog", "--interval-seconds", "5"])

    with pytest.raises(SystemExit) as excinfo:
        alert_cli.main()

    assert excinfo.value.code == 2
    assert "at least 60" in capsys.readouterr().err


def test_alert_rejects_inconsistent_universe_flags(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["prog", "--refresh-before-scan"])

    with pytest.raises(SystemExit) as excinfo:
        alert_cli.main()

    assert excinfo.value.code == 2
    assert "requires --universe" in capsys.readouterr().err


def test_data_requires_a_subcommand(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["prog"])

    with pytest.raises(SystemExit) as excinfo:
        data_cli.main()

    assert excinfo.value.code == 2
    assert "required" in capsys.readouterr().err
