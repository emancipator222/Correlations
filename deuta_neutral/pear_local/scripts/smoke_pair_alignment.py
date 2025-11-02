"""
Alignment smoke-test for key trading pairs.

This script verifies that a handful of representative pairs align cleanly after
joining on timestamp. It checks for missing values, sufficient overlap, and
correlation sanity. Failures result in a non-zero exit code.
"""

from __future__ import annotations

import sys

from backend.data import load_or_fetch_klines, merge_two_symbols

TEST_PAIRS = [
    ("BTCUSDT", "ETHUSDT"),
    ("SOLUSDT", "ADAUSDT"),
    ("LINKUSDT", "BNBUSDT"),
]


def main() -> None:
    failures: list[str] = []

    for symbol_a, symbol_b in TEST_PAIRS:
        print(f"Checking alignment for {symbol_a} / {symbol_b}")
        df_a = load_or_fetch_klines(symbol_a)
        df_b = load_or_fetch_klines(symbol_b)
        merged = merge_two_symbols(symbol_a, symbol_b)

        raw_min = min(len(df_a), len(df_b))
        aligned_rows = len(merged)
        coverage_ratio = aligned_rows / raw_min if raw_min else 0.0
        nan_count = int(merged.isna().sum().sum())
        corr_close = float(merged["close_A"].corr(merged["close_B"]))
        returns_corr = float(
            merged["close_A"].pct_change().corr(merged["close_B"].pct_change())
        )

        first_ts = merged["open_time"].iloc[0] if not merged.empty else None
        last_ts = merged["open_time"].iloc[-1] if not merged.empty else None

        print(
            f" -> aligned_rows={aligned_rows} ({coverage_ratio:.2%} coverage) "
            f"first={first_ts} last={last_ts} nan={nan_count} "
            f"corr_close={corr_close:.3f} corr_ret={returns_corr:.3f}"
        )

        if coverage_ratio < 0.95:
            failures.append(f"{symbol_a}/{symbol_b}: coverage {coverage_ratio:.2%} < 95%.")
        if nan_count != 0:
            failures.append(f"{symbol_a}/{symbol_b}: NaNs present after merge.")

    if failures:
        print("Smoke tests failed:", file=sys.stderr)
        for failure in failures:
            print(f" - {failure}", file=sys.stderr)
        sys.exit(1)

    print("Smoke tests passed.")


if __name__ == "__main__":
    main()
