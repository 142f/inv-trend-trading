"""市场面板阈值注册表：缺省即旧硬编码值，YAML 可覆盖且校验和=1。"""

from __future__ import annotations

from pathlib import Path

import pytest

from inv_trend.config.thresholds import DEFAULT, MarketPanelThresholds, from_mapping, load_thresholds


def test_defaults_equal_the_previously_hardcoded_values() -> None:
    """The registry must not silently change any panel number."""

    assert DEFAULT.near_trigger_pct == 2.0
    assert DEFAULT.adx_strong == 25.0
    assert DEFAULT.degraded_min_valid_ratio == 0.6
    assert DEFAULT.temperature_weights == (0.4, 0.3, 0.3)


def test_panel_module_reexports_the_registry_values() -> None:
    from inv_trend.application.market_panels import 市场聚合

    assert 市场聚合.NEAR_TRIGGER_PCT == DEFAULT.near_trigger_pct
    assert 市场聚合.ADX_STRONG == DEFAULT.adx_strong
    assert 市场聚合.DEGRADED_MIN_VALID_RATIO == DEFAULT.degraded_min_valid_ratio


def test_decision_regime_defaults_are_locked() -> None:
    """决策口径默认值必须等于标定结果（confirm=3 来自状态滞回评估）。"""

    assert DEFAULT.regime_confirm_bars == 3
    assert DEFAULT.regime_adx_strong_offset == 10.0
    assert DEFAULT.efficiency_window == 20


def test_decision_panel_reads_the_registry() -> None:
    from inv_trend.application.market_panels import 决策推导

    assert 决策推导.REGIME_CONFIRM_BARS == DEFAULT.regime_confirm_bars


def test_regime_overrides_are_honoured() -> None:
    thresholds = from_mapping({"market_panel": {"regime_confirm_bars": 5, "efficiency_window": 30}})

    assert thresholds.regime_confirm_bars == 5
    assert thresholds.efficiency_window == 30
    assert thresholds.regime_adx_strong_offset == DEFAULT.regime_adx_strong_offset


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"regime_confirm_bars": 0}, "regime_confirm_bars"),
        ({"regime_adx_strong_offset": -1.0}, "regime_adx_strong_offset"),
        ({"efficiency_window": 1}, "efficiency_window"),
    ],
)
def test_invalid_regime_parameters_are_rejected(kwargs: dict, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        MarketPanelThresholds(**kwargs)


def test_yaml_overlay_changes_only_the_given_keys() -> None:
    thresholds = from_mapping({"market_panel": {"adx_strong": 30}})

    assert thresholds.adx_strong == 30.0
    assert thresholds.near_trigger_pct == DEFAULT.near_trigger_pct
    assert thresholds.temperature_weights == DEFAULT.temperature_weights


def test_mapping_without_section_is_accepted_and_empty_keeps_defaults() -> None:
    assert from_mapping({"near_trigger_pct": 1.5}).near_trigger_pct == 1.5
    assert from_mapping(None) is DEFAULT


def test_weights_must_sum_to_one() -> None:
    with pytest.raises(ValueError, match="sum to 1.0"):
        MarketPanelThresholds(temperature_weights=(0.5, 0.3, 0.3))


def test_invalid_ratio_is_rejected() -> None:
    with pytest.raises(ValueError, match="degraded_min_valid_ratio"):
        MarketPanelThresholds(degraded_min_valid_ratio=1.5)


def test_missing_file_keeps_defaults_and_packaged_yaml_matches(tmp_path: Path) -> None:
    assert load_thresholds(tmp_path / "absent.yaml") is DEFAULT
    assert load_thresholds() == DEFAULT
