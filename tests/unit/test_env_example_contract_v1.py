from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _parse_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def _okx_defaults() -> dict[str, int]:
    """Read OKXConfig field defaults without importing the SDK."""

    tree = ast.parse((ROOT / "src" / "inv_trend" / "adapters" / "integrations" / "okx.py").read_text("utf-8"))
    defaults: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "OKXConfig":
            for item in node.body:
                if (
                    isinstance(item, ast.AnnAssign)
                    and isinstance(item.target, ast.Name)
                    and isinstance(item.value, ast.Constant)
                    and isinstance(item.value.value, int)
                ):
                    defaults[item.target.id] = item.value.value
    return defaults


def test_env_example_leverage_never_exceeds_internal_cap() -> None:
    values = _parse_env(ROOT / ".env.example")
    default_leverage = int(values["OKX_DEFAULT_SWAP_LEVERAGE"])
    max_leverage = int(values["OKX_MAX_LEVERAGE"])
    assert max_leverage <= 3, "OKXConfig.__post_init__ rejects max_leverage > 3"
    assert 0 < default_leverage <= max_leverage


def test_env_example_leverage_matches_code_default() -> None:
    values = _parse_env(ROOT / ".env.example")
    defaults = _okx_defaults()
    assert int(values["OKX_MAX_LEVERAGE"]) == defaults["max_leverage"]
    assert int(values["OKX_DEFAULT_SWAP_LEVERAGE"]) == defaults["default_swap_leverage"]


def test_copying_the_example_builds_a_valid_config() -> None:
    pytest.importorskip("okx.Account", reason="OKX SDK not installed in this environment")
    from inv_trend.adapters.integrations.okx import OKXConfig

    values = _parse_env(ROOT / ".env.example")
    config = OKXConfig(
        default_swap_leverage=int(values["OKX_DEFAULT_SWAP_LEVERAGE"]),
        max_leverage=int(values["OKX_MAX_LEVERAGE"]),
    )
    assert config.max_leverage == 3
