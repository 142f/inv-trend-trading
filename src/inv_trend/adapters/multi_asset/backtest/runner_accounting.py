"""Valuation and carry-cost accounting for the multi-asset backtester.

Single responsibility: price a fill, mark positions to market, accrue carry
costs and compute terminal PnL.  These methods are mixed into the runner so
accounting rules can be read (and unit-tested) apart from order execution.
"""

from __future__ import annotations

from typing import Mapping

import numpy as np
import pandas as pd

from ..models.domain import SHORT, PortfolioState


class AccountAccountingMixin:
    """Equity marking and cost accrual mixed into TurtleBacktester."""

    def _mark_equity_at_open(
        self,
        cash: float,
        state: PortfolioState,
        prices_at_open: Mapping[str, float],
    ) -> float:
        equity = cash
        for symbol, position in state.positions.items():
            price = prices_at_open.get(symbol)
            spec = self.specs.get(symbol)
            if price is None or spec is None:
                continue
            if self.cash_model == "cash":
                equity += position.market_value(price, spec.point_value)
            else:
                equity += position.unrealized_pnl(price, spec.point_value)
        return float(equity)

    def _causal_prices_at_open(self, date: pd.Timestamp) -> dict[str, float]:
        """Price every asset causally for fill-time portfolio risk checks.

        A symbol trading on ``date`` uses its opening price.  A closed market
        uses the last completed close strictly before ``date`` so an existing
        position cannot disappear from portfolio risk and leverage totals.
        """

        if self._event_active is not None:
            return dict(self._known_prices)
        prices: dict[str, float] = {}
        for symbol in self.specs:
            current = self.market_data.row_at_date(symbol, date)
            if current is not None:
                price = float(current["open"])
            else:
                previous = self.market_data.row_at_previous(symbol, date)
                if previous is None:
                    continue
                price = float(previous["close"])
            if np.isfinite(price) and price > 0:
                prices[symbol] = price
        return prices

    def _price_slippage_enabled(self):
        return self.execution_policy is not None and self.execution_policy.price_slippage

    def _execution_price(self, order, reference, spec):
        if not self._price_slippage_enabled():
            return reference
        direction = order.side if order.action in {"open", "add"} else -order.side
        return reference * (1 + direction * spec.slippage_bps / 10000.)

    def _gross_notional(self, state):
        return float(sum(abs(position.total_qty*self._known_prices.get(symbol,position.avg_entry_price)
                         *self.specs[symbol].point_value) for symbol,position in state.positions.items()))

    def _accrue_calendar_cost(self, when, cash, state):
        policy = self.execution_policy
        if policy is None or not policy.charge_calendar_carry:
            return cash
        for symbol, position in state.positions.items():
            spec = self.specs[symbol]
            rate = policy.financing_bps_per_year/10000.
            if position.side == SHORT:
                rate += policy.short_borrow_bps_per_year/10000.
            mark = self._known_prices.get(symbol,position.avg_entry_price)
            for unit_index, unit in enumerate(position.units):
                key = (symbol,unit.entry_time,unit_index)
                previous = self._carry_clock.get(key,unit.entry_time)
                years = max(0.,(when-pd.Timestamp(previous)).total_seconds())/(365.2425*86400)
                cost = abs(unit.qty*mark*spec.point_value)*rate*years
                unit.carry_cost += cost
                cash -= cost
                self._carry_clock[key] = when
        return cash

    def _apply_carry_costs(
        self,
        date: pd.Timestamp,
        cash: float,
        state: PortfolioState,
    ) -> float:
        for symbol, position in state.positions.items():
            spec = self.specs[symbol]
            row = self._row_at_event(symbol, date)
            if row is None:
                continue
            price = float(row["close"])
            notional = abs(position.total_qty * price * spec.point_value)
            if spec.funding_rate_column and spec.funding_rate_column in row:
                rate = float(row[spec.funding_rate_column])
                if np.isfinite(rate):
                    cash -= position.side * notional * rate
                    for unit in position.units:
                        unit.carry_cost += position.side * unit.qty * price * spec.point_value * rate
            if (
                position.side == SHORT
                and spec.borrow_rate_column
                and spec.borrow_rate_column in row
            ):
                rate = float(row[spec.borrow_rate_column])
                if np.isfinite(rate):
                    cash -= notional * rate
                    for unit in position.units:
                        unit.carry_cost += unit.qty * price * spec.point_value * rate
        return cash

    def _mark_equity(
        self,
        date: pd.Timestamp,
        cash: float,
        state: PortfolioState,
    ) -> float:
        equity = cash
        for symbol, position in state.positions.items():
            spec = self.specs[symbol]
            try:
                price = (self._known_prices[symbol] if self._event_active is not None
                         else self.market_data.last_price_on_or_before(date, symbol, "close"))
            except KeyError:
                continue
            if self.cash_model == "cash":
                equity += position.market_value(price, spec.point_value)
            else:
                equity += position.unrealized_pnl(price, spec.point_value)
        return float(equity)

    def _terminal_unrealized_pnl(
        self,
        date: pd.Timestamp,
        state: PortfolioState,
    ) -> float:
        total = 0.0
        for symbol, position in state.positions.items():
            spec = self.specs[symbol]
            try:
                price = (self._known_prices[symbol] if self._event_active is not None
                         else self.market_data.last_price_on_or_before(date, symbol, "close"))
            except KeyError:
                continue
            total += position.unrealized_pnl(price, spec.point_value)
        return float(total)


__all__ = ["AccountAccountingMixin"]
