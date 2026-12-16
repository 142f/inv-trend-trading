"""OKX Trafi（官方业务线名 TradFi）股票衍生品 + 加密永续行情接入。

RESEARCH_ONLY：只读公开接口，不下单、不写 data/ 目录。

命名口径：本模块与 REBUILD.md 里的 "Trafi" 指 OKX 官方 "TradFi" 业务线（美股
个股 / ETF / 指数永续合约）。OKX 公开接口没有独立的 instType，这些合约仍以
instType=SWAP 返回，instId 形如 NVDA-USDT-SWAP，所以"是不是股票衍生品"只能靠
base 代码 + 合约规格判定，判定表在下面显式可审。

字段纪律：每个值要么来自交易所返回值，要么由两个交易所字段显式算出（计算字段
记在 computed_fields 里写明公式）；拿不到的字段一律 None，同时记进 null_fields
与快照的 gaps，绝不填模拟值。
"""

from __future__ import annotations

import json
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Protocol

from inv_trend.infra.文件操作 import atomic_write

from .calendar import is_nyse_trading_day

# --------------------------------------------------------------------------- #
# 常量：接口清单、限流节奏、重试口径
# --------------------------------------------------------------------------- #

OKX_BASE = "https://www.okx.com"
COINGECKO_BASE = "https://api.coingecko.com"

INSTRUMENTS_PATH = "/api/v5/public/instruments"
TICKERS_PATH = "/api/v5/market/tickers"
TICKER_PATH = "/api/v5/market/ticker"
FUNDING_PATH = "/api/v5/public/funding-rate"
MARK_PRICE_PATH = "/api/v5/public/mark-price"
INDEX_TICKERS_PATH = "/api/v5/market/index-tickers"
CANDLES_PATH = "/api/v5/market/candles"
COINGECKO_MARKETS_PATH = "/api/v3/coins/markets"

# 端点级最小调用间隔（秒）。OKX 公共行情按 IP 限流，这里单进程串行 + 端点间隔，
# 宁可慢也不触发 429。
RATE_LIMIT_SECONDS: dict[str, float] = {
    INSTRUMENTS_PATH: 0.20,
    TICKERS_PATH: 0.20,
    TICKER_PATH: 0.20,
    FUNDING_PATH: 0.20,
    MARK_PRICE_PATH: 0.20,
    INDEX_TICKERS_PATH: 0.20,
    CANDLES_PATH: 0.25,
    COINGECKO_MARKETS_PATH: 2.00,
}

BACKOFF_BASE_S = 0.5
BACKOFF_CAP_S = 8.0
BACKOFF_JITTER = 0.25
DEFAULT_RETRIES = 4
RETRY_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
# OKX 业务错误码里属于限流/过载/服务端忙，值得退避重试。
RETRY_CODES = frozenset({"50011", "50013", "50026", "50040", "50061", "50102"})

UTC8 = timezone(timedelta(hours=8))

# 以 USDT 本位 SWAP 列出、与美股现货同 ticker 的标的（2026-11-17 实测清单）。
US_EQUITY_TICKERS = frozenset({
    "AAPL", "AMD", "AMZN", "AVGO", "COIN", "GOOGL", "INTC", "JPM", "META", "MSFT",
    "MSTR", "NFLX", "NVDA", "ORCL", "PLTR", "TSLA",
})
# ETF 类合约：有现货可对齐（口径为 ETF 收盘价）。
US_ETF_TICKERS = frozenset({"SPY", "QQQ", "IWM", "DIA", "ONEQ", "VTI", "IVV", "SMH", "ARKK", "TQQQ", "SOXL"})
# 指数合约：没有可成交的现货个股，只能走合约口径。
# 注意 SPX 不在表内：OKX 的 SPX-USDT-SWAP 是 SPX6900（meme 币，2026-11-18 最新价
# 0.309 USDT），不是标普 500 指数，按指数归类会把 meme 币当指数展示。
US_INDEX_TICKERS = frozenset({"NDX", "DJI", "VIX", "US500", "US100", "US30", "SPX500"})
# 商品合约：OKX TradFi 的贵金属/原油价格敞口，无现货股息与投票权。
COMMODITY_TICKERS = frozenset({"XAU", "XAG", "USO", "WTI", "BRENT", "COPPER", "NATGAS"})

STABLE_SYMBOLS = frozenset({
    "USDT", "USDC", "DAI", "FDUSD", "USDE", "PYUSD", "TUSD", "USDD", "USDG", "USDS",
})

# 封装资产与代币化基金不是独立的市值标的：与底层资产重复计价，纳入会
# 把同一敞口算两次（WBTC/BTC、stETH/ETH），因此按类别剔除并留痕。
WRAPPED_SYMBOLS = frozenset({
    "WBTC", "STETH", "WSTETH", "WBETH", "CBBTC", "RETH", "WEETH", "LSETH",
    "SOLVBTC", "JITOSOL", "MSOL", "BETH", "EETH", "SFRXETH", "RSETH", "OSETH",
    "TBTC", "LBTC", "CLBTC",
})
TOKENIZED_FUND_SYMBOLS = frozenset({"FIGR_HELOC"})


def crypto_asset_kind(symbol: str | None) -> str:
    """Classify a market-cap row: coin / stablecoin / wrapped / tokenized_fund."""

    normalized = str(symbol or "").strip().upper()
    if normalized in STABLE_SYMBOLS:
        return "stablecoin"
    if normalized in WRAPPED_SYMBOLS:
        return "wrapped"
    if normalized in TOKENIZED_FUND_SYMBOLS:
        return "tokenized_fund"
    return "coin"

MARKET_TYPE_LABELS: dict[str, str] = {
    "us_equity_perp": "美股个股永续（Trafi）",
    "us_equity_future": "美股个股远期合约（Trafi）",
    "us_etf_perp": "美股 ETF 永续（Trafi）",
    "us_etf_future": "美股 ETF 远期合约（Trafi）",
    "us_index_perp": "美股指数合约（Trafi）",
    "us_index_future": "美股指数远期合约（Trafi）",
    "commodity_perp": "商品永续（Trafi）",
    "commodity_future": "商品远期合约（Trafi）",
    "crypto_perp": "加密永续",
    "crypto_future": "加密到期合约",
    "unknown_perp": "未归类永续",
    "unknown_future": "未归类合约",
}

CONTRACT_TYPE_LABELS: dict[str, str] = {
    "us_equity_perp": "USDT 本位永续 · 1 张 = 1 股",
    "us_equity_future": "USD 本位远期合约 · 1 张 = 1 股",
    "us_etf_perp": "USDT 本位永续 · 1 张 = 1 份",
    "us_etf_future": "USD 本位远期合约 · 1 张 = 1 份",
    "us_index_perp": "USDT 本位永续 · 指数合约",
    "us_index_future": "USD 本位远期合约 · 指数合约",
    "commodity_perp": "USDT 本位永续 · 商品价格敞口",
    "commodity_future": "USD 本位远期合约 · 商品价格敞口",
    "crypto_perp": "USDT 本位永续 · 加密",
    "crypto_future": "USDT 本位到期合约 · 加密",
    "unknown_perp": "USDT 本位永续 · 未分类",
    "unknown_future": "到期合约 · 未分类",
}

SOURCE_OKX_TRAFI = "OKX Trafi"
SOURCE_OKX = "OKX"


class TrafiError(RuntimeError):
    """Raised when an endpoint keeps failing after the retry budget is spent."""


class TrafiTransportError(RuntimeError):
    """Transport-level failure (DNS, proxy, timeout)."""


class Transport(Protocol):
    """(url, params) -> (http_status, payload)."""

    def __call__(self, url: str, params: Mapping[str, str]) -> tuple[int, Any]: ...


class HttpTransport:
    """urllib transport; the only place in this module that touches the network."""

    def __init__(self, *, proxy: str | None = None, timeout: float = 20.0) -> None:
        self.proxy = proxy
        self.timeout = timeout

    def __call__(self, url: str, params: Mapping[str, str]) -> tuple[int, Any]:
        if params:
            url = url + "?" + urllib.parse.urlencode(params)
        handlers: list[Any] = []
        if self.proxy:
            handlers.append(urllib.request.ProxyHandler({"http": self.proxy, "https": self.proxy}))
        opener = urllib.request.build_opener(*handlers)
        request = urllib.request.Request(url, headers={"User-Agent": "inv-trend-trafi/1"})
        try:
            with opener.open(request, timeout=self.timeout) as response:
                body = response.read().decode("utf-8")
                status = int(getattr(response, "status", 200))
                headers = getattr(response, "headers", None)
                retry_after = headers.get("Retry-After") if headers is not None else None
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace") if hasattr(exc, "read") else ""
            payload = _safe_json(raw)
            headers = getattr(exc, "headers", None)
            retry_after = headers.get("Retry-After") if headers is not None else None
            if retry_after and isinstance(payload, dict):
                payload["_retry_after_s"] = retry_after
            return int(getattr(exc, "code", 0) or 0), payload
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise TrafiTransportError(str(exc)) from exc
        payload = _safe_json(body)
        if retry_after and isinstance(payload, dict):
            payload["_retry_after_s"] = retry_after
        return status, payload


def _safe_json(text: str) -> Any:
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"raw": text[:400]}


def _retry_after(payload: Any) -> float | None:
    if not isinstance(payload, Mapping):
        return None
    raw = payload.get("_retry_after_s")
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# 客户端：限流 + 重试 + 指数退避
# --------------------------------------------------------------------------- #


class OkxTrafiClient:
    """Public-endpoint client with a serial rate gate and bounded retries.

    这些端点不需要 API Key；若 OKX 将来要求签名，凭据只从环境变量
    (OKX_API_KEY / OKX_SECRET_KEY / OKX_PASSPHRASE) 读取，绝不硬编码。
    """

    def __init__(
        self,
        *,
        transport: Transport | None = None,
        base: str = OKX_BASE,
        retries: int = DEFAULT_RETRIES,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        jitter: Callable[[], float] = random.random,
        rate_limit: Mapping[str, float] | None = None,
    ) -> None:
        self.base = base.rstrip("/")
        self.transport: Transport = transport or HttpTransport()
        self.retries = max(0, int(retries))
        self.sleep = sleep
        self.clock = clock
        self.jitter = jitter
        self.rate_limit = dict(rate_limit or RATE_LIMIT_SECONDS)
        self._last_call: dict[str, float] = {}
        self.calls = 0
        self.retries_used = 0
        self.waits: list[float] = []

    def _gate(self, key: str, min_interval: float) -> None:
        last = self._last_call.get(key)
        now = self.clock()
        if last is not None:
            elapsed = now - last
            if elapsed < min_interval:
                waited = min_interval - elapsed
                self.waits.append(round(waited, 4))
                self.sleep(waited)
                now = self.clock()
        self._last_call[key] = now

    def _delay(self, attempt: int, retry_after: float | None) -> float:
        if retry_after is not None:
            return min(BACKOFF_CAP_S, max(0.0, retry_after))
        base = min(BACKOFF_CAP_S, BACKOFF_BASE_S * (2 ** attempt))
        return base * (1.0 + BACKOFF_JITTER * self.jitter())

    def _send(self, path: str, params: Mapping[str, str], *, base: str) -> Any:
        """One logical GET with the rate gate and the full retry budget."""

        url = base.rstrip("/") + path
        min_interval = self.rate_limit.get(path, 0.2)
        reason = "未知错误"
        for attempt in range(self.retries + 1):
            self._gate(path, min_interval)
            retry_after: float | None = None
            try:
                status, payload = self.transport(url, params)
                self.calls += 1
            except (TrafiTransportError, OSError) as exc:
                self.calls += 1
                reason = "网络错误：" + str(exc)
                payload = None
                status = None
            else:
                if status is not None and status < 400:
                    return payload
                reason = "HTTP " + str(status)
                retry_after = _retry_after(payload)
            if attempt >= self.retries:
                break
            delay = self._delay(attempt, retry_after)
            self.retries_used += 1
            self.sleep(delay)
        raise TrafiError(path + " 重试 " + str(self.retries) + " 次后仍失败：" + reason)

    def call(self, path: str, params: Mapping[str, str] | None = None, *, base: str | None = None) -> list:
        """OKX envelope call: returns data[] or raises on a business error."""

        attempts = 0
        while True:
            payload = self._send(path, dict(params or {}), base=base or self.base)
            if not isinstance(payload, Mapping):
                raise TrafiError(path + " 返回非预期响应")
            code = str(payload.get("code", "0"))
            if code in ("0", ""):
                data = payload.get("data")
                return data if isinstance(data, list) else []
            if code in RETRY_CODES and attempts < self.retries:
                # HTTP 200 里返回的限流码同样走退避重试。
                attempts += 1
                self.retries_used += 1
                self.sleep(self._delay(attempts - 1, _retry_after(payload)))
                continue
            raise TrafiError(path + " 返回业务错误 code=" + code + " msg=" + str(payload.get("msg")))

    def raw_json(self, path: str, params: Mapping[str, str] | None = None, *, base: str | None = None) -> Any:
        """Non-OKX host (CoinGecko) call: returns the parsed body as-is."""

        return self._send(path, dict(params or {}), base=base or COINGECKO_BASE)

    # -- endpoint wrappers ---------------------------------------------------
    def instruments(self, inst_type: str = "SWAP") -> list[dict]:
        return self.call(INSTRUMENTS_PATH, {"instType": inst_type})

    def tickers(self, inst_type: str = "SWAP") -> list[dict]:
        return self.call(TICKERS_PATH, {"instType": inst_type})

    def ticker(self, inst_id: str) -> list[dict]:
        return self.call(TICKER_PATH, {"instId": inst_id})

    def funding(self, inst_id: str) -> dict | None:
        rows = self.call(FUNDING_PATH, {"instId": inst_id})
        return rows[0] if rows else None

    def mark_price(self, inst_id: str, inst_type: str = "SWAP") -> dict | None:
        rows = self.call(MARK_PRICE_PATH, {"instType": inst_type, "instId": inst_id})
        return rows[0] if rows else None

    def index_ticker(self, inst_id: str) -> dict | None:
        """指数价：index-tickers 要的是指数代码（去掉 -SWAP 后缀），不是合约 instId。"""

        index_id = inst_id[:-5] if inst_id.upper().endswith("-SWAP") else inst_id
        rows = self.call(INDEX_TICKERS_PATH, {"instId": index_id})
        return rows[0] if rows else None

    def candles(self, inst_id: str, *, bar: str = "1Dutc", limit: int = 100,
                after: str | None = None, before: str | None = None) -> list[list[str]]:
        params = {"instId": inst_id, "bar": bar, "limit": str(limit)}
        if after:
            params["after"] = str(after)
        if before:
            params["before"] = str(before)
        return self.call(CANDLES_PATH, params)

# --------------------------------------------------------------------------- #
# 分类与美股对齐规则
# --------------------------------------------------------------------------- #


def classify_swap(base: str) -> str:
    """把 swap 的 base 代码映射成市场类型；未知代码不猜，落到 unknown_perp。"""

    upper = (base or "").upper()
    if upper in US_INDEX_TICKERS:
        return "us_index_perp"
    if upper in US_ETF_TICKERS:
        return "us_etf_perp"
    if upper in US_EQUITY_TICKERS:
        return "us_equity_perp"
    if upper in COMMODITY_TICKERS:
        return "commodity_perp"
    if upper and upper not in STABLE_SYMBOLS:
        return "crypto_perp"
    return "unknown_perp"


def spot_symbol_for(base: str) -> str | None:
    """美股现货代码（同 ticker 映射）；没有对应现货时返回 None。"""

    upper = (base or "").upper()
    if upper in US_EQUITY_TICKERS or upper in US_ETF_TICKERS:
        return upper
    return None


def classify_instrument(spec: Mapping[str, Any]) -> str:
    """按 instType + base 判定市场类型；SWAP 是永续，FUTURES 是到期合约。"""

    inst_type = str(spec.get("instType") or "SWAP").upper()
    base = str(spec.get("instId") or "").split("-")[0].upper()
    base_type = classify_swap(base)
    if inst_type == "FUTURES":
        return base_type.replace("_perp", "_future")
    return base_type


def price_basis_for(market_type: str) -> str:
    """关键口径：有美股现货的标的，行情/K 线/指标一律按现货算。"""

    if market_type.startswith("us_equity") or market_type.startswith("us_etf"):
        return "us_spot_adjusted_close"
    if market_type == "crypto_perp":
        return "okx_perp"
    if market_type == "crypto_future":
        return "okx_future"
    return "trafi_contract"


def _price_basis_label(price_basis: str) -> str:
    return {
        "us_spot_adjusted_close": "现货（美股复权收盘）",
        "trafi_contract": "衍生品（Trafi 合约价）",
        "okx_perp": "衍生品（加密永续价）",
        "okx_future": "衍生品（加密到期合约价）",
    }.get(price_basis, "衍生品（合约价）")


def _market_type_label(market_type: str) -> str:
    return MARKET_TYPE_LABELS.get(market_type, "未归类永续")


def _contract_type_label(market_type: str, spec: Mapping[str, Any] | None = None) -> str:
    label = CONTRACT_TYPE_LABELS.get(market_type, "USDT 本位永续 · 未分类")
    if market_type.endswith("_future") and spec:
        expiry = ms_to_utc8(spec.get("expTime"))
        alias = spec.get("alias")
        extra = []
        if expiry:
            extra.append("到期 " + expiry + "（UTC+8）")
        if alias:
            extra.append("alias=" + str(alias))
        if extra:
            label = label + " · " + " · ".join(extra)
    return label


def _data_source_label(market_type: str) -> str:
    return SOURCE_OKX if market_type.startswith("crypto") else SOURCE_OKX_TRAFI


# --------------------------------------------------------------------------- #
# 时间与交易日历
# --------------------------------------------------------------------------- #


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _to_utc8(value: datetime) -> datetime:
    return value.astimezone(UTC8)


def fmt_utc8(stamp: datetime | None) -> str | None:
    if stamp is None:
        return None
    return _to_utc8(stamp).isoformat(timespec="seconds")


def ms_to_utc8(value: Any) -> str | None:
    try:
        millis = int(str(value))
    except (TypeError, ValueError):
        return None
    if millis <= 0:
        return None
    return fmt_utc8(datetime.fromtimestamp(millis / 1000, tz=timezone.utc))


def _ms_to_iso_utc(value: Any) -> str | None:
    try:
        millis = int(str(value))
    except (TypeError, ValueError):
        return None
    if millis <= 0:
        return None
    return datetime.fromtimestamp(millis / 1000, tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _previous_us_trading_day(day: date) -> date | None:
    cursor = day - timedelta(days=1)
    for _ in range(10):
        if is_nyse_trading_day(cursor):
            return cursor
        cursor -= timedelta(days=1)
    return None


def session_note(market_type: str, *, now: datetime | None = None) -> dict:
    """交易日历对齐：美股休市用上一交易日收盘，Trafi/加密 7x24 取最新 tick。"""

    now = now or _now_utc()
    local = _to_utc8(now)
    if market_type in ("us_equity_perp", "us_etf_perp", "us_index_perp"):
        today = local.date()
        if is_nyse_trading_day(today):
            return {
                "session": "美股交易日（合约 24x7 可交易）",
                "calendar_rule": "美股交易日：现货用当日（或最近已完成）收盘，合约取最新 tick",
                "reference_day": today.isoformat(),
            }
        previous = _previous_us_trading_day(today)
        return {
            "session": "美股休市（合约 24x7 可交易）",
            "calendar_rule": "美股休市日：现货沿用上一交易日收盘，合约取最新 tick，两者不混用",
            "reference_day": previous.isoformat() if previous else None,
        }
    return {
        "session": "7x24",
        "calendar_rule": "7x24：直接取最新 tick，无休市回退",
        "reference_day": local.date().isoformat(),
    }


# --------------------------------------------------------------------------- #
# 字段归一
# --------------------------------------------------------------------------- #

ROW_FIELDS: tuple[str, ...] = (
    "inst_id", "code", "name", "market_type", "market_type_label", "contract_type",
    "data_source", "price_basis", "price_basis_label", "price_adjustment", "funding_basis",
    "spot_symbol", "crypto_rank", "crypto_rank_source",
    "last", "quote_ccy", "change_pct_24h", "vol_24h_contracts", "vol_24h_base", "volume_unit",
    "updated_at_utc8", "updated_at_utc", "time_zone",
    "funding_rate", "funding_time_utc8", "next_funding_time_utc8",
    "mark_px", "index_px", "basis_premium",
    "leverage_max", "ct_val", "ct_val_ccy", "tick_sz", "lot_sz", "list_time_utc8",
    "expiry_utc8", "instrument_alias",
    "session", "calendar_rule", "reference_day",
)

NULL_REASONS: dict[str, str] = {
    "funding_rate": "接口未返回（/api/v5/public/funding-rate）",
    "funding_time_utc8": "接口未返回（/api/v5/public/funding-rate）",
    "next_funding_time_utc8": "接口未返回（/api/v5/public/funding-rate）",
    "mark_px": "接口未返回（/api/v5/public/mark-price）",
    "index_px": "接口未返回（/api/v5/market/index-tickers）",
    "basis_premium": "缺最新价或指数价，未计算",
    "crypto_rank": "不在 CoinGecko 市值榜返回范围内",
    "change_pct_24h": "缺 24h 开盘价，未计算",
    "last": "接口未返回（/api/v5/market/tickers）",
    "vol_24h_contracts": "接口未返回（/api/v5/market/tickers）",
    "vol_24h_base": "接口未返回（/api/v5/market/tickers）",
    "updated_at_utc8": "接口未返回 ts",
    "expiry_utc8": "无到期时间（永续合约）",
    "instrument_alias": "接口未返回 alias",
}


def _num(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _funding_interval_hours(funding: Mapping[str, Any] | None) -> float | None:
    """结算间隔由 fundingTime/nextFundingTime 现算，不写死"8 小时"。"""

    if not funding:
        return None
    current = _num(funding.get("fundingTime"))
    upcoming = _num(funding.get("nextFundingTime"))
    if current is None or upcoming is None or upcoming <= current:
        return None
    return round((upcoming - current) / 3_600_000, 2)


def _funding_basis(funding: Mapping[str, Any] | None, market_type: str) -> str | None:
    if market_type.startswith("crypto"):
        return "资金费率取自 /api/v5/public/funding-rate（OKX 加密永续）"
    if market_type.endswith("_future"):
        return "远期合约无资金费；持有成本体现为基差/溢价（premium 字段）"
    if market_type.startswith("unknown"):
        return None
    interval = _funding_interval_hours(funding)
    if interval is None:
        return "资金费率取自 /api/v5/public/funding-rate；结算间隔接口未返回"
    return "资金费率取自 /api/v5/public/funding-rate；结算间隔 " + str(interval) + " 小时"


def build_row(
    spec: Mapping[str, Any],
    ticker: Mapping[str, Any] | None,
    *,
    funding: Mapping[str, Any] | None = None,
    mark: Mapping[str, Any] | None = None,
    index: Mapping[str, Any] | None = None,
    crypto_rank: int | None = None,
    crypto_rank_source: str | None = None,
    now: datetime | None = None,
) -> dict:
    """一行展示数据：交易所原值，或显式公式算出的派生值。"""

    inst_id = str(spec.get("instId") or "")
    base = inst_id.split("-")[0].upper() if inst_id else ""
    market_type = classify_instrument(spec)
    price_basis = price_basis_for(market_type)
    ticker = dict(ticker or {})
    computed: list[str] = []

    last = _num(ticker.get("last"))
    open24h = _num(ticker.get("open24h"))
    change_pct = None
    if last is not None and open24h not in (None, 0.0):
        change_pct = (last - open24h) / open24h * 100.0
        computed.append("change_pct_24h=(last-open24h)/open24h")

    index_px = _num((index or {}).get("idxPx"))
    mark_px = _num((mark or {}).get("markPx"))
    basis_premium = None
    if last is not None and index_px not in (None, 0.0):
        basis_premium = (last - index_px) / index_px * 100.0
        computed.append("basis_premium=(last-idxPx)/idxPx")

    session = session_note(market_type, now=now)
    row: dict = {
        "inst_id": inst_id or None,
        "code": base or None,
        "name": base or None,
        "market_type": market_type,
        "market_type_label": _market_type_label(market_type),
        "contract_type": _contract_type_label(market_type, spec),
        "data_source": _data_source_label(market_type),
        "price_basis": price_basis,
        "price_basis_label": _price_basis_label(price_basis),
        "price_adjustment": (
            "现货复权收盘（provider_adjusted_close，含拆股/分红调整）；合约价不复权"
            if price_basis == "us_spot_adjusted_close"
            else "合约价不复权（资金费率单独列示）"
        ),
        "funding_basis": _funding_basis(funding, market_type),
        "funding_premium": _num((funding or {}).get("premium")),
        "funding_interval_hours": _funding_interval_hours(funding),
        "spot_symbol": spot_symbol_for(base),
        "crypto_rank": crypto_rank,
        "crypto_rank_source": crypto_rank_source,
        "last": last,
        "quote_ccy": spec.get("settleCcy") or None,
        "change_pct_24h": change_pct,
        "vol_24h_contracts": _num(ticker.get("vol24h")),
        "vol_24h_base": _num(ticker.get("volCcy24h")),
        "volume_unit": "vol24h=合约张数 / volCcy24h=标的币数（OKX 原字段，未换算名义额）",
        "updated_at_utc8": ms_to_utc8(ticker.get("ts")),
        "updated_at_utc": _ms_to_iso_utc(ticker.get("ts")),
        "time_zone": "字段时区：时间戳统一 UTC+8；美股现货按美东市场时间换算；加密/Trafi 为 24x7 tick",
        "funding_rate": _num((funding or {}).get("fundingRate")),
        "funding_time_utc8": ms_to_utc8((funding or {}).get("fundingTime")),
        "next_funding_time_utc8": ms_to_utc8((funding or {}).get("nextFundingTime")),
        "mark_px": mark_px,
        "index_px": index_px,
        "basis_premium": basis_premium,
        "leverage_max": _num(spec.get("lever")),
        "ct_val": _num(spec.get("ctVal")),
        "ct_val_ccy": spec.get("ctValCcy") or None,
        "tick_sz": _num(spec.get("tickSz")),
        "lot_sz": _num(spec.get("lotSz")),
        "list_time_utc8": ms_to_utc8(spec.get("listTime")),
        "expiry_utc8": ms_to_utc8(spec.get("expTime")),
        "instrument_alias": spec.get("alias") or None,
        "session": session["session"],
        "calendar_rule": session["calendar_rule"],
        "reference_day": session["reference_day"],
        "computed_fields": computed,
    }
    row["null_fields"] = {
        key: NULL_REASONS.get(key, "接口未返回")
        for key in ROW_FIELDS
        if row.get(key) is None
    }
    return row


# --------------------------------------------------------------------------- #
# 加密市值前 N（CoinGecko 实时排名）
# --------------------------------------------------------------------------- #


def fetch_crypto_top(
    client: OkxTrafiClient,
    *,
    limit: int = 20,
    exclude_stable: bool = True,
    excluded: list[dict] | None = None,
    now: datetime | None = None,
) -> tuple[list[dict], dict | None]:
    """CoinGecko 市值榜前 N（含排名与时点）；失败返回 ([], gap)，不猜名次。"""

    now = now or _now_utc()
    params = {
        "vs_currency": "usd",
        "order": "market_cap_desc",
        "per_page": str(max(limit * 4, 50)),
        "page": "1",
    }
    try:
        rows = client.raw_json(COINGECKO_MARKETS_PATH, params, base=COINGECKO_BASE)
    except (TrafiError, TrafiTransportError) as exc:
        return [], {
            "field": "crypto_top",
            "reason": "CoinGecko 未返回：" + str(exc),
            "note": "市值排名缺失时排名留 NULL，不按猜测排序",
        }
    if not isinstance(rows, list):
        return [], {"field": "crypto_top", "reason": "CoinGecko 返回结构非预期",
                    "note": "市值排名缺失时排名留 NULL"}
    picked: list[dict] = []
    for row in rows:
        symbol = str(row.get("symbol") or "").upper()
        if not symbol:
            continue
        kind = crypto_asset_kind(symbol)
        if exclude_stable and kind != "coin":
            if excluded is not None:
                excluded.append({
                    "symbol": symbol,
                    "name": row.get("name"),
                    "market_cap_rank": row.get("market_cap_rank"),
                    "kind": kind,
                    "reason": {
                        "stablecoin": "稳定币不计入趋势标的",
                        "wrapped": "封装资产与底层资产重复计价",
                        "tokenized_fund": "代币化基金不计入加密趋势标的",
                    }[kind],
                })
            continue
        picked.append({
            "symbol": symbol,
            "name": row.get("name"),
            "market_cap_rank": row.get("market_cap_rank"),
            "market_cap_usd": row.get("market_cap"),
            "rank_source": "coingecko /api/v3/coins/markets order=market_cap_desc",
            "ranked_at_utc8": fmt_utc8(now),
        })
        if len(picked) >= limit:
            break
    return picked, None


# --------------------------------------------------------------------------- #
# 本地快照（latest + 归档 + K 线增量）
# --------------------------------------------------------------------------- #


def _atomic_write(path: Path, text: str) -> None:
    # 单一实现见 infra.文件操作.atomic_write：唯一临时名 + fsync + os.replace。
    # 旧版用固定 ".tmp" 名字，并发写出会互相覆盖、并可能留下半写文件。
    atomic_write(path, text.encode("utf-8"))


@dataclass(frozen=True)
class TrafiSnapshotStore:
    """本地快照根：<repo>/artifacts/okx_trafi。"""

    root: Path
    keep_archives: int = 30

    @property
    def base_dir(self) -> Path:
        return Path(self.root) / "artifacts" / "okx_trafi"

    @property
    def latest_path(self) -> Path:
        return self.base_dir / "latest.json"

    def snapshot_path(self, stamp: str) -> Path:
        return self.base_dir / "snapshots" / (stamp + ".json")

    def candles_path(self, inst_id: str, bar: str) -> Path:
        return self.base_dir / "candles" / bar / (inst_id + ".json")

    def load_latest(self) -> dict | None:
        path = self.latest_path
        if not path.is_file():
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return value if isinstance(value, dict) else None

    def save(self, payload: Mapping[str, Any]) -> dict:
        stamp = str(payload.get("generated_at_utc") or "").replace("-", "").replace(":", "")
        stamp = stamp[:15] or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        archive = self.snapshot_path(stamp)
        _atomic_write(archive, text)
        _atomic_write(self.latest_path, text)
        return {"latest": str(self.latest_path), "archive": str(archive)}

    def prune(self, keep: int | None = None) -> list[str]:
        limit = self.keep_archives if keep is None else keep
        folder = self.base_dir / "snapshots"
        if not folder.is_dir():
            return []
        files = sorted(folder.glob("*.json"), key=lambda item: item.name)
        removed: list[str] = []
        for path in files[: max(0, len(files) - limit)]:
            try:
                path.unlink()
                removed.append(str(path))
            except OSError:
                continue
        return removed

    def load_candles(self, inst_id: str, bar: str = "1Dutc") -> list[list]:
        path = self.candles_path(inst_id, bar)
        if not path.is_file():
            return []
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        bars = value.get("bars") if isinstance(value, dict) else value
        return bars if isinstance(bars, list) else []

    def merge_candles(self, inst_id: str, bar: str, incoming: Iterable[Iterable[Any]],
                      *, max_bars: int = 4000) -> dict:
        """按 ts 合并：已存在的 bar 不被覆盖，因此重复拉取是幂等的。"""

        merged: dict[int, list] = {}
        for row in self.load_candles(inst_id, bar):
            try:
                merged[int(str(row[0]))] = list(row)
            except (TypeError, ValueError, IndexError):
                continue
        existing = len(merged)
        added = 0
        for row in incoming:
            values = list(row)
            try:
                key = int(str(values[0]))
            except (TypeError, ValueError, IndexError):
                continue
            if key not in merged:
                merged[key] = values
                added += 1
        ordered = [merged[key] for key in sorted(merged)][-max_bars:]
        payload = {
            "inst_id": inst_id,
            "bar": bar,
            "updated_at_utc8": fmt_utc8(_now_utc()),
            "bar_count": len(ordered),
            "source": OKX_BASE + CANDLES_PATH,
            "bars": ordered,
        }
        _atomic_write(self.candles_path(inst_id, bar), json.dumps(payload, ensure_ascii=False))
        return {"existing": existing, "added": added, "total": len(ordered),
                "path": str(self.candles_path(inst_id, bar))}


# --------------------------------------------------------------------------- #
# 同步编排
# --------------------------------------------------------------------------- #


def _is_live(spec: Mapping[str, Any]) -> bool:
    return str(spec.get("state") or "") == "live"


def collect(
    client: OkxTrafiClient,
    *,
    inst_types: tuple[str, ...] = ("SWAP", "FUTURES"),
    crypto_limit: int = 20,
    now: datetime | None = None,
) -> dict:
    """拉清单 + 行情 + 资金费/标记价/指数价，组装快照 dict；失败进 gaps。"""

    now = now or _now_utc()
    specs: list[dict] = []
    gaps: list[dict] = []
    inst_type_status: dict[str, Any] = {}
    ticker_map: dict[str, dict] = {}

    for inst_type in inst_types:
        try:
            rows = client.instruments(inst_type)
        except (TrafiError, TrafiTransportError) as exc:
            inst_type_status[inst_type] = {"available": False, "reason": str(exc)}
            gaps.append({"field": "instruments:" + inst_type,
                         "reason": "接口未返回/未上线：" + str(exc),
                         "note": "合约清单拿不到，页面不补模拟数据"})
            continue
        live = [dict(row) for row in rows if _is_live(row)]
        inst_type_status[inst_type] = {"available": True, "count": len(live), "total": len(rows)}
        specs.extend(live)
        try:
            ticker_rows = client.tickers(inst_type)
        except (TrafiError, TrafiTransportError) as exc:
            gaps.append({"field": "tickers:" + inst_type, "reason": str(exc),
                         "note": "最新价/涨跌/成交量为 NULL"})
            ticker_rows = []
        for row in ticker_rows:
            inst_id = str(row.get("instId") or "")
            if inst_id:
                ticker_map[inst_id] = dict(row)

    crypto_excluded: list[dict] = []
    crypto_top, crypto_gap = fetch_crypto_top(client, limit=crypto_limit, excluded=crypto_excluded,
                                               now=now)
    if crypto_gap:
        gaps.append(crypto_gap)
    crypto_rank = {
        str(item["symbol"]).upper(): (item.get("market_cap_rank"), item.get("rank_source"))
        for item in crypto_top
    }

    # 股票衍生品：SWAP 里只取 USDT 本位（同 base 还有 -USD-SWAP 变体），FUTURES 取全部
    # 股票/ETF/指数合约；加密只取市值前 N 的 USDT 本位永续（到期合约不进加密口径）。
    wanted: list[dict] = []
    seen_keys: set[tuple[str, str]] = set()
    for spec in specs:
        inst_id = str(spec.get("instId") or "")
        inst_type = str(spec.get("instType") or "SWAP").upper()
        base = inst_id.split("-")[0].upper()
        if not inst_id or not base:
            continue
        market_type = classify_instrument(spec)
        if market_type.startswith("us_equity") or market_type.startswith("us_etf") \
                or market_type.startswith("us_index"):
            if inst_type == "SWAP" and not inst_id.upper().endswith("-USDT-SWAP"):
                continue
            key = (inst_type, base)
            if key in seen_keys:
                continue
            wanted.append(dict(spec))
            seen_keys.add(key)
        elif market_type == "crypto_perp" and base in crypto_rank:
            if not inst_id.upper().endswith("-USDT-SWAP"):
                continue
            key = (inst_type, base)
            if key in seen_keys:
                continue
            wanted.append(dict(spec))
            seen_keys.add(key)
        elif market_type.startswith("commodity"):
            if inst_type == "SWAP" and not inst_id.upper().endswith("-USDT-SWAP"):
                continue
            key = (inst_type, base)
            if key in seen_keys:
                continue
            wanted.append(dict(spec))
            seen_keys.add(key)
    wanted.sort(key=lambda item: str(item.get("instId")))

    rows: list[dict] = []
    for spec in wanted:
        inst_id = str(spec.get("instId"))
        base = inst_id.split("-")[0].upper()
        fetched: dict[str, Any] = {}
        inst_type = str(spec.get("instType") or "SWAP").upper()
        is_future = inst_type == "FUTURES"
        # 远期合约没有资金费；mark-price 要带 instType，index 用合约的标的指数（uly）。
        index_ref = str(spec.get("uly") or inst_id) if is_future else inst_id
        probes: list[tuple[str, Any]] = []
        if not is_future:
            probes.append(("funding", lambda: client.funding(inst_id)))
        probes.append(("mark", lambda: client.mark_price(inst_id, inst_type)))
        probes.append(("index", lambda: client.index_ticker(index_ref)))
        for label, getter in probes:
            try:
                fetched[label] = getter()
            except (TrafiError, TrafiTransportError) as exc:
                gaps.append({"field": label + ":" + inst_id, "reason": str(exc),
                             "note": "该字段留 NULL"})
                fetched[label] = None
        rank, rank_source = crypto_rank.get(base, (None, None))
        rows.append(build_row(spec, ticker_map.get(inst_id), funding=fetched.get("funding"),
                              mark=fetched.get("mark"), index=fetched.get("index"),
                              crypto_rank=rank, crypto_rank_source=rank_source, now=now))

    # 市值榜里没有对应 USDT 永续的币种：明确记缺口，不用别的交易对顶替。
    perp_bases = {str(row["code"]).upper() for row in rows if row["market_type"] == "crypto_perp"}
    for item in crypto_top:
        symbol = str(item.get("symbol") or "").upper()
        if symbol and symbol not in perp_bases:
            gaps.append({
                "field": "crypto:" + symbol,
                "reason": "OKX 未上线 " + symbol + "-USDT-SWAP",
                "note": "该币种在市值榜内但无对应永续，页面不展示、不用现货替代",
            })

    counts: dict[str, int] = {"instruments_total": len(specs), "rows": len(rows)}
    for row in rows:
        key = str(row["market_type"])
        counts[key] = counts.get(key, 0) + 1
    counts["us_total"] = sum(value for key, value in counts.items()
                            if key.startswith("us_"))
    counts["crypto_total"] = sum(value for key, value in counts.items()
                                 if key.startswith("crypto_"))
    return {
        "schema": "okx_trafi/v1",
        "generated_at_utc": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "generated_at_utc8": fmt_utc8(now),
        "business_line": "OKX TradFi（本仓库文档与代码中写作 Trafi）",
        "sources": {
            "instruments": OKX_BASE + INSTRUMENTS_PATH,
            "tickers": OKX_BASE + TICKERS_PATH,
            "funding": OKX_BASE + FUNDING_PATH,
            "mark_price": OKX_BASE + MARK_PRICE_PATH,
            "index": OKX_BASE + INDEX_TICKERS_PATH,
            "candles": OKX_BASE + CANDLES_PATH,
            "market_cap": COINGECKO_BASE + COINGECKO_MARKETS_PATH + "?order=market_cap_desc",
        },
        "inst_types": inst_type_status,
        "crypto_top": crypto_top,
        "crypto_excluded": crypto_excluded,
        "crypto_top_note": "剔除稳定币/封装资产/代币化基金后按 CoinGecko 实时市值排名取前 N；排名、剔除原因与时点见每条记录",
        "rows": rows,
        "counts": counts,
        "gaps": gaps,
        "research_only": True,
    }


def sync(store: TrafiSnapshotStore, client: OkxTrafiClient, *,
         candle_bar: str = "1Dutc", candle_limit: int = 0, **kwargs) -> dict:
    """collect + K 线增量落盘 + latest/归档 + 归档清理。"""

    snapshot = collect(client, **kwargs)
    if candle_limit:
        stored: dict[str, dict] = {}
        for row in snapshot.get("rows") or []:
            inst_id = row.get("inst_id")
            if not inst_id:
                continue
            try:
                fresh = client.candles(inst_id, bar=candle_bar, limit=candle_limit)
            except (TrafiError, TrafiTransportError) as exc:
                snapshot.setdefault("gaps", []).append(
                    {"field": "candles:" + inst_id, "reason": str(exc),
                     "note": "K 线未取到：页面显示缺口说明，不画空图"})
                continue
            stored[str(inst_id)] = store.merge_candles(str(inst_id), candle_bar, fresh)
        snapshot["candle_store"] = stored
    snapshot["cursor"] = {
        "stored_at_utc8": fmt_utc8(_now_utc()),
        "incremental": "K 线按 ts 合并进 artifacts/okx_trafi/candles/<bar>/<instId>.json",
        "client_calls": client.calls,
        "client_retries": client.retries_used,
        "client_waits": len(client.waits),
    }
    snapshot["snapshot_paths"] = store.save(snapshot)
    snapshot["pruned"] = store.prune()
    return snapshot
