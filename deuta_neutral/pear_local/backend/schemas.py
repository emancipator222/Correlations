"""
Pydantic schemas for FastAPI responses and query validation.
"""

from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class SymbolsResponse(BaseModel):
    symbols: List[str]


class PairModel(BaseModel):
    A: str
    B: str


class PairsResponse(BaseModel):
    pairs: List[PairModel]


class MetricsResponse(BaseModel):
    symbol_a: str = Field(..., alias="A")
    symbol_b: str = Field(..., alias="B")
    lookback: int
    beta_method: str
    pearson_corr: float
    cointegration_pvalue: float
    beta_last: float
    spread_last: float
    zscore_now: float
    zscore_mean: float
    zscore_std: float
    spread_volatility: float
    half_life_hours: float

    class Config:
        populate_by_name = True


class TradeEntry(BaseModel):
    direction: str
    entry_time: str
    exit_time: str
    entry_z: float
    exit_z: float
    beta: float
    pnl: float
    pnl_pct: float
    duration_hours: float


class BacktestStats(BaseModel):
    total_return: float
    cagr: float
    max_drawdown: float
    sharpe: float
    trades: int
    win_rate: Optional[float]
    avg_trade: float
    median_trade: float
    exposure_time_pct: float
    profit_factor: float
    pnl_after_costs: float


class EquityPoint(BaseModel):
    timestamp: str
    equity: float


class SeriesPoint(BaseModel):
    timestamp: str
    value: float


class BacktestResponse(BaseModel):
    symbol_a: str = Field(..., alias="A")
    symbol_b: str = Field(..., alias="B")
    lookback: int
    beta_method: str
    params: dict
    stats: BacktestStats
    trades: List[TradeEntry]
    equity_curve: List[EquityPoint]
    spread_series: List[SeriesPoint]
    spread_mean_series: List[SeriesPoint]
    zscore_series: List[SeriesPoint]

    class Config:
        populate_by_name = True


class TradesResponse(BaseModel):
    symbol_a: str = Field(..., alias="A")
    symbol_b: str = Field(..., alias="B")
    trades: List[TradeEntry]

    class Config:
        populate_by_name = True
