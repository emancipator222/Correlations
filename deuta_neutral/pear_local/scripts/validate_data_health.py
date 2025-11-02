"""
Data quality validation for cached Binance klines.

This script inspects the cached files for the default symbol universe and
reports key metrics (row counts, coverage, gaps, duplicates) to ensure the
back-end has a clean foundation. Any failed checks result in a non-zero exit
code so the CLI can surface the error.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List

import pandas as pd

from backend.data import load_or_fetch_klines
from backend.utils import DEFAULT_SYMBOLS, OUTPUT_DIR, ensure_directory


def analyse_symbol(symbol: str) -> dict:
    df = load_or_fetch_klines(symbol)
    if df.empty:
        raise RuntimeError(f"No klines available for {symbol}.")

    df = df.sort_values("open_time").reset_index(drop=True)
    rows = len(df)
    start = df["open_time"].iloc[0]
    end = df["open_time"].iloc[-1]
    coverage_hours = (end - start).total_seconds() / 3600.0
    expected_rows = int(round(coverage_hours)) + 1 if coverage_hours > 0 else rows

    dupes = int(df["open_time"].duplicated().sum())
    deltas = df["open_time"].diff().dropna()
    one_hour = pd.Timedelta(hours=1)
    gap_deltas = deltas[deltas > one_hour]
    gap_hours = float(((gap_deltas - one_hour).sum() / one_hour)) if not gap_deltas.empty else 0.0
    pct_missing = (gap_hours / expected_rows * 100.0) if expected_rows else 0.0
    median_delta = (
        float(deltas.median().total_seconds() / 3600.0) if not deltas.empty else float("nan")
    )

    stats = {
        "symbol": symbol,
        "rows": rows,
        "start_utc": start.isoformat(),
        "end_utc": end.isoformat(),
        "expected_rows": expected_rows,
        "dupes": dupes,
        "gap_hours": gap_hours,
        "pct_missing": pct_missing,
        "median_delta_h": median_delta,
        "min_close": float(df["close"].min()),
        "max_close": float(df["close"].max()),
    }
    return stats


def main() -> None:
    ensure_directory(OUTPUT_DIR)
    report: List[dict] = []
    failures: List[str] = []

    for symbol in DEFAULT_SYMBOLS:
        try:
            stats = analyse_symbol(symbol)
        except Exception as exc:  # noqa: BLE001 - surface errors cleanly
            failures.append(f"{symbol}: {exc}")
            continue

        if stats["dupes"] != 0:
            failures.append(f"{stats['symbol']}: duplicates detected.")
        if stats["pct_missing"] > 0.5:
            failures.append(f"{stats['symbol']}: pct_missing {stats['pct_missing']:.3f}% > 0.5%.")
        if not pd.isna(stats["median_delta_h"]) and abs(stats["median_delta_h"] - 1.0) > 1e-3:
            failures.append(f"{stats['symbol']}: median delta {stats['median_delta_h']:.3f}h.")

        report.append(stats)

    output_path = OUTPUT_DIR / "data_health.csv"
    pd.DataFrame(report).to_csv(output_path, index=False)
    print(f"Data health report written to {output_path}")

    if failures:
        print("Data health checks failed:", file=sys.stderr)
        for failure in failures:
            print(f" - {failure}", file=sys.stderr)
        sys.exit(1)

    print("All data health checks passed.")


if __name__ == "__main__":
    main()
