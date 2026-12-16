"""SEC EDGAR company-facts adapter for value metrics.

The adapter is read-only and public: no API key, no paid vendor.  It parses
annual XBRL facts into per-share fundamentals and refuses to infer a value when
a tag is missing.  Network access is isolated behind a transport protocol so
parsing is unit-testable with fixtures.
"""

from __future__ import annotations

import gzip
import json
import time
from datetime import date, datetime, timezone
from typing import Any, Callable, Mapping, Protocol, Sequence

from inv_trend.core.math_utils import finite_float

__all__ = ["SecTransport", "SecHttpTransport"]

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
DEFAULT_USER_AGENT = "inv-trend-trading research contact@example.com"

EPS_TAGS = ("EarningsPerShareDiluted", "EarningsPerShareBasic")
OCF_TAGS = ("NetCashProvidedByUsedInOperatingActivities",)
CAPEX_TAGS = (
    "PaymentsToAcquirePropertyPlantAndEquipment",
    "PaymentsToAcquireProductiveAssets",
    "PaymentsToAcquirePropertyPlantAndEquipmentAndIntangibleAssets",
)
EQUITY_TAGS = ("StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest")
DIVIDEND_TAGS = ("CommonStockDividendsPerShareDeclared", "CommonStockDividendsPerShareCashPaid")


class SecTransport(Protocol):
    def __call__(self, url: str, headers: Mapping[str, str]) -> tuple[int, bytes]: ...


class SecHttpTransport:
    """urllib transport with explicit gzip handling and SEC User-Agent."""

    def __init__(self, *, timeout: float = 30.0) -> None:
        self.timeout = timeout

    def __call__(self, url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
        import urllib.request

        # SEC is a public endpoint; a broken system proxy must not be inherited
        # (on Windows getproxies() can return a socket path and the TLS wrap
        # fails with FileNotFoundError before the request is even sent).
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        request = urllib.request.Request(url, headers=dict(headers))
        with opener.open(request, timeout=self.timeout) as response:
            raw = response.read()
            if raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            return int(response.status), raw


def _parse_day(value: Any) -> date | None:
    try:
        return datetime.fromisoformat(str(value)).date()
    except (TypeError, ValueError):
        return None


def _span_days(row: Mapping[str, Any]) -> int:
    start = _parse_day(row.get("start"))
    end = _parse_day(row.get("end"))
    return (end - start).days if start and end else 0


def _tag_rows(gaap: Mapping[str, Any], tag: str, unit: str) -> list[dict[str, Any]]:
    units = (gaap.get(tag) or {}).get("units") or {}
    return [dict(row) for row in (units.get(unit) or [])]


def _latest_annual(gaap: Mapping[str, Any], tags: Sequence[str], unit: str = "USD") -> dict[str, Any] | None:
    best: dict[str, Any] | None = None
    best_key: tuple[str, str, int] | None = None
    for order, tag in enumerate(tags):
        rows = [row for row in _tag_rows(gaap, tag, unit)
                if str(row.get("form")) == "10-K" and str(row.get("fp")) == "FY"
                and _span_days(row) >= 300]
        if not rows:
            continue
        row = max(rows, key=lambda item: (str(item.get("end") or ""), str(item.get("filed") or "")))
        key = (str(row.get("end") or ""), str(row.get("filed") or ""), -order)
        if best_key is None or key > best_key:
            best, best_key = row, key
    return best


def _latest_instant(gaap: Mapping[str, Any], tags: Sequence[str], unit: str = "USD") -> dict[str, Any] | None:
    best: dict[str, Any] | None = None
    best_key: tuple[str, str, int] | None = None
    for order, tag in enumerate(tags):
        rows = [row for row in _tag_rows(gaap, tag, unit) if row.get("end")]
        if not rows:
            continue
        row = max(rows, key=lambda item: (str(item.get("end") or ""), str(item.get("filed") or "")))
        key = (str(row.get("end") or ""), str(row.get("filed") or ""), -order)
        if best_key is None or key > best_key:
            best, best_key = row, key
    return best

def _number(value: Any) -> float | None:
    # 单一实现见 core.math_utils.finite_float（NaN 与 ±inf 均返回 None）。
    return finite_float(value)


def parse_company_facts(payload: Mapping[str, Any], *, price: float | None = None) -> dict[str, Any]:
    """Parse SEC companyfacts into normalized per-share fundamentals."""

    facts = payload.get("facts") or {}
    gaap = facts.get("us-gaap") or {}
    dei = facts.get("dei") or {}
    missing: list[str] = []

    eps_row = _latest_annual(gaap, EPS_TAGS, "USD/shares")
    ocf_row = _latest_annual(gaap, OCF_TAGS, "USD")
    capex_row = _latest_annual(gaap, CAPEX_TAGS, "USD")
    dividend_row = _latest_annual(gaap, DIVIDEND_TAGS, "USD/shares")
    equity_row = _latest_instant(gaap, EQUITY_TAGS, "USD")
    shares_row = _latest_instant(dei, ("EntityCommonStockSharesOutstanding",), "shares") \
        or _latest_instant(gaap, ("CommonStockSharesOutstanding",), "shares") \
        or _latest_annual(gaap, ("WeightedAverageNumberOfDilutedSharesOutstanding",), "shares")

    eps = _number(eps_row.get("val")) if eps_row else None
    ocf = _number(ocf_row.get("val")) if ocf_row else None
    capex = _number(capex_row.get("val")) if capex_row else None
    dividend_ps = _number(dividend_row.get("val")) if dividend_row else None
    equity = _number(equity_row.get("val")) if equity_row else None
    shares = _number(shares_row.get("val")) if shares_row else None
    if shares is not None and shares <= 0:
        shares = None

    fcf = (ocf - abs(capex)) if ocf is not None and capex is not None else None
    fcf_ps = (fcf / shares) if fcf is not None and shares else None
    book_ps = (equity / shares) if equity is not None and shares else None
    pe = (price / eps) if price is not None and eps not in (None, 0) and eps > 0 else None

    if eps is None:
        missing.append("eps")
    if ocf is None:
        missing.append("operating_cash_flow")
    if capex is None:
        missing.append("capex")
    if shares is None:
        missing.append("shares_outstanding")
    if equity is None:
        missing.append("stockholders_equity")
    if dividend_ps is None:
        missing.append("dividend_per_share")
    if price is None:
        missing.append("price")

    latest_filed = max(
        [str(row.get("filed")) for row in (eps_row, ocf_row, equity_row, shares_row) if row and row.get("filed")] or [""]
    )
    fiscal_end = str((eps_row or {}).get("end") or (ocf_row or {}).get("end") or "")
    status = "complete" if fcf_ps is not None and eps is not None and book_ps is not None else "partial"
    return {
        "eps": eps,
        "fcf_per_share": fcf_ps,
        "book_value_per_share": book_ps,
        "dividend_per_share": dividend_ps,
        "shares_outstanding": shares,
        "free_cash_flow": fcf,
        "operating_cash_flow": ocf,
        "capex": capex,
        "stockholders_equity": equity,
        "pe": pe,
        "price": price,
        "fiscal_end": fiscal_end,
        "filed": latest_filed,
        "form": "10-K",
        "source": "SEC EDGAR companyfacts",
        "source_url": SEC_FACTS_URL.format(cik=payload.get("cik") or ""),
        "status": status,
        "missing": missing,
    }


def parse_cik_map(payload: Mapping[str, Any]) -> dict[str, str]:
    """Map ticker -> 10-digit CIK from SEC company_tickers.json."""

    result: dict[str, str] = {}
    for value in payload.values():
        if not isinstance(value, Mapping):
            continue
        ticker = str(value.get("ticker") or "").strip().upper()
        cik = str(value.get("cik_str") or "").strip()
        if ticker and cik:
            result[ticker] = cik.zfill(10)
    return result


class SecEdgarClient:
    def __init__(self, *, transport: SecTransport | None = None, user_agent: str = DEFAULT_USER_AGENT,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.transport = transport or SecHttpTransport()
        self.user_agent = user_agent
        self.sleep = sleep
        self.calls = 0

    @property
    def headers(self) -> dict[str, str]:
        return {"User-Agent": self.user_agent, "Accept-Encoding": "identity", "Accept": "application/json"}

    def _get(self, url: str) -> Any:
        self.calls += 1
        status, body = self.transport(url, self.headers)
        if status != 200:
            raise RuntimeError(f"SEC returned HTTP {status} for {url}")
        return json.loads(body.decode("utf-8"))

    def cik_map(self) -> dict[str, str]:
        return parse_cik_map(self._get(SEC_TICKERS_URL))

    def company_facts(self, cik: str) -> dict[str, Any]:
        return self._get(SEC_FACTS_URL.format(cik=cik))

    def fetch_fundamentals(
        self,
        symbols: Sequence[str],
        prices: Mapping[str, float | None],
        *,
        raw_dir: str | None = None,
        cik_map: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        """Fetch and parse symbols; failures become gaps, never default values."""

        from pathlib import Path

        mapping = dict(cik_map or self.cik_map())
        rows: dict[str, dict[str, Any]] = {}
        gaps: list[dict[str, Any]] = []
        for symbol in symbols:
            ticker = str(symbol).strip().upper()
            cik = mapping.get(ticker)
            if not cik:
                gaps.append({"symbol": ticker, "reason": "SEC company_tickers 未找到 CIK"})
                continue
            try:
                payload = self.company_facts(cik)
            except Exception as exc:  # external boundary: record, do not abort batch
                gaps.append({"symbol": ticker, "reason": f"SEC companyfacts 获取失败：{exc}"})
                continue
            if raw_dir:
                target = Path(raw_dir) / f"{ticker}.json"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            parsed = parse_company_facts(payload, price=prices.get(ticker))
            parsed["symbol"] = ticker
            parsed["cik"] = cik
            rows[ticker] = parsed
            self.sleep(0.12)
        return {
            "schema": "fundamentals/v1",
            "source": "SEC EDGAR companyfacts（公开 XBRL，无 API key）",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "rows": rows,
            "gaps": gaps,
            "counts": {"requested": len(symbols), "parsed": len(rows), "gaps": len(gaps)},
        }


def load_artifact(
    path: Any,
    *,
    now: Any = None,
    max_age_hours: float = 168.0,
) -> dict[str, Any]:
    """Read artifacts/fundamentals/latest.json; a missing file is a stated gap."""

    import json
    from pathlib import Path

    from .freshness import freshness_report

    target = Path(path)
    missing = {
        "available": False,
        "by_symbol": {},
        "meta": {},
        "freshness": freshness_report(None, now=now, max_age_hours=max_age_hours,
                                      label="fundamentals"),
    }
    if not target.is_file():
        missing["reason"] = f"缺少基本面产物：{target}；先运行 scripts/update_fundamentals_v1.py"
        return missing
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        missing["reason"] = f"基本面产物不可读：{exc}"
        return missing
    rows = payload.get("rows") if isinstance(payload, dict) else None
    return {
        "available": True,
        "by_symbol": dict(rows or {}),
        "meta": {
            "generated_at": payload.get("generated_at_utc"),
            "as_of": payload.get("as_of"),
            "snapshot": payload.get("snapshot"),
            "counts": payload.get("counts") or {},
            "gaps": payload.get("gaps") or [],
            "source": payload.get("source"),
        },
        "freshness": freshness_report(payload.get("generated_at_utc"), now=now,
                                      max_age_hours=max_age_hours, label="fundamentals"),
        "reason": "",
    }
