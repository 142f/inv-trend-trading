from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "config" / "数据契约.yaml"


def _contract() -> dict:
    return yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))


def test_contract_declares_every_product_with_a_budget() -> None:
    contract = _contract()
    products = contract["products"]
    ids = [item["id"] for item in products]
    assert len(ids) == len(set(ids))
    for item in products:
        assert item["as_of_field"], item["id"]
        assert ("max_age_days" in item) or ("max_age_hours" in item), item["id"]
        assert item["owner"], item["id"]


def test_required_products_exist_on_disk() -> None:
    contract = _contract()
    missing = [item["id"] for item in contract["products"]
               if item.get("required", True) and not (ROOT / item["path"]).exists()]
    assert missing == []


def test_indicators_deliverable_budget_is_four_days() -> None:
    contract = _contract()
    entry = next(item for item in contract["products"] if item["id"] == "indicators_deliverable")
    assert entry["max_age_days"] == 4
    assert entry["path"] == "deliverables/美股前100指标数据.json"
