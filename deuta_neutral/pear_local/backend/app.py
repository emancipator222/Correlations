"""
FastAPI application entrypoint for the local pair-trading toolkit.

The API mirrors an Agent-Pear style workflow with endpoints for refreshing
cached data, inspecting metrics, and running the beta-neutral strategy
backtest. A small CLI wrapper is also provided to bootstrap data on Windows.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from typing import Optional

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from . import metrics
from .backtest import run_backtest
from .data import load_or_fetch_klines, merge_two_symbols
from .schemas import (
    BacktestResponse,
    MetricsResponse,
    PairModel,
    PairsResponse,
    SymbolsResponse,
    TradesResponse,
)
from .utils import (
    BACKEND_DIR,
    DEFAULT_SYMBOLS,
    PROJECT_ROOT,
    generate_pairs,
    get_logger,
)

logger = get_logger()

app = FastAPI(title="Pear Local Analytics", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5500",
        "http://localhost:5500",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "*",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _prepare_pair_context(
    symbol_a: str,
    symbol_b: str,
    lookback: int,
    beta_method: str,
) -> tuple[pd.DataFrame, pd.Series, pd.Series, pd.Series, dict]:
    """
    Load pair data and compute beta/spread/zscore plus headline metrics.
    """
    df = merge_two_symbols(symbol_a, symbol_b)
    if df.empty:
        raise HTTPException(status_code=404, detail="No overlapping klines found.")

    series_a = df["close_A"]
    series_b = df["close_B"]
    beta_method = beta_method.lower()
    if beta_method not in {"ols", "kalman"}:
        raise HTTPException(status_code=400, detail="beta_method must be 'ols' or 'kalman'.")

    if beta_method == "kalman":
        beta_series = metrics.kalman_beta(series_a, series_b)
    else:
        beta_series, _ = metrics.hedge_ratio_ols(series_a, series_b, lookback=lookback)

    spread = metrics.compute_spread(series_a, series_b, beta_series)
    zscore = metrics.rolling_zscore(spread, lookback=lookback)
    stats = metrics.compute_agent_stats(
        series_a, series_b, lookback=lookback, beta_method=beta_method, beta_series=beta_series
    )
    return df, beta_series, spread, zscore, stats


def refresh_all_symbols(force: bool = True) -> list[str]:
    """
    Download (or refresh) the cache for the default universe.
    """
    refreshed: list[str] = []
    for symbol in DEFAULT_SYMBOLS:
        logger.info("Refreshing %s (force=%s)", symbol, force)
        load_or_fetch_klines(symbol, force=force)
        refreshed.append(symbol)
    return refreshed


@app.get("/api/symbols", response_model=SymbolsResponse)
def get_symbols() -> SymbolsResponse:
    """Return the fixed 10-symbol universe."""
    return SymbolsResponse(symbols=DEFAULT_SYMBOLS)


@app.get("/api/pairs", response_model=PairsResponse)
def get_pairs(max_pairs: int = Query(default=10, ge=1, le=45)) -> PairsResponse:
    """Return the deterministically generated pair list."""
    pairs = [PairModel(A=a, B=b) for a, b in generate_pairs(DEFAULT_SYMBOLS, max_pairs=max_pairs)]
    return PairsResponse(pairs=pairs)


@app.post("/api/refresh")
def api_refresh(force: bool = Query(default=True)) -> dict:
    """
    Refresh the cached klines for every symbol in the universe.
    """
    refreshed = refresh_all_symbols(force=force)
    return {"status": "ok", "symbols": refreshed}


@app.get("/api/metrics", response_model=MetricsResponse)
def api_metrics(
    A: str,
    B: str,
    lookback: int = Query(default=200, ge=50, le=1000),
    beta_method: str = Query(default="ols"),
) -> MetricsResponse:
    """Compute the Agent-Pear metrics for the selected pair."""
    df, beta_series, _, _, stats = _prepare_pair_context(A, B, lookback, beta_method)
    response_payload = {
        "A": A,
        "B": B,
        "lookback": lookback,
        "beta_method": beta_method.lower(),
        **stats,
    }
    return MetricsResponse(**response_payload)


@app.get("/api/backtest", response_model=BacktestResponse)
def api_backtest(
    A: str,
    B: str,
    lookback: int = Query(default=200, ge=50, le=1000),
    beta_method: str = Query(default="ols"),
    capital: float = Query(default=10_000, gt=0),
    z_enter: float = Query(default=2.0, gt=0),
    z_exit: float = Query(default=0.0),
    fees_bps: float = Query(default=2.0, ge=0),
    slippage_bps: float = Query(default=1.0, ge=0),
    max_holding_hours: int = Query(default=168, ge=1),
    stop_z: Optional[float] = Query(default=None, ge=0),
) -> BacktestResponse:
    """Run the beta-neutral backtest for a pair."""
    df, beta_series, spread, zscore, stats = _prepare_pair_context(A, B, lookback, beta_method)
    spread_mean = spread.rolling(lookback, min_periods=10).mean()

    def _series_payload(series: pd.Series) -> list[dict]:
        data: list[dict] = []
        for ts, value in zip(df["open_time"], series):
            if pd.isna(value):
                continue
            data.append({"timestamp": ts.isoformat(), "value": float(value)})
        return data

    result = run_backtest(
        df,
        beta_series_or_float=beta_series,
        z_series=zscore,
        capital=capital,
        z_enter=z_enter,
        z_exit=z_exit,
        fees_bps=fees_bps,
        slippage_bps=slippage_bps,
        max_holding_hours=max_holding_hours,
        stop_z=stop_z,
    )

    payload = {
        "A": A,
        "B": B,
        "lookback": lookback,
        "beta_method": beta_method.lower(),
        "params": {
            "capital": capital,
            "z_enter": z_enter,
            "z_exit": z_exit,
            "fees_bps": fees_bps,
            "slippage_bps": slippage_bps,
            "max_holding_hours": max_holding_hours,
            "stop_z": stop_z,
        },
        "stats": result["stats"],
        "trades": result["trades"],
        "equity_curve": result["equity_curve"],
        "spread_series": _series_payload(spread),
        "spread_mean_series": _series_payload(spread_mean),
        "zscore_series": _series_payload(zscore),
    }
    return BacktestResponse(**payload)


@app.get("/api/trades", response_model=TradesResponse)
def api_trades(
    A: str,
    B: str,
    lookback: int = Query(default=200, ge=50, le=1000),
    beta_method: str = Query(default="ols"),
    capital: float = Query(default=10_000, gt=0),
    z_enter: float = Query(default=2.0, gt=0),
    z_exit: float = Query(default=0.0),
    fees_bps: float = Query(default=2.0, ge=0),
    slippage_bps: float = Query(default=1.0, ge=0),
    max_holding_hours: int = Query(default=168, ge=1),
    stop_z: Optional[float] = Query(default=None, ge=0),
) -> TradesResponse:
    """
    Convenience endpoint that returns the backtest trade blotter.
    """
    df, beta_series, _, zscore, _ = _prepare_pair_context(A, B, lookback, beta_method)
    result = run_backtest(
        df,
        beta_series_or_float=beta_series,
        z_series=zscore,
        capital=capital,
        z_enter=z_enter,
        z_exit=z_exit,
        fees_bps=fees_bps,
        slippage_bps=slippage_bps,
        max_holding_hours=max_holding_hours,
        stop_z=stop_z,
    )
    return TradesResponse(A=A, B=B, trades=result["trades"])


def _run_health_check_script() -> bool:
    """
    Execute the data health validation script and return success status.
    """
    script_path = PROJECT_ROOT / "scripts" / "validate_data_health.py"
    logger.info("Running data health validation: %s", script_path)
    result = subprocess.run(
        [sys.executable, str(script_path)],
        cwd=PROJECT_ROOT,
        check=False,
    )
    return result.returncode == 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Pear Local backend utilities.")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("refresh")
    args = parser.parse_args()

    if args.command == "refresh":
        refresh_all_symbols(force=True)
        success = _run_health_check_script()
        if success:
            print("GREEN: Data health checks passed.")
        else:
            print("RED: Data health checks failed.", file=sys.stderr)
            sys.exit(1)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
