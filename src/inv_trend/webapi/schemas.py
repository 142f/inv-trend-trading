"""响应模型：字段契约集中定义，NULL 语义为「数据源未提供」。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

__all__ = ["IndicatorGroup", "IndicatorsResponse", "MarketMeta", "QuoteRow", "StatItem"]

Market = Literal["A", "HK", "US"]


class QuoteRow(BaseModel):
    market: str
    symbol: str
    name: str | None = None
    close: float | None = None
    change: float | None = None
    change_pct: float | None = None
    open: float | None = None
    high: float | None = None
    low: float | None = None
    prev_close: float | None = None
    volume: float | None = None
    turnover: float | None = None
    currency: str | None = None
    price_digits: int = 2
    industry: str | None = None
    as_of: str | None = None
    source: str | None = None


class QuoteListResponse(BaseModel):
    as_of: str | None = None
    total: int = 0
    rows: list[QuoteRow] = Field(default_factory=list)
    indices: list[QuoteRow] = Field(default_factory=list)


class StatItem(BaseModel):
    label: str
    value: str | None = None
    cls: Literal["up", "down"] | None = None


class QuoteDetailResponse(BaseModel):
    quote: QuoteRow
    stats: list[StatItem] = Field(default_factory=list)
    recent_closes: list[float] = Field(default_factory=list)
    source: str | None = None
    data_gaps: list[str] = Field(default_factory=list)


class Bar(BaseModel):
    date: str
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    volume: float | None = None


class KlineResponse(BaseModel):
    market: str
    symbol: str
    adjust: str | None = None
    source: str | None = None
    as_of: str | None = None
    bars: list[Bar] = Field(default_factory=list)


class IndicatorGroup(BaseModel):
    title: str
    items: list[StatItem] = Field(default_factory=list)


class IndicatorsResponse(BaseModel):
    """指标接口：把 data.indicators.trend_metrics() 的结果原样分组返回。"""

    market: str
    symbol: str
    as_of: str | None = None
    last_bar: str | None = None
    bar_count: int = 0
    source: str | None = None
    trend_score: float | None = None
    warmup_ok: bool = False
    missing: list[str] = Field(default_factory=list)
    groups: list[IndicatorGroup] = Field(default_factory=list)


class SearchResponse(BaseModel):
    query: str
    rows: list[QuoteRow] = Field(default_factory=list)


class MarketMeta(BaseModel):
    as_of: str | None = None
    expected_trading_day: str | None = None
    source: str | None = None
    rows: int = 0
    timezone: str | None = None
    calendar: str | None = None
    missing_fields: list[str] = Field(default_factory=list)


class MetaResponse(BaseModel):
    schema_version: int = 1
    as_of: str | None = None
    generated_at: str | None = None
    markets: dict[str, MarketMeta] = Field(default_factory=dict)
    sources: list[dict] = Field(default_factory=list)
    universe_count: int = 0
    notes: list[str] = Field(default_factory=list)
