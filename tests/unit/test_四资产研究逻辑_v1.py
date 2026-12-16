"""四资产研究：版本指纹/窗口/训练打分/压力变形/被动词典/hard gate（此前 0% 覆盖）。"""

from __future__ import annotations

import pytest

from inv_trend.application import 四资产研究_v1 as fx
from inv_trend.application.组合回测_v1 import Experiment
from inv_trend.core.组合账户_v1 import CostModel
from inv_trend.core.组合风控_v1 import RiskConfig


def test_code_version_is_deterministic_sha256():
    first = fx.code_version()
    assert first == fx.code_version()
    assert len(first) == 64 and all(c in "0123456789abcdef" for c in first)


def test_windows_are_expanding_train_within_sample_oos():
    windows = fx.windows()
    assert [w["id"] for w in windows] == ["2021", "2022", "2023", "2024", "2025"]
    for window in windows:
        assert window["train_start"] < window["train_end"] == window["oos_start"] < window["oos_end"]
        assert window["train_end"].startswith(window["id"])
        assert window["oos_end"].endswith("01-01T00:00:00+00:00")


def test_training_score_penalises_drawdown_and_buries_unusable_rows():
    assert fx._training_score({"Sharpe": 1.5, "MDD": 0.10}) == pytest.approx(1.3)
    assert fx._training_score({"Sharpe": None, "MDD": 0.10}) == -1e6
    assert fx._training_score({"Sharpe": 2.0, "MDD": 0.41}) == -1e6   # MDD > 40% 直接出局
    assert fx._training_score({"Sharpe": 2.0, "MDD": 0.40}) == pytest.approx(2.0 - 0.8)


def test_stressed_only_touches_the_named_cost_axis():
    base = Experiment("momentum", costs=CostModel(fee_bps=10, slippage_bps=10, delay_bars=1))
    doubled_fee = fx._stressed(base, "fees_x2")
    assert doubled_fee.costs.fee_bps == 20 and doubled_fee.costs.slippage_bps == 10
    assert base.costs.fee_bps == 10                      # 不改原对象

    doubled_slip = fx._stressed(base, "slippage_x2")
    assert doubled_slip.costs.slippage_bps == 20 and doubled_slip.costs.fee_bps == 10

    assert fx._stressed(base, "delay_1_extra").costs.delay_bars == 2
    assert fx._stressed(base, "delay_2_extra").costs.delay_bars == 3
    assert fx._stressed(base, "execution_worse_20pct").costs.slippage_bps == pytest.approx(12.0)
    # 未知场景不改任何东西（保守：不给"更宽松"的假设）
    untouched = fx._stressed(base, "unknown_scenario")
    assert untouched.costs == base.costs


def test_passive_builds_the_documented_dict():
    experiment = fx.passive("inverse_vol", target=0.50)
    assert experiment.family == "passive"
    assert experiment.risk == RiskConfig(method="inverse_vol", portfolio_target_vol=0.50)
    assert experiment.costs == CostModel()
    assert fx.passive("equal").risk.portfolio_target_vol == pytest.approx(0.12)


def test_run_research_refuses_anything_but_the_assumption_mode(monkeypatch):
    # 硬门禁：不是"警告后静默降级成研究模式"
    from types import SimpleNamespace

    monkeypatch.setattr(fx, "load_bundle", lambda root, mode=None: SimpleNamespace(version="v", quality={}, lineage={}))
    with pytest.raises(ValueError, match="historical contract verification required"):
        fx.run_research("study-1", data_root="does-not-matter", mode="FORMAL")
