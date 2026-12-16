"""市场面板与管理闸门的阈值注册表（配置与代码分离的单一入口）。

历史状态：这些数值曾硬编码在 application/market_panels/市场聚合.py 里
（NEAR_TRIGGER_PCT、ADX_STRONG、温度权重 0.4/0.3/0.3）。改动口径只能改源码，
无法审计也无法按部署覆盖。本模块把它们收进 YAML，并保留"缺省即旧值"的语义：
没有配置文件时行为与改前逐字节相同。

用法：
    from inv_trend.config.thresholds import DEFAULT
    DEFAULT.near_trigger_pct

    from inv_trend.config.thresholds import load_thresholds
    thresholds = load_thresholds(Path("configs/market_thresholds.yaml"))
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import yaml

PACKAGE_YAML = Path(__file__).with_name("market_thresholds.yaml")


@dataclass(frozen=True)
class MarketPanelThresholds:
    """市场面板口径参数：改这里或改 YAML，不再改业务代码。"""

    near_trigger_pct: float = 2.0
    adx_strong: float = 25.0
    degraded_min_valid_ratio: float = 0.6
    temperature_weights: tuple[float, float, float] = (0.4, 0.3, 0.3)
    # 状态滞回与市场状态判定（决策口径，不是展示口径）：
    # confirm_bars 由 scripts/状态滞回评估_v1.py 在 60 标的 / 27,992 根 bar 上标定。
    regime_confirm_bars: int = 3
    regime_adx_strong_offset: float = 10.0
    efficiency_window: int = 20

    def __post_init__(self) -> None:
        if self.near_trigger_pct < 0:
            raise ValueError("near_trigger_pct must be >= 0")
        if self.adx_strong < 0:
            raise ValueError("adx_strong must be >= 0")
        if not 0.0 <= self.degraded_min_valid_ratio <= 1.0:
            raise ValueError("degraded_min_valid_ratio must be within [0, 1]")
        weights = tuple(float(value) for value in self.temperature_weights)
        if len(weights) != 3:
            raise ValueError("temperature_weights needs exactly 3 weights")
        if any(value < 0 for value in weights):
            raise ValueError("temperature_weights must be non-negative")
        if abs(sum(weights) - 1.0) > 1e-9:
            raise ValueError("temperature_weights must sum to 1.0")
        if self.regime_confirm_bars < 1:
            raise ValueError("regime_confirm_bars must be >= 1")
        if self.regime_adx_strong_offset < 0:
            raise ValueError("regime_adx_strong_offset must be >= 0")
        if self.efficiency_window < 2:
            raise ValueError("efficiency_window must be >= 2")


DEFAULT = MarketPanelThresholds()


def from_mapping(payload: Mapping[str, Any] | None, *, base: MarketPanelThresholds | None = None) -> MarketPanelThresholds:
    """Overlay a mapping (already parsed YAML) on top of an existing instance."""

    thresholds = base or DEFAULT
    if not payload:
        return thresholds
    section = payload.get("market_panel", payload)
    if not isinstance(section, Mapping):
        raise ValueError("market_panel section must be a mapping")
    weights: tuple[float, float, float] = thresholds.temperature_weights
    raw_weights = section.get("temperature_weights")
    if isinstance(raw_weights, Mapping):
        weights = (
            float(raw_weights.get("macd_long", weights[0])),
            float(raw_weights.get("above_ema55", weights[1])),
            float(raw_weights.get("breakout_balance", weights[2])),
        )
    return MarketPanelThresholds(
        near_trigger_pct=float(section.get("near_trigger_pct", thresholds.near_trigger_pct)),
        adx_strong=float(section.get("adx_strong", thresholds.adx_strong)),
        degraded_min_valid_ratio=float(
            section.get("degraded_min_valid_ratio", thresholds.degraded_min_valid_ratio)
        ),
        temperature_weights=weights,
        regime_confirm_bars=int(section.get("regime_confirm_bars", thresholds.regime_confirm_bars)),
        regime_adx_strong_offset=float(
            section.get("regime_adx_strong_offset", thresholds.regime_adx_strong_offset)
        ),
        efficiency_window=int(section.get("efficiency_window", thresholds.efficiency_window)),
    )


def load_thresholds(path: str | Path | None = None) -> MarketPanelThresholds:
    """Load thresholds from a YAML file; a missing path keeps the defaults."""

    candidate = Path(path) if path is not None else PACKAGE_YAML
    if not candidate.is_file():
        return DEFAULT
    payload = yaml.safe_load(candidate.read_text(encoding="utf-8"))
    return from_mapping(payload if isinstance(payload, Mapping) else None)


__all__ = ["DEFAULT", "MarketPanelThresholds", "from_mapping", "load_thresholds"]
