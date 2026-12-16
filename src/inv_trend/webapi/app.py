"""FastAPI 应用装配：只读 API + 静态前端，统一 CSP 与错误契约。"""

from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from inv_trend.data.indicators import trend_metrics

from inv_trend.webapi import service
from inv_trend.webapi.schemas import (
    IndicatorsResponse,
    KlineResponse,
    MetaResponse,
    QuoteDetailResponse,
    QuoteListResponse,
    SearchResponse,
)
from inv_trend.webapi.settings import WebApiSettings
from inv_trend.webapi.snapshot import SnapshotMissing, SnapshotStore

CSP = (
    "default-src 'none'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


def create_app(settings: WebApiSettings | None = None) -> FastAPI:
    resolved = settings or WebApiSettings.from_env()
    store = SnapshotStore(resolved.snapshot_dir())
    app = FastAPI(title="行情终端只读 API", version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.settings = resolved
    app.state.store = store

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    @app.exception_handler(SnapshotMissing)
    async def snapshot_missing_handler(_: Request, exc: SnapshotMissing):
        return JSONResponse(status_code=503, content={"detail": str(exc), "kind": "snapshot_missing"})

    def get_store() -> SnapshotStore:
        return app.state.store

    def get_settings() -> WebApiSettings:
        return app.state.settings

    @app.get("/healthz")
    def healthz(snapshot: SnapshotStore = Depends(get_store)) -> dict:
        return {"status": "ok" if snapshot.exists() else "degraded", "snapshot": str(snapshot.root)}

    @app.get("/api/meta", response_model=MetaResponse)
    def meta(snapshot: SnapshotStore = Depends(get_store)) -> dict:
        return snapshot.meta()

    @app.get("/api/quotes", response_model=QuoteListResponse)
    def quotes(
        market: str | None = Query(None, description="A / HK / US"),
        q: str | None = Query(None, description="代码或名称关键字"),
        symbols: str | None = Query(None, description="US:AAPL,A:600519"),
        limit: int = Query(200, ge=1, le=1000),
        snapshot: SnapshotStore = Depends(get_store),
        cfg: WebApiSettings = Depends(get_settings),
    ) -> dict:
        rows = service.filter_quotes(
            snapshot.quote_rows(),
            market=market,
            query=q,
            symbols=symbols,
            limit=min(limit, cfg.max_quote_rows),
        )
        return {
            "as_of": snapshot.quotes().get("as_of"),
            "total": len(rows),
            "rows": rows,
            "indices": snapshot.indices(),
        }

    @app.get("/api/quotes/{market}/{symbol}", response_model=QuoteDetailResponse)
    def quote_detail(
        market: str,
        symbol: str,
        snapshot: SnapshotStore = Depends(get_store),
    ) -> dict:
        key_symbol = symbol.upper()
        key_market = market.upper()
        row = next(
            (r for r in snapshot.quote_rows() if str(r.get("market", "")).upper() == key_market and str(r.get("symbol", "")).upper() == key_symbol),
            None,
        )
        if row is None:
            raise HTTPException(status_code=404, detail=f"标的不在快照中: {key_market}:{key_symbol}")
        closes: list[float] = []
        try:
            bars = snapshot.kline(key_market, key_symbol).get("bars") or []
            closes = [b.get("close") for b in service.slice_bars(bars, 60) if not service.is_null(b.get("close"))]
        except SnapshotMissing:
            bars = []
        meta_markets = snapshot.meta().get("markets") or {}
        meta_market = {str(k).upper(): v for k, v in meta_markets.items()}.get(key_market) or {}
        return {
            "quote": row,
            "stats": service.derive_stats(row),
            "recent_closes": closes,
            "source": row.get("source") or meta_market.get("source"),
            "data_gaps": service.describe_gaps(row, meta_market),
        }

    @app.get("/api/kline/{market}/{symbol}", response_model=KlineResponse)
    def kline(
        market: str,
        symbol: str,
        limit: int = Query(250, ge=1, le=2000),
        snapshot: SnapshotStore = Depends(get_store),
        cfg: WebApiSettings = Depends(get_settings),
    ) -> dict:
        payload = snapshot.kline(market.upper(), symbol.upper())
        bars = service.slice_bars(payload.get("bars") or [], min(limit, cfg.max_kline_bars))
        return {
            "market": payload.get("market", market.upper()),
            "symbol": payload.get("symbol", symbol.upper()),
            "adjust": payload.get("adjust"),
            "source": payload.get("source"),
            "as_of": payload.get("as_of"),
            "bars": bars,
        }

    @app.get("/api/indicators/{market}/{symbol}", response_model=IndicatorsResponse)
    def indicators(
        market: str,
        symbol: str,
        snapshot: SnapshotStore = Depends(get_store),
        cfg: WebApiSettings = Depends(get_settings),
    ) -> dict:
        """派生指标：直接复用 data.indicators.trend_metrics()，不另起一套口径。"""

        key_market = market.upper()
        key_symbol = symbol.upper()
        payload = snapshot.kline(key_market, key_symbol)
        bars = service.slice_bars(payload.get("bars") or [], cfg.max_kline_bars)
        metrics = trend_metrics(bars, as_of=payload.get("as_of"))
        return {
            "market": payload.get("market", key_market),
            "symbol": payload.get("symbol", key_symbol),
            "as_of": metrics.get("as_of"),
            "last_bar": metrics.get("last_bar"),
            "bar_count": metrics.get("bar_count") or 0,
            "source": payload.get("source"),
            "trend_score": metrics.get("trend_score"),
            "warmup_ok": bool(metrics.get("warmup_ok")),
            "missing": metrics.get("missing") or [],
            "groups": service.indicator_groups(metrics),
        }

    @app.get("/api/search", response_model=SearchResponse)
    def search(
        q: str = Query("", description="关键字"),
        limit: int = Query(20, ge=1, le=100),
        snapshot: SnapshotStore = Depends(get_store),
    ) -> dict:
        return {"query": q, "rows": service.search_rows(snapshot.quote_rows(), q, limit)}

    frontend_dir: Path = resolved.frontend_dir
    if frontend_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")

    return app


app = create_app()
