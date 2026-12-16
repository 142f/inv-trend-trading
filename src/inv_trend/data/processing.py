from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from .calendar import canonical_bar_ends, classify_missing, expected_bar_starts, latest_completed_us_bar
from .models import CANONICAL_COLUMNS, InstrumentConfig, QualityReport

RULE_VERSION = "1.1.5"
FRAME_DELTAS = {"D1": "1D", "1d": "1D", "H4": "4h", "4h": "4h", "H1": "1h", "1h": "1h"}


@dataclass
class NormalizationResult:
    clean: pd.DataFrame
    quarantine: pd.DataFrame
    audit: pd.DataFrame
    duplicate_count: int
    ohlc_anomaly_count: int
    extreme_jump_count: int
    conflicting_duplicate_count: int = 0


def _ohlc_violation_mask(frame: pd.DataFrame) -> pd.Series:
    """Bars violating the shared OHLCV sanity rules (bounds, positivity, volume).

    Extracted so that cleaning and the post-publication audit use exactly the
    same predicate; divergent copies made the quality counters unverifiable.
    """

    return (
        (frame["high"] < frame[["open", "close"]].max(axis=1))
        | (frame["low"] > frame[["open", "close"]].min(axis=1))
        | (frame["high"] < frame["low"])
        | (frame[["open", "high", "low", "close"]] <= 0).any(axis=1)
        | (frame["volume"].notna() & (frame["volume"] < 0))
    )


def audit_published_frame(frame: pd.DataFrame) -> NormalizationResult:
    """Recompute honest quality counters for an already published frame.

    ``normalize_bars`` counts anomalies while it removes them, so a frame that
    was published earlier carries retained rows only.  Rebuilding lineage must
    not assert zero duplicates/anomalies: the same predicates are re-applied so
    the resulting report can actually fail.
    """

    work = frame.copy()
    for column in ("timestamp", "open", "high", "low", "close", "volume"):
        if column in work:
            if column == "timestamp":
                work[column] = pd.to_datetime(work[column], utc=True, errors="coerce")
            else:
                work[column] = pd.to_numeric(work[column], errors="coerce")
    missing_prices = work[["open", "high", "low", "close"]].isna().any(axis=1)
    violations = _ohlc_violation_mask(work) | missing_prices
    quarantine = work.loc[violations].copy()
    if not quarantine.empty:
        quarantine["quarantine_reason"] = "invalid_ohlc_or_volume"
    duplicates = int(work["timestamp"].duplicated(keep="first").sum()) if "timestamp" in work else 0
    jumps = int((work["close"].pct_change().abs() >= 0.30).sum())
    return NormalizationResult(
        work,
        quarantine,
        quarantine.assign(audit_action="quarantined"),
        duplicates,
        int(violations.sum()),
        jumps,
        0,
    )


def normalize_bars(
    raw: pd.DataFrame,
    instrument: InstrumentConfig,
    timeframe: str,
    source: str,
    *,
    now: datetime | None = None,
) -> NormalizationResult:
    frame = raw.copy().reset_index(drop=True)
    frame.columns = [str(c).strip().lower() for c in frame.columns]
    if "timestamp" not in frame:
        for candidate in ("date", "datetime", "time", "open_time"):
            if candidate in frame:
                frame["timestamp"] = frame[candidate]
                break
    required = {"timestamp", "open", "high", "low", "close"}
    missing = required - set(frame)
    if missing:
        raise ValueError(f"missing required columns: {sorted(missing)}")
    for column in ("open", "high", "low", "close", "volume", "adjusted_close"):
        if column in frame:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    if "volume" not in frame:
        frame["volume"] = np.nan
    # A provider that cannot supply an adjusted close must not be silently
    # reported as an adjusted series; keep the column populated for schema
    # compatibility but carry the degradation into quality_flags.
    expects_adjustment = str(instrument.adjustment_method or "").strip().lower() not in {
        "",
        "none",
        "raw",
    }
    adjustment_missing = expects_adjustment and (
        "adjusted_close" not in frame or not frame["adjusted_close"].notna().any()
    )
    if "adjusted_close" not in frame:
        frame["adjusted_close"] = frame["close"]
    stamps = pd.to_datetime(frame["timestamp"], errors="coerce")
    if stamps.dt.tz is None:
        stamps = stamps.dt.tz_localize(instrument.timezone, ambiguous="NaT", nonexistent="NaT")
    frame["timestamp"] = stamps.dt.tz_convert("UTC")
    frame["_row"] = range(len(frame))

    reasons = pd.Series("", index=frame.index, dtype="object")
    reasons[frame["timestamp"].isna()] += "invalid_timestamp;"
    frame['bar_end'] = canonical_bar_ends(frame['timestamp'], market=instrument.market,
                                          session=instrument.session, freq=FRAME_DELTAS[timeframe])
    reasons[frame['timestamp'].notna() & frame['bar_end'].isna()] += 'invalid_session_bar;'
    numeric_invalid = frame[list(required - {"timestamp"})].isna().any(axis=1)
    reasons[numeric_invalid] += "non_numeric_price;"
    ohlc_invalid = _ohlc_violation_mask(frame)
    reasons[ohlc_invalid] += "invalid_ohlc_or_volume;"
    if instrument.earliest_valid_date:
        earliest = pd.Timestamp(instrument.earliest_valid_date, tz="UTC")
        reasons[frame["timestamp"].notna() & (frame["timestamp"] < earliest)] += (
            "before_verified_history;"
        )
    duplicate = frame["timestamp"].notna() & frame["timestamp"].duplicated(keep=False)
    quarantined_duplicates: set[int] = set()
    if duplicate.any():
        ohlc_columns = [c for c in ("open", "high", "low", "close", "adjusted_close", "volume") if c in frame]
        for timestamp, group in frame.loc[duplicate].groupby("timestamp"):
            values = group[ohlc_columns].astype(float)
            identical = (values - values.iloc[0]).abs().max().max() <= 1e-9
            if identical:
                # exact duplicate: safe to drop, record in audit
                quarantined_duplicates.update(group.index[1:].tolist())
                reasons[group.index[1:]] += "duplicate_superseded;"
            else:
                # conflicting OHLCV on the same timestamp: never silently pick one
                quarantined_duplicates.update(group.index.tolist())
                reasons[group.index] += "conflicting_duplicate;"

    invalid = reasons.ne("")
    quarantine = frame.loc[invalid].copy()
    quarantine["quarantine_reason"] = reasons[invalid]
    clean = frame.loc[~invalid].copy().sort_values("timestamp")
    now = now or datetime.now(timezone.utc)
    elapsed = clean['bar_end'] <= pd.Timestamp(now)
    if "is_complete" not in clean:
        clean["is_complete"] = elapsed
    else:
        # A provider assertion cannot close a still-open bar. Never use Python
        # truthiness here: the nonempty string "False" and arbitrary numbers
        # are truthy. Unknown markers remain incomplete and cannot be published.
        clean["is_complete"] = clean["is_complete"].map(_explicit_complete).astype(bool) & elapsed

    jump = clean["close"].pct_change().abs() >= 0.30
    clean["quality_flags"] = np.where(jump, "extreme_jump_review", "")
    if adjustment_missing:
        existing = clean["quality_flags"].astype(str)
        clean["quality_flags"] = np.where(
            existing.eq(""), "adjustment_missing", existing + ";adjustment_missing"
        )
    common = {
        "symbol": instrument.symbol, "instrument_id": instrument.instrument_id,
        "asset_class": instrument.asset_class,
        "market": instrument.market, "instrument_type": instrument.instrument_type,
        "source_symbol": instrument.source_symbol, "timezone": "UTC", "timeframe": timeframe,
        "currency": instrument.currency, "quote_currency": instrument.quote_currency,
        "data_source": source, "price_basis": instrument.price_basis,
        "adjustment_method": instrument.adjustment_method,
        "quality_status": "PENDING", "quality_score": np.nan,
        "raw_file_hash": "", "request_id": "", "raw_snapshot_id": "",
        "source_run_id": "", "dataset_version": "", "curated_version": "",
        "ingested_at": pd.Timestamp.now(tz="UTC"),
    }
    for key, value in common.items():
        clean[key] = value
    clean = clean.drop(columns=["_row"], errors="ignore")
    quarantine = quarantine.drop(columns=["_row"], errors="ignore")
    ordered = list(CANONICAL_COLUMNS) + [c for c in clean if c not in CANONICAL_COLUMNS]
    clean = clean.loc[:, ordered]
    audit = pd.concat([
        quarantine.assign(audit_action="quarantined"),
        clean.loc[jump].assign(audit_action="retained_for_review"),
    ], ignore_index=True, sort=False)
    return NormalizationResult(
        clean, quarantine, audit, len(quarantined_duplicates),
        int(ohlc_invalid.sum()), int(jump.sum()),
        int(reasons.str.contains("conflicting_duplicate").sum()),
    )


def _explicit_complete(value: object) -> bool:
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, float, np.integer, np.floating)):
        return bool(np.isfinite(value) and value == 1)
    if isinstance(value, str):
        return value.strip().lower() in {'true', '1'}
    return False


def assess_quality(
    result: NormalizationResult,
    instrument: InstrumentConfig,
    timeframe: str,
    source_deviation_bps_max: float | None = None,
    *,
    provider: str = "",
    requested_start: datetime | None = None,
    requested_end: datetime | None = None,
) -> QualityReport:
    """Assess completeness against the requested range, not just actual bars.

    Expected window semantics (P0 fix):

    - ``expected_start = max(requested_start, listing_start)``.  Time before the
      verified listing date is never a gap; any real trading day between
      ``expected_start`` and the actual data start IS a gap and must fail
      quality.  There is deliberately no "few missing bars tolerated" head
      truncation: the more truncated the head, the more missing days are
      counted.
    - The trailing edge is measured only up to the last settled boundary
      (``requested_end - bar_delta``) so an absent not-yet-closed bar never
      quarantines a healthy update.
    - ``provider_available_start`` is only honoured when explicitly provided
      and verified; it is never derived from ``actual_start``.

    Missing bars are classified by trading calendar: weekends and known
    NYSE holidays are never provider gaps.  Crypto (24x7) requires a fully
    continuous daily series.  Backtest suitability is judged on the
    complete-bar view only.
    """
    frame = result.clean
    delta = pd.Timedelta(FRAME_DELTAS[timeframe])
    span_start: pd.Timestamp | None = None
    span_end: pd.Timestamp | None = None
    if frame.empty:
        theoretical = missing = 0
        start = end = None
        complete = 0
        latest_complete = None
        stored = 0
        latest_stored = None
        absent_index = pd.DatetimeIndex([])
        breakdown = {"weekend": 0, "holiday": 0, "provider_gap": 0, "unknown": 0}
    else:
        start, end = frame["timestamp"].min(), frame["timestamp"].max()
        stored = len(frame)
        complete_mask = frame["is_complete"].astype(bool)
        complete = int(complete_mask.sum())
        latest_complete = frame.loc[complete_mask, "timestamp"].max() if complete else None
        latest_stored = end
        listing_start = (pd.Timestamp(instrument.earliest_valid_date, tz="UTC")
                         if instrument.earliest_valid_date else None)
        expected_start = start
        if requested_start is not None:
            requested_start = pd.Timestamp(requested_start)
            # Head truncation is a real gap.  The expected window always starts
            # at the later of the request and the verified listing date; a
            # provider that returns less history fails closed.
            expected_start = requested_start
            if listing_start is not None and listing_start > requested_start:
                expected_start = listing_start
        if requested_end is not None:
            settled = (latest_completed_us_bar(requested_end, market=instrument.market, freq=FRAME_DELTAS[timeframe])
                       if instrument.session == 'regular' and instrument.market in {'xnas', 'xnys'}
                       else pd.Timestamp(requested_end) - delta)
            if settled > end:
                span_end = settled
            else:
                span_end = end
        else:
            span_end = end
        span_start = expected_start
        absent_index, breakdown = classify_missing(
            pd.DatetimeIndex(frame["timestamp"].drop_duplicates()),
            market=instrument.market, session=instrument.session,
            start=span_start, end=span_end, freq=FRAME_DELTAS[timeframe],
        )
        theoretical = len(expected_bar_starts(market=instrument.market, session=instrument.session,
                                              start=span_start, end=span_end, freq=FRAME_DELTAS[timeframe]))
        if instrument.session in {"24x5", "regular"}:
            theoretical -= breakdown["weekend"]
        if instrument.session == "regular" and instrument.market in {"xnas", "xnys"}:
            theoretical -= breakdown["holiday"]
        missing = breakdown["provider_gap"]
        start, end = start.isoformat(), end.isoformat()
    ratio = missing / theoretical if theoretical else 0.0
    coverage = complete / theoretical if theoretical else 0.0
    notes: list[str] = []
    if instrument.session == "regular":
        notes.append("NYSE holiday calendar applied for xnas/xnys; halts are UNKNOWN")
    if result.extreme_jump_count:
        notes.append("extreme jumps retained and flagged for review")
    if result.conflicting_duplicate_count:
        notes.append("conflicting duplicate OHLCV rows quarantined for review")
    if instrument.asset_class == "equity":
        notes.append("adjustment uses provider adjusted-close factor; not a verified institutional corporate-action series")
    unexplained_missing = breakdown["provider_gap"] + breakdown["unknown"]
    allow_missing = ratio <= 0.05
    if instrument.asset_class == "equity":
        # Once the calendar has removed weekends, holidays and pre-listing
        # dates, every remaining absent D1 session is unexplained.  Formal
        # equity datasets fail closed even when the percentage is tiny.
        allow_missing = unexplained_missing == 0
    elif instrument.session == "24x7":
        # Crypto daily history must be continuous: one missing day is a defect.
        allow_missing = missing == 0
    suitable = bool(
        complete
        and result.ohlc_anomaly_count == 0
        and result.conflicting_duplicate_count == 0
        and allow_missing
        and (instrument.asset_class != "equity" or instrument.adjustment_policy != "none")
    )
    score = 15.0  # identity and required metadata
    if result.ohlc_anomaly_count == 0 and not frame.empty:
        score += 20.0
    if result.duplicate_count == 0 and not frame.empty:
        score += 20.0
    if not frame.empty and frame["is_complete"].any():
        score += 15.0
    if allow_missing:
        score += 15.0
    if not frame.empty:
        score += 15.0  # API writes raw hash before publishing
    status = "CURATED" if suitable and score >= 50 else "QUARANTINED"
    missing_intervals = _missing_interval_rows(frame, instrument, timeframe, breakdown, span_start, span_end)
    return QualityReport(
        instrument.symbol, timeframe, start, end, theoretical, stored, missing, ratio,
        result.duplicate_count, result.ohlc_anomaly_count, result.extreme_jump_count,
        source_deviation_bps_max, True, instrument.session != "regular",
        instrument.asset_class != "equity" or instrument.adjustment_policy != "none",
        suitable, notes, score, status, missing_intervals, provider,
        len(result.quarantine), coverage, stored, complete, stored - complete,
        latest_stored.isoformat() if latest_stored is not None else None,
        latest_complete.isoformat() if latest_complete is not None else None,
        breakdown["weekend"], breakdown["holiday"],
        breakdown["weekend"], breakdown["holiday"], breakdown["provider_gap"], breakdown["unknown"],
        instrument.earliest_valid_date or "",
        "", requested_start.isoformat() if requested_start is not None else "",
        requested_end.isoformat() if requested_end is not None else "",
    )


def _missing_interval_rows(
    frame: pd.DataFrame, instrument: InstrumentConfig, timeframe: str,
    breakdown: dict[str, int], span_start: pd.Timestamp, span_end: pd.Timestamp,
) -> list[dict[str, object]]:
    if frame.empty or not breakdown.get("provider_gap"):
        return []
    observed = pd.DatetimeIndex(frame["timestamp"].drop_duplicates())
    absent, _ = classify_missing(
        observed, market=instrument.market, session=instrument.session,
        start=span_start, end=span_end, freq=FRAME_DELTAS[timeframe],
    )
    intervals: list[dict[str, object]] = []
    if absent.empty:
        return intervals
    step = pd.Timedelta(FRAME_DELTAS[timeframe])
    groups: list[list[pd.Timestamp]] = [[absent[0]]]
    for stamp in absent[1:]:
        if stamp - groups[-1][-1] == step:
            groups[-1].append(stamp)
        else:
            groups.append([stamp])
    for group in groups:
        intervals.append({
            "start": group[0].isoformat(), "end": group[-1].isoformat(),
            "expected_bars": len(group), "observed_bars": 0,
            "classification": "provider_gap",
            "calendar_id": f"{instrument.market}:{instrument.session}",
        })
    return intervals


def compare_sources(primary: pd.DataFrame, secondary: pd.DataFrame) -> pd.DataFrame:
    required = {"timestamp", "close"}
    for label, frame in (("primary", primary), ("secondary", secondary)):
        missing = required - set(frame)
        if missing:
            raise ValueError(f"{label} source missing columns: {sorted(missing)}")
        stamps = pd.to_datetime(frame["timestamp"], errors="raise")
        if stamps.dt.tz is None:
            raise ValueError(f"{label} source timestamps must be timezone-aware")
        if stamps.duplicated().any():
            raise ValueError(f"{label} source contains duplicate timestamps")
        prices = pd.to_numeric(frame["close"], errors="coerce")
        if prices.isna().any() or (prices <= 0).any():
            raise ValueError(f"{label} source contains invalid close prices")
    left = primary[["timestamp", "close"]].rename(columns={"close": "primary_close"})
    right = secondary[["timestamp", "close"]].rename(columns={"close": "secondary_close"})
    left["timestamp"] = pd.to_datetime(left["timestamp"], utc=True)
    right["timestamp"] = pd.to_datetime(right["timestamp"], utc=True)
    out = left.merge(right, on="timestamp", how="inner")
    out["deviation_bps"] = (
        (out["primary_close"] - out["secondary_close"]).abs()
        / out[["primary_close", "secondary_close"]].mean(axis=1)
        * 10_000
    )
    return out


def apply_equity_adjustments(frame: pd.DataFrame) -> pd.DataFrame:
    """Deprecated reconstruction helper; prefer _apply_provider_equity_adjustment.

    It scales OHLC by the split factor only, then subtracts dividends from the
    adjusted close, so the four adjusted prices no longer share one basis.
    Kept because tests/test_historical_data.py pins the behaviour; production
    paths consume the provider adjusted close instead.
    """

    out = frame.copy().sort_values("timestamp")
    split = pd.to_numeric(out.get("split_factor", 1.0), errors="coerce").fillna(1.0)
    cumulative = split.iloc[::-1].cumprod().iloc[::-1] / split
    for column in ("open", "high", "low", "close"):
        out[f"adjusted_{column}"] = out[column] / cumulative
    dividends = pd.to_numeric(out.get("dividend", 0.0), errors="coerce").fillna(0.0)
    out["adjusted_close"] = out["adjusted_close"] - dividends
    out["adjustment_factor"] = out["adjusted_close"] / out["close"]
    return out


def _apply_provider_equity_adjustment(
    frame: pd.DataFrame, instrument: InstrumentConfig,
) -> pd.DataFrame:
    """Scale OHLC by the provider adjusted-close factor, keeping raw columns.

    This is the same price basis as ``load_bars(adjusted=True)`` for equities.
    ``apply_equity_adjustments`` (plural) reconstructs factors from split and
    dividend columns; this function consumes an already provider-adjusted close
    and never re-derives corporate actions.
    """

    out = frame.copy()
    if (instrument.asset_class == "equity" and "adjusted_close" in out.columns
            and "close" in out.columns):
        factor = out["adjusted_close"] / out["close"]
        for column in ("open", "high", "low", "close"):
            out[f"unadjusted_{column}"] = out[column]
            out[column] = out[column] * factor
        out["adjustment_factor"] = factor
    return out


def select_completed_bars(
    raw: pd.DataFrame,
    instrument: InstrumentConfig,
    timeframe: str,
    source: str,
    *,
    now: datetime | None = None,
    completed_only: bool = True,
) -> tuple[pd.DataFrame, dict]:
    """Normalize, count rejects, adjust, then keep completed bars.

    Shared entry for batch snapshots and scripts so completeness, quarantine
    accounting and the adjusted price basis cannot drift between callers.
    """

    normalized = normalize_bars(raw, instrument, timeframe, source, now=now)
    clean = normalized.clean
    incomplete_mask = ~clean["is_complete"].astype(bool)
    used = clean.loc[~incomplete_mask].copy() if completed_only else clean.copy()
    used = _apply_provider_equity_adjustment(used, instrument)
    finite = used[["open", "high", "low", "close"]].apply(pd.to_numeric, errors="coerce")
    bad_factor = ~pd.Series(
        pd.notna(finite).all(axis=1) & (finite.abs() != float("inf")).all(axis=1),
        index=used.index,
    )
    factor_rejects = int(bad_factor.sum())
    used = used.loc[~bad_factor].copy()
    volume_missing = int(used["volume"].isna().sum()) if "volume" in used.columns else 0
    counts = {
        "duplicate_count": int(normalized.duplicate_count),
        "ohlc_anomaly_count": int(normalized.ohlc_anomaly_count),
        "conflicting_duplicate_count": int(normalized.conflicting_duplicate_count),
        "quarantine_count": int(len(normalized.quarantine)),
        "volume_missing_count": volume_missing,
        "partial_rows": int(incomplete_mask.sum()),
        "adjustment_reject_count": factor_rejects,
    }
    return used, counts


def build_back_adjusted_continuous(frame: pd.DataFrame) -> pd.DataFrame:
    required = {"timestamp", "contract", "open", "high", "low", "close"}
    if not required.issubset(frame):
        raise ValueError(f"missing futures columns: {sorted(required - set(frame))}")
    out = frame.copy().sort_values("timestamp").reset_index(drop=True)
    out["roll_flag"] = out["contract"].ne(out["contract"].shift())
    out.loc[0, "roll_flag"] = False
    adjustment = 0.0
    offsets = np.zeros(len(out))
    for index in range(len(out) - 1, 0, -1):
        if out.loc[index, "roll_flag"]:
            adjustment += out.loc[index, "close"] - out.loc[index - 1, "close"]
        offsets[:index] += 0 if not out.loc[index, "roll_flag"] else (
            out.loc[index, "close"] - out.loc[index - 1, "close"]
        )
    for column in ("open", "high", "low", "close"):
        out[column] = out[column] + offsets
    out["continuous_method"] = "back_adjusted_difference"
    return out


def resample_ohlcv_session(frame: pd.DataFrame, timeframe: str, *, session_timezone: str,
                           close_hour: int = 17) -> pd.DataFrame:
    """Aggregate bars on a provider-defined local trading-day boundary.

    This is used only when a provider does not expose the requested bar size.
    """
    if timeframe.upper() != "H4":
        raise ValueError(f"unsupported derived timeframe: {timeframe}")
    out = frame.copy()
    stamp_col = "timestamp" if "timestamp" in out else "time"
    stamps = pd.to_datetime(out[stamp_col], utc=True, errors="raise")
    local = stamps.dt.tz_convert(session_timezone)
    bucket = (local - pd.Timedelta(hours=close_hour)).dt.floor("4h") + pd.Timedelta(hours=close_hour)
    out["_bucket"] = bucket.dt.tz_convert("UTC")
    out["_source_count"] = 1
    aggregation = {"open": "first", "high": "max", "low": "min", "close": "last", "_source_count": "sum"}
    if "volume" in out:
        aggregation["volume"] = "sum"
    if "adjusted_close" in out:
        aggregation["adjusted_close"] = "last"
    if "is_complete" in out:
        aggregation["is_complete"] = "all"
    result = out.sort_values(stamp_col).groupby("_bucket", as_index=False).agg(aggregation).rename(columns={"_bucket": "timestamp"})
    result["is_complete"] = result["is_complete"].astype(bool) & result["_source_count"].eq(4) if "is_complete" in result else result["_source_count"].eq(4)
    result = result.drop(columns=["_source_count"])
    return result
