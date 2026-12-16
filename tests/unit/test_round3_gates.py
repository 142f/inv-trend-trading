"""Round 3 gates: structure-family A grade and adjustment-basis blocking."""

from __future__ import annotations

from dataclasses import replace

import pandas as pd
import pytest

from inv_trend.application.daily.data_update import _adjustment_basis_missing
from inv_trend.application.strategy_config import DailyChecksConfig
from inv_trend.core.strategy.daily.strategy_checks import _rating

CONFIG = DailyChecksConfig()
LONG = {"direction": "long", "status": "ready"}
NONE = {"direction": "none", "status": "ready"}


def _rating_with(turtle_direction: str, config: DailyChecksConfig) -> dict:
    turtle = {"direction": turtle_direction, "status": "ready"}
    return _rating(
        turtle,
        LONG,
        LONG,
        {"direction": "long", "status": "ready"},
        {"direction": "long", "confirmed": True},
        {"state": "normal"},
        {"confirmed": True},
        config,
    )


def test_structure_family_switch_is_parsed_strictly() -> None:
    enabled = DailyChecksConfig.from_mapping(
        {"rating": {"require_structure_family_for_a": True}}
    )
    assert enabled.require_structure_family_for_a is True
    assert DailyChecksConfig().require_structure_family_for_a is False
    with pytest.raises(ValueError, match="must be a boolean"):
        DailyChecksConfig.from_mapping(
            {"rating": {"require_structure_family_for_a": "false"}}
        )


def test_stock_behaviour_is_unchanged_when_the_switch_is_off() -> None:
    without_turtle = _rating_with("none", CONFIG)
    assert without_turtle["grade"] == "A"
    assert "structure_family_missing:a_to_b" not in without_turtle["quality_adjustments"]


def test_sector_scope_withholds_a_grade_without_price_structure() -> None:
    strict = replace(CONFIG, require_structure_family_for_a=True)
    withheld = _rating_with("none", strict)
    assert withheld["grade"] == "B"
    assert withheld["score"] == _rating_with("none", CONFIG)["score"]
    assert "structure_family_missing:a_to_b" in withheld["quality_adjustments"]
    confirmed = _rating_with("long", strict)
    assert confirmed["grade"] == "A"


def test_adjustment_basis_flag_blocks_formal_readiness() -> None:
    assert _adjustment_basis_missing(None) is False
    plain = pd.DataFrame({"close": [1.0, 2.0], "quality_flags": ["", ""]})
    assert _adjustment_basis_missing(plain) is False
    degraded = pd.DataFrame(
        {"close": [1.0, 2.0], "quality_flags": ["", "adjustment_missing"]}
    )
    assert _adjustment_basis_missing(degraded) is True
    combined = pd.DataFrame(
        {"close": [1.0], "quality_flags": ["extreme_jump_review;adjustment_missing"]}
    )
    assert _adjustment_basis_missing(combined) is True
