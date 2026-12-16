"""Small adapter contract for quote/bar sources with explicit fallback.

Concrete clients (Yahoo, SEC, OKX, snapshots) stay independent; this module
only defines what a source must provide and how the caller degrades when the
primary source raises or returns rows that fail validation.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping, Protocol, Sequence


class DataSourceAdapter(Protocol):
    name: str

    def fetch(self, keys: Sequence[str]) -> list[Mapping[str, Any]]: ...


def validate_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    required: Sequence[str] = ("symbol", "close"),
    min_rows: int = 1,
    positive: Sequence[str] = ("close",),
) -> list[str]:
    """Return human-readable validation errors; empty means usable."""

    problems: list[str] = []
    if len(rows) < min_rows:
        problems.append(f"rows={len(rows)} < min_rows={min_rows}")
    seen: set[str] = set()
    for index, row in enumerate(rows):
        for field in required:
            if row.get(field) in (None, ""):
                problems.append(f"row[{index}].{field} 缺失")
        symbol = str(row.get("symbol") or "")
        if symbol and symbol in seen:
            problems.append(f"row[{index}].symbol 重复: {symbol}")
        seen.add(symbol)
        for field in positive:
            value = row.get(field)
            if value is None:
                continue
            try:
                if float(value) <= 0:
                    problems.append(f"row[{index}].{field} 非正: {value}")
            except (TypeError, ValueError):
                problems.append(f"row[{index}].{field} 非数值: {value}")
    return problems


def fetch_with_fallback(
    adapters: Sequence[DataSourceAdapter],
    keys: Sequence[str],
    *,
    validator: Callable[[Sequence[Mapping[str, Any]]], list[str]] = validate_rows,
    min_rows: int = 1,
) -> dict[str, Any]:
    """Try adapters in order; return the first validated payload or a gap report."""

    attempts: list[dict[str, Any]] = []
    for adapter in adapters:
        name = getattr(adapter, "name", adapter.__class__.__name__)
        try:
            rows = list(adapter.fetch(keys))
        except Exception as exc:  # external boundary: one source failing must not abort
            attempts.append({"adapter": name, "ok": False, "error": str(exc)})
            continue
        problems = validator(rows)
        if len(rows) < min_rows and not problems:
            problems = [f"rows={len(rows)} < min_rows={min_rows}"]
        attempts.append({"adapter": name, "ok": not problems, "rows": len(rows),
                         "problems": problems})
        if not problems:
            return {"ok": True, "adapter": name, "rows": rows,
                    "attempts": attempts, "degraded": len(attempts) > 1}
    return {"ok": False, "adapter": None, "rows": [],
            "attempts": attempts, "degraded": True,
            "reason": "所有数据源均失败或未通过校验"}
