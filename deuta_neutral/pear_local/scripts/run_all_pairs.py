"""
Batch metrics and backtest runner for all configured pairs.
"""

from __future__ import annotations

import math
import sys

import pandas as pd

from backend.backtest import run_backtest
from backend.metrics import (
    compute_agent_stats,
    compute_spread,
    hedge_ratio_ols,
    rolling_zscore,
)
from backend.data import merge_two_symbols
from backend.utils import DEFAULT_SYMBOLS, OUTPUT_DIR, ensure_directory, generate_pairs

LOOKBACK = 200
BETA_METHOD = "ols"
MAX_PAIRS = 10


def main() -> None:
    ensure_directory(OUTPUT_DIR)
    pairs = generate_pairs(DEFAULT_SYMBOLS, max_pairs=MAX_PAIRS)
    results: list[dict] = []

    for symbol_a, symbol_b in pairs:
        print(f"Processing {symbol_a} / {symbol_b}")
        df = merge_two_symbols(symbol_a, symbol_b)
        if df.empty:
            print(f" - skipped (no overlap)")
            continue

        beta_series, _ = hedge_ratio_ols(df["close_A"], df["close_B"], lookback=LOOKBACK)
        spread = compute_spread(df["close_A"], df["close_B"], beta_series)
        zscore = rolling_zscore(spread, lookback=LOOKBACK)
        stats = compute_agent_stats(
            df["close_A"],
            df["close_B"],
            lookback=LOOKBACK,
            beta_method=BETA_METHOD,
            beta_series=beta_series,
        )
        backtest = run_backtest(
            df,
            beta_series_or_float=beta_series,
            z_series=zscore,
        )

        summary = {
            "A": symbol_a,
            "B": symbol_b,
            "corr": stats["pearson_corr"],
            "pval": stats["cointegration_pvalue"],
            "beta_last": stats["beta_last"],
            "halflife": stats["half_life_hours"],
            "spread_vol": stats["spread_volatility"],
            "total_return": backtest["stats"]["total_return"],
            "cagr": backtest["stats"]["cagr"],
            "max_dd": backtest["stats"]["max_drawdown"],
            "sharpe": backtest["stats"]["sharpe"],
            "trades": backtest["stats"]["trades"],
            "win_rate": backtest["stats"]["win_rate"],
            "profit_factor": backtest["stats"]["profit_factor"],
        }
        results.append(summary)

    if not results:
        print("No results generated.", file=sys.stderr)
        sys.exit(1)

    df_out = pd.DataFrame(results)
    output_path = OUTPUT_DIR / "summary.csv"
    df_out.to_csv(output_path, index=False)
    print(f"Summary written to {output_path}")

    def stable_value(value: float | None, default: float) -> float:
        if value is None:
            return default
        if isinstance(value, float) and math.isnan(value):
            return default
        return value

    ranked = sorted(
        results,
        key=lambda item: (
            stable_value(item["pval"], float("inf")),
            -stable_value(item["sharpe"], float("-inf")),
            stable_value(item["max_dd"], float("inf")),
        ),
    )[:5]

    print("\nTop-5 pairs (pval ASC, sharpe DESC, max_dd ASC)")
    header = f"{'Pair':<18} {'pval':>8} {'sharpe':>8} {'maxDD':>8} {'ret%':>8}"
    print(header)
    print("-" * len(header))
    for row in ranked:
        pair = f"{row['A']}/{row['B']}"
        total_return_pct = stable_value(row["total_return"], 0.0) * 100
        pval = stable_value(row["pval"], float("nan"))
        sharpe = stable_value(row["sharpe"], float("nan"))
        max_dd = stable_value(row["max_dd"], 0.0)
        print(
            f"{pair:<18} "
            f"{pval:>8.4f} "
            f"{sharpe:>8.2f} "
            f"{max_dd:>8.2%} "
            f"{total_return_pct:>7.2f}"
        )


if __name__ == "__main__":
    main()
