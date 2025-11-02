"""
Data ingestion and caching utilities for Binance 1h spot klines.

The module downloads and caches historical candle data for the fixed USDT
universe. Data is paginated safely, deduplicated, and written to disk in a
JSON format that is deterministic to simplify reproducibility.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List

import httpx
import pandas as pd

from .utils import (
    CACHE_DIR,
    ensure_directory,
    get_logger,
    utc_from_ms,
    utc_now_ms,
)

BINANCE_BASE_URL = "https://api.binance.com"
KLINES_ENDPOINT = "/api/v3/klines"
DEFAULT_INTERVAL = "1h"
HOURS_PER_DAY = 24
MAX_LIMIT = 1000
INTERVAL_TO_MS: Dict[str, int] = {
    "1h": 60 * 60 * 1000,
}

logger = get_logger()


@dataclass(slots=True)
class CandleRecord:
    """Lightweight representation of a single kline payload."""

    open_time: datetime
    close_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

    def to_dict(self) -> dict:
        """Serialise the candle record into JSON-friendly primitives."""
        return {
            "open_time": self.open_time.isoformat(),
            "close_time": self.close_time.isoformat(),
            "open": float(self.open),
            "high": float(self.high),
            "low": float(self.low),
            "close": float(self.close),
            "volume": float(self.volume),
        }


def _request_with_retry(client: httpx.Client, params: dict) -> list:
    """Execute a GET request with retry/backoff for Binance rate limits."""
    attempt = 0
    delay = 1.0
    max_attempts = 6

    while attempt < max_attempts:
        response = client.get(KLINES_ENDPOINT, params=params)
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            wait_time = float(retry_after) if retry_after else delay
            logger.warning(
                "HTTP 429 from Binance for %s; backing off %.2f seconds",
                params.get("symbol"),
                wait_time,
            )
            time.sleep(wait_time)
            attempt += 1
            delay *= 1.5
            continue
        response.raise_for_status()
        return response.json()

    raise RuntimeError("Exceeded retry attempts while fetching klines.")


def _parse_klines(payload: Iterable[list]) -> List[CandleRecord]:
    """Parse raw kline payloads into structured candle records."""
    candles: List[CandleRecord] = []
    for entry in payload:
        if len(entry) < 7:
            continue
        open_time_ms = int(entry[0])
        close_time_ms = int(entry[6])
        candles.append(
            CandleRecord(
                open_time=utc_from_ms(open_time_ms),
                close_time=utc_from_ms(close_time_ms),
                open=float(entry[1]),
                high=float(entry[2]),
                low=float(entry[3]),
                close=float(entry[4]),
                volume=float(entry[5]),
            )
        )
    return candles


def fetch_klines(
    symbol: str, days: int = 365, interval: str = DEFAULT_INTERVAL
) -> pd.DataFrame:
    """
    Download hourly klines for the requested *symbol*.

    The function paginates using Binance's `startTime` and `endTime` parameters,
    respects the exchange's rate-limiting headers, and returns a clean
    DataFrame indexed by UTC timestamps.
    """
    if interval not in INTERVAL_TO_MS:
        raise ValueError(f"Unsupported interval '{interval}'.")

    ensure_directory(CACHE_DIR)
    end_ms = utc_now_ms()
    window_ms = INTERVAL_TO_MS[interval]
    start_ms = end_ms - days * HOURS_PER_DAY * window_ms
    limit_window_ms = window_ms * MAX_LIMIT

    payload: list = []
    params = {
        "symbol": symbol.upper(),
        "interval": interval,
        "limit": MAX_LIMIT,
    }

    with httpx.Client(base_url=BINANCE_BASE_URL, timeout=30.0) as client:
        current_start = start_ms
        while current_start < end_ms:
            current_end = min(current_start + limit_window_ms, end_ms)
            params.update({"startTime": current_start, "endTime": current_end})
            data = _request_with_retry(client, params)
            if not data:
                break
            payload.extend(data)
            last_open = int(data[-1][0])
            current_start = last_open + window_ms
            if current_start <= last_open:
                current_start = last_open + window_ms

    candles = _parse_klines(payload)
    if not candles:
        return pd.DataFrame(
            columns=[
                "open_time",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "close_time",
            ]
        )

    records = [candle.to_dict() for candle in candles]
    df = pd.DataFrame(records)
    df = df.drop_duplicates(subset="open_time")
    df = df.sort_values("open_time").reset_index(drop=True)
    df["open_time"] = pd.to_datetime(df["open_time"], utc=True)
    df["close_time"] = pd.to_datetime(df["close_time"], utc=True)
    numeric_cols = ["open", "high", "low", "close", "volume"]
    df[numeric_cols] = df[numeric_cols].astype(float)
    return df


def _cache_path(symbol: str, interval: str = DEFAULT_INTERVAL) -> Path:
    """Return the cache file path for a given symbol and interval."""
    symbol_clean = symbol.upper()
    return CACHE_DIR / f"klines_{symbol_clean}_{interval}.json"


def _load_cache(path: Path) -> pd.DataFrame | None:
    """Load cached klines from disk if available."""
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as f:
        payload = json.load(f)
    df = pd.DataFrame(payload)
    if df.empty:
        return df
    df["open_time"] = pd.to_datetime(df["open_time"], utc=True)
    df["close_time"] = pd.to_datetime(df["close_time"], utc=True)
    numeric_cols = ["open", "high", "low", "close", "volume"]
    df[numeric_cols] = df[numeric_cols].astype(float)
    return df.sort_values("open_time").reset_index(drop=True)


def _write_cache(path: Path, df: pd.DataFrame) -> None:
    """Persist klines DataFrame to disk as JSON records."""
    ensure_directory(path.parent)
    records = []
    for row in df.itertuples(index=False):
        records.append(
            {
                "open_time": row.open_time.isoformat(),
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
                "volume": float(row.volume),
                "close_time": row.close_time.isoformat(),
            }
        )
    with path.open("w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, separators=(",", ":"))


def load_or_fetch_klines(symbol: str, force: bool = False) -> pd.DataFrame:
    """
    Load cached klines for *symbol*, downloading them if necessary.

    Parameters
    ----------
    symbol:
        Symbol to load (e.g. ``BTCUSDT``). Case-insensitive.
    force:
        When ``True`` the cache is refreshed by downloading fresh klines.
    """
    path = _cache_path(symbol)
    if not force:
        cached = _load_cache(path)
        if cached is not None:
            return cached
    logger.info("Fetching klines for %s (force=%s)", symbol.upper(), force)
    df = fetch_klines(symbol=symbol)
    _write_cache(path, df)
    return df


def merge_two_symbols(symbol_a: str, symbol_b: str) -> pd.DataFrame:
    """
    Merge two symbol close series on the hourly timestamp.

    The function performs an inner join on ``open_time`` to guarantee that both
    legs of the pair share the same timestamp grid. Any rows containing missing
    values are dropped to keep downstream computations clean.
    """
    df_a = load_or_fetch_klines(symbol_a)
    df_b = load_or_fetch_klines(symbol_b)
    if df_a.empty or df_b.empty:
        raise ValueError("One or both symbols have no available klines.")

    merged = (
        df_a[["open_time", "close"]]
        .rename(columns={"close": "close_A"})
        .merge(
            df_b[["open_time", "close"]].rename(columns={"close": "close_B"}),
            on="open_time",
            how="inner",
        )
        .dropna()
    )
    merged["close_A"] = merged["close_A"].astype(float)
    merged["close_B"] = merged["close_B"].astype(float)
    merged = merged.sort_values("open_time").reset_index(drop=True)
    return merged
