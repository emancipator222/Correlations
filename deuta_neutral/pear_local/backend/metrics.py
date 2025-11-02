"""
Agent-Pear style analytics for pair-trading metrics.

This module focuses on statistical relationships between two price series,
including correlation, cointegration, hedge ratios, and derived spread
properties that drive beta-neutral trading decisions.
"""

from __future__ import annotations

import math
from typing import Literal, Tuple

import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import coint

# --- Core metrics ------------------------------------------------------------


def pearson_corr(a_close: pd.Series, b_close: pd.Series) -> float:
    """Return the Pearson correlation between the two price series."""
    joined = pd.concat([a_close, b_close], axis=1).dropna()
    if joined.empty:
        return float("nan")
    return float(joined.iloc[:, 0].corr(joined.iloc[:, 1]))


def hedge_ratio_ols(
    a: pd.Series, b: pd.Series, lookback: int = 200
) -> Tuple[pd.Series, float]:
    """
    Compute the rolling ordinary least squares hedge ratio.

    The slope is calculated using the covariance/variance relationship inside a
    moving window to avoid repeatedly fitting full OLS models.
    """
    joined = pd.concat([a, b], axis=1).rename(columns={0: "a", 1: "b"}).dropna()
    if joined.empty:
        empty = pd.Series(index=a.index, dtype=float, name="beta_ols")
        return empty, float("nan")

    rolling_cov = joined.iloc[:, 0].rolling(lookback, min_periods=10).cov(
        joined.iloc[:, 1]
    )
    rolling_var = joined.iloc[:, 1].rolling(lookback, min_periods=10).var()
    beta_series = (rolling_cov / rolling_var).rename("beta_ols")
    beta_series = beta_series.reindex(a.index).ffill()
    beta_nonnull = beta_series.dropna()
    beta_last = float(beta_nonnull.iloc[-1]) if not beta_nonnull.empty else float("nan")
    return beta_series, beta_last


def kalman_beta(a: pd.Series, b: pd.Series) -> pd.Series:
    """
    Estimate a time-varying hedge ratio using a simple Kalman filter.

    The implementation follows a standard 1-dimensional observation model:
        y_t = beta_t * x_t + noise
    """
    a_clean = a.astype(float)
    b_clean = b.astype(float)
    index = a.index
    n_obs = len(a_clean)

    if n_obs == 0:
        return pd.Series(dtype=float, name="beta_kalman")

    delta = 1e-4  # state noise
    vt = 1e-3  # observation noise
    beta_est = 0.0
    p_est = 1.0

    beta_values = np.zeros(n_obs)
    for i in range(n_obs):
        x_t = b_clean.iloc[i]
        y_t = a_clean.iloc[i]
        p_est += delta
        if np.isnan(x_t) or np.isnan(y_t):
            beta_values[i] = beta_est
            continue
        r = x_t * x_t * p_est + vt
        if r == 0:
            beta_values[i] = beta_est
            continue
        k = (p_est * x_t) / r
        innovation = y_t - beta_est * x_t
        beta_est = beta_est + k * innovation
        p_est = (1 - k * x_t) * p_est
        beta_values[i] = beta_est

    return pd.Series(beta_values, index=index, name="beta_kalman")


def compute_spread(
    a: pd.Series, b: pd.Series, beta: pd.Series | float
) -> pd.Series:
    """
    Compute the spread ``a - beta * b`` using either a scalar or time-varying β.
    """
    if isinstance(beta, pd.Series):
        beta_aligned = beta.reindex(a.index).ffill()
    else:
        beta_aligned = pd.Series(beta, index=a.index)
    spread = a - beta_aligned * b
    return spread.rename("spread")


def rolling_zscore(spread: pd.Series, lookback: int = 200) -> pd.Series:
    """
    Calculate the rolling z-score of a spread using the specified lookback.
    """
    mean = spread.rolling(lookback, min_periods=10).mean()
    std = spread.rolling(lookback, min_periods=10).std(ddof=0)
    z = (spread - mean) / std
    z = z.replace([np.inf, -np.inf], np.nan)
    return z.rename("zscore")


def cointegration_pvalue(a: pd.Series, b: pd.Series) -> float:
    """
    Compute the Engle-Granger cointegration p-value between the two legs.
    """
    joined = pd.concat([a, b], axis=1).dropna()
    if len(joined) < 20:
        return float("nan")
    _, pvalue, _ = coint(joined.iloc[:, 0], joined.iloc[:, 1])
    return float(pvalue)


def spread_vol(spread: pd.Series) -> float:
    """
    Spread volatility defined as the standard deviation of log returns.

    Spread values can cross zero, so we work with absolute values and apply a
    small epsilon to remain numerically stable in the log domain.
    """
    eps = 1e-8
    spread_abs = spread.abs() + eps
    log_returns = np.log(spread_abs).diff().dropna()
    if log_returns.empty:
        return float("nan")
    return float(log_returns.std(ddof=0))


def halflife(spread: pd.Series) -> float:
    """
    Estimate the mean-reversion half-life (in hours) using an OU approximation.
    """
    spread_clean = spread.dropna()
    if len(spread_clean) < 10:
        return float("nan")
    lagged = spread_clean.shift(1).dropna()
    delta = (spread_clean - lagged).dropna()
    lagged = lagged.loc[delta.index]
    if lagged.empty:
        return float("nan")
    x = np.vstack([lagged.values, np.ones(len(lagged))]).T
    beta, _ = np.linalg.lstsq(x, delta.values, rcond=None)[0]
    if beta >= 0:
        return float("nan")
    halflife_hours = -math.log(2) / beta
    return float(halflife_hours)


def compute_agent_stats(
    a_close: pd.Series,
    b_close: pd.Series,
    lookback: int = 200,
    beta_method: Literal["ols", "kalman"] = "ols",
    beta_series: pd.Series | None = None,
) -> dict:
    """
    Aggregate Agent-Pear style metrics into a single response dictionary.
    """
    a_series = a_close.astype(float)
    b_series = b_close.astype(float)

    corr = pearson_corr(a_series, b_series)
    pvalue = cointegration_pvalue(a_series, b_series)

    if beta_series is None:
        if beta_method == "kalman":
            beta_series = kalman_beta(a_series, b_series)
        else:
            beta_series, _ = hedge_ratio_ols(a_series, b_series, lookback=lookback)

    beta_nonnull = beta_series.dropna()
    beta_last = float(beta_nonnull.iloc[-1]) if not beta_nonnull.empty else float("nan")
    spread = compute_spread(a_series, b_series, beta_series)
    zscore = rolling_zscore(spread, lookback=lookback)

    spread_nonnull = spread.dropna()
    spread_last = float(spread_nonnull.iloc[-1]) if not spread_nonnull.empty else float("nan")

    z_nonnull = zscore.dropna()
    z_now = float(z_nonnull.iloc[-1]) if not z_nonnull.empty else float("nan")
    z_mean = float(z_nonnull.mean()) if not z_nonnull.empty else float("nan")
    z_std = float(z_nonnull.std(ddof=0)) if not z_nonnull.empty else float("nan")
    vol = spread_vol(spread)
    half_life = halflife(spread)

    return {
        "pearson_corr": corr,
        "cointegration_pvalue": pvalue,
        "beta_last": beta_last,
        "spread_last": spread_last,
        "zscore_now": z_now,
        "zscore_mean": z_mean,
        "zscore_std": z_std,
        "spread_volatility": vol,
        "half_life_hours": half_life,
        "lookback": lookback,
        "beta_method": beta_method,
    }
