"""窗口纪律的行为锁定测试（为后续合并重复报告函数铺路）。

只覆盖"进入回测引擎之前"的守卫：这些守卫决定了某个窗口能不能被评分，
是研究契约里最容易被重构削弱的部分，且不需要真实行情。
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from inv_trend.application import 多品种验收 as acc

SYMBOL = "BTC-USDT-SWAP"


def _frame(dates) -> pd.DataFrame:
    # 空索引必须保留 UTC 时区，否则 pandas 会退化成 naive dtype，与窗口常量不可比
    index = pd.DatetimeIndex([pd.Timestamp(item, tz="UTC") for item in dates], tz="UTC")
    return pd.DataFrame(
        {"open": np.ones(len(index)), "high": np.ones(len(index)),
         "low": np.ones(len(index)), "close": np.ones(len(index)), "volume": np.ones(len(index))},
        index=index,
    )


def _bundle(frame: pd.DataFrame) -> dict:
    return {"frames": {SYMBOL: frame}, "versions": {}}


def test_next_window_requires_both_endpoints() -> None:
    frame = _frame(["2026-08-01", "2026-08-02"])

    with pytest.raises(ValueError, match="does not contain the locked next window"):
        acc.next_window_report(_bundle(frame))


def test_next_window_rejects_bars_beyond_the_locked_end() -> None:
    dates = [
        acc.NEXT_WINDOW_START.strftime("%Y-%m-%d"),
        acc.NEXT_WINDOW_END.strftime("%Y-%m-%d"),
        (acc.NEXT_WINDOW_END + pd.Timedelta(days=5)).strftime("%Y-%m-%d"),
    ]

    with pytest.raises(ValueError, match="extends past the locked next window"):
        acc.next_window_report(_bundle(_frame(dates)))


def test_later_window_requires_both_endpoints() -> None:
    frame = _frame(["2026-10-01"])

    with pytest.raises(ValueError, match="does not contain the locked later window"):
        acc.later_window_report(_bundle(frame))


def test_later_window_rejects_bars_beyond_the_locked_end() -> None:
    dates = [
        acc.LATER_WINDOW_START.strftime("%Y-%m-%d"),
        acc.LATER_WINDOW_END.strftime("%Y-%m-%d"),
        (acc.LATER_WINDOW_END + pd.Timedelta(days=3)).strftime("%Y-%m-%d"),
    ]

    with pytest.raises(ValueError, match="extends past the locked later window"):
        acc.later_window_report(_bundle(_frame(dates)))


@pytest.mark.parametrize("entry", [acc.study_b_report, acc.study_c_report])
def test_studies_refuse_a_pre_holdout_slice_that_leaks(entry) -> None:
    """研究窗口必须严格早于锁定 holdout；泄漏时立刻拒绝而不是截断后继续。"""

    leaked = _frame([acc.HOLDOUT_START.strftime("%Y-%m-%d")])

    with pytest.raises(ValueError, match="pre-holdout slice is empty or leaked"):
        entry(_bundle(leaked))


@pytest.mark.parametrize("entry", [acc.study_b_report, acc.study_c_report])
def test_studies_refuse_an_empty_pre_holdout_slice(entry) -> None:
    with pytest.raises(ValueError, match="pre-holdout slice is empty or leaked"):
        entry(_bundle(_frame([])))
