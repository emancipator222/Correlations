"""
Beta-neutral Z-score strategy backtest.

This module implements a lightweight trading simulator inspired by Agent-Pear.
It focuses on deterministic sizing, fee modelling, and trade bookkeeping on an
hourly grid that matches the Binance klines.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import List, Sequence

import numpy as np
import pandas as pd


@dataclass(slots=True)
class TradeRecord:
    """Metadata for a completed trade."""

    direction: str
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    entry_z: float
    exit_z: float
    beta: float
    pnl: float
    pnl_pct: float
    duration_hours: float

    def to_dict(self) -> dict:
        return {
            "direction": self.direction,
            "entry_time": self.entry_time.isoformat(),
            "exit_time": self.exit_time.isoformat(),
            "entry_z": float(self.entry_z),
            "exit_z": float(self.exit_z),
            "beta": float(self.beta),
            "pnl": float(self.pnl),
            "pnl_pct": float(self.pnl_pct),
            "duration_hours": float(self.duration_hours),
        }


def _beta_value(
    beta_series_or_float: pd.Series | float | int, timestamp: pd.Timestamp
) -> float:
    if isinstance(beta_series_or_float, pd.Series):
        value = beta_series_or_float.loc[:timestamp].dropna()
        if value.empty:
            return float("nan")
        return float(value.iloc[-1])
    return float(beta_series_or_float)


def _position_sizes(
    price_a: float, price_b: float, beta: float, capital: float
) -> tuple[float, float, float]:
    """
    Compute signed quantities for A and B that achieve ~beta neutrality.
    """
    denom = abs(price_a) + abs(beta) * abs(price_b)
    if denom == 0:
        return 0.0, 0.0, 0.0
    units = capital / denom
    qty_a = units
    qty_b = units * beta
    gross = abs(qty_a * price_a) + abs(qty_b * price_b)
    return qty_a, qty_b, gross


def _calc_drawdown(equity_curve: Sequence[float]) -> float:
    peaks = np.maximum.accumulate(equity_curve)
    drawdowns = 1 - np.divide(equity_curve, peaks, out=np.ones_like(peaks), where=peaks != 0)
    return float(drawdowns.max())


def _sharpe(hourly_returns: pd.Series) -> float:
    if hourly_returns.empty:
        return float("nan")
    mean = hourly_returns.mean()
    std = hourly_returns.std(ddof=0)
    if std == 0 or np.isnan(std):
        return float("nan")
    annualiser = np.sqrt(24 * 365)
    return float((mean / std) * annualiser)


def run_backtest(
    df: pd.DataFrame,
    beta_series_or_float: pd.Series | float,
    z_series: pd.Series,
    capital: float = 10_000,
    z_enter: float = 2.0,
    z_exit: float = 0.0,
    fees_bps: float = 2.0,
    slippage_bps: float = 1.0,
    max_holding_hours: int = 168,
    stop_z: float | None = None,
) -> dict:
    """
    Execute the beta-neutral z-score backtest and return trades/KPIs.
    """
    if df.empty:
        raise ValueError("Backtest DataFrame is empty.")

    prices = df.reset_index(drop=True)
    z_aligned = z_series.reindex(prices.index)
    if isinstance(beta_series_or_float, (float, int)):
        beta_aligned: pd.Series | float = float(beta_series_or_float)
    else:
        beta_series = beta_series_or_float.copy()
        if beta_series.index.equals(prices.index):
            beta_series.index = prices["open_time"]
        else:
            beta_series = beta_series.reindex(prices["open_time"])
        beta_aligned = beta_series

    equity = capital
    equity_points: list[dict] = []
    trades: List[TradeRecord] = []
    position: dict | None = None
    fee_rate = (fees_bps + slippage_bps) / 10_000.0
    exposure_hours = 0.0
    prev_timestamp: pd.Timestamp | None = None

    for idx, row in prices.iterrows():
        timestamp = row["open_time"]
        price_a = float(row["close_A"])
        price_b = float(row["close_B"])
        z_val = float(z_aligned.iloc[idx]) if not pd.isna(z_aligned.iloc[idx]) else float("nan")
        beta_val = (
            _beta_value(beta_aligned, timestamp)
            if not isinstance(beta_aligned, (float, int))
            else float(beta_aligned)
        )

        if prev_timestamp is not None and position is not None:
            delta_hours = (timestamp - prev_timestamp).total_seconds() / 3600.0
            exposure_hours += max(delta_hours, 0.0)

        if position is not None:
            elapsed_hours = (
                timestamp - position["entry_time"]
            ).total_seconds() / 3600.0
            pnl = (
                (price_a - position["entry_price_a"]) * position["qty_a"]
                + (price_b - position["entry_price_b"]) * position["qty_b"]
            )
            running_equity = equity + pnl

            exit_signal = False
            if position["direction"] == "short" and z_val <= z_exit:
                exit_signal = True
            elif position["direction"] == "long" and z_val >= -z_exit:
                exit_signal = True

            if stop_z is not None and not math.isnan(z_val):
                if abs(z_val) >= stop_z and abs(z_val) > abs(position["entry_z"]):
                    exit_signal = True

            if elapsed_hours >= max_holding_hours:
                exit_signal = True

            if exit_signal and not math.isnan(z_val):
                exit_costs = fee_rate * (
                    abs(position["qty_a"] * price_a) + abs(position["qty_b"] * price_b)
                )
                trade_pnl = pnl - exit_costs
                trade = TradeRecord(
                    direction=position["direction"],
                    entry_time=position["entry_time"],
                    exit_time=timestamp,
                    entry_z=position["entry_z"],
                    exit_z=z_val,
                    beta=position["beta"],
                    pnl=float(trade_pnl),
                    pnl_pct=float(trade_pnl / capital),
                    duration_hours=elapsed_hours,
                )
                trades.append(trade)
                equity = running_equity - exit_costs
                position = None
            else:
                equity = running_equity

        if position is None and not math.isnan(z_val) and not math.isnan(beta_val):
            enter = None
            if z_val >= z_enter:
                enter = "short"
            elif z_val <= -z_enter:
                enter = "long"

            if enter is not None:
                qty_a, qty_b_raw, gross = _position_sizes(price_a, price_b, beta_val, capital)
                if gross == 0:
                    continue
                if enter == "short":
                    qty_a = -qty_a
                    qty_b = qty_b_raw
                else:
                    qty_b = -qty_b_raw
                entry_costs = fee_rate * (abs(qty_a * price_a) + abs(qty_b * price_b))
                equity -= entry_costs
                position = {
                    "direction": enter,
                    "entry_time": timestamp,
                    "entry_price_a": price_a,
                    "entry_price_b": price_b,
                    "qty_a": qty_a,
                    "qty_b": qty_b,
                    "beta": beta_val,
                    "entry_z": z_val,
                }

        equity_points.append({"timestamp": timestamp.isoformat(), "equity": float(equity)})
        prev_timestamp = timestamp

    equity_series = pd.Series([pt["equity"] for pt in equity_points])
    total_return = float(equity_series.iloc[-1] / capital - 1)
    if len(prices) > 1:
        hours_elapsed = (
            prices["open_time"].iloc[-1] - prices["open_time"].iloc[0]
        ).total_seconds() / 3600.0
    else:
        hours_elapsed = 0.0
    years = hours_elapsed / (24 * 365) if hours_elapsed > 0 else 0.0
    cagr = (
        float((equity_series.iloc[-1] / capital) ** (1 / years) - 1)
        if years > 0
        else float("nan")
    )
    hourly_returns = equity_series.pct_change().dropna()
    max_dd = _calc_drawdown(equity_series.to_numpy()) if len(equity_series) > 1 else 0.0
    sharpe = _sharpe(hourly_returns)

    total_trades = len(trades)
    pnl_values = [trade.pnl for trade in trades]
    wins = [pnl for pnl in pnl_values if pnl > 0]
    losses = [pnl for pnl in pnl_values if pnl < 0]
    win_rate = float(len(wins) / total_trades) if total_trades else float("nan")
    avg_trade = float(np.mean(pnl_values)) if pnl_values else 0.0
    median_trade = float(np.median(pnl_values)) if pnl_values else 0.0
    profit_factor = float(sum(wins) / abs(sum(losses))) if losses else float("inf")
    exposure_pct = float((exposure_hours / hours_elapsed) * 100) if hours_elapsed > 0 else 0.0
    pnl_after_costs = float(equity_series.iloc[-1] - capital)

    return {
        "equity_curve": equity_points,
        "trades": [trade.to_dict() for trade in trades],
        "stats": {
            "total_return": total_return,
            "cagr": cagr,
            "max_drawdown": max_dd,
            "sharpe": sharpe,
            "trades": total_trades,
            "win_rate": win_rate,
            "avg_trade": avg_trade,
            "median_trade": median_trade,
            "exposure_time_pct": exposure_pct,
            "profit_factor": profit_factor,
            "pnl_after_costs": pnl_after_costs,
        },
    }
