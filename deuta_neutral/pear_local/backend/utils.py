"""
Utility helpers for the pair-trading analytics backend.

This module centralises shared constants, path helpers, and lightweight
utility functions that are used across the backend package.
"""

from __future__ import annotations

import itertools
import logging
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, List, Sequence, Tuple

# Directories -----------------------------------------------------------------

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent
CACHE_DIR = BACKEND_DIR / "cache"
OUTPUT_DIR = PROJECT_ROOT / "outputs"


# Universe --------------------------------------------------------------------

DEFAULT_SYMBOLS: List[str] = [
    "BTCUSDT",
    "ETHUSDT",
    "BNBUSDT",
    "SOLUSDT",
    "XRPUSDT",
    "ADAUSDT",
    "DOGEUSDT",
    "TRXUSDT",
    "TONUSDT",
    "LINKUSDT",
]


# Logging ---------------------------------------------------------------------

_LOGGER: logging.Logger | None = None


def get_logger(name: str = "pear_local") -> logging.Logger:
    """
    Return a module-level logger configured for simple console output.

    The logger is initialised lazily and configured to emit timestamped,
    human-readable messages that work well for CLI and FastAPI usage.
    """
    global _LOGGER  # noqa: PLW0603 - cached module-level logger instance
    if _LOGGER is None:
        _LOGGER = logging.getLogger(name)
        if not _LOGGER.handlers:
            handler = logging.StreamHandler()
            formatter = logging.Formatter(
                "[%(asctime)s] %(levelname)s - %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
            handler.setFormatter(formatter)
            _LOGGER.addHandler(handler)
        _LOGGER.setLevel(logging.INFO)
        _LOGGER.propagate = False
    return _LOGGER


# Time helpers ----------------------------------------------------------------


def utc_from_ms(epoch_ms: int) -> datetime:
    """Convert an epoch millisecond timestamp to a timezone-aware UTC datetime."""
    return datetime.fromtimestamp(epoch_ms / 1000.0, tz=timezone.utc)


def utc_now_ms() -> int:
    """Return the current UTC timestamp in milliseconds."""
    return int(datetime.now(timezone.utc).timestamp() * 1000)


# Data helpers ----------------------------------------------------------------


def generate_pairs(
    symbols: Sequence[str], max_pairs: int = 10
) -> List[Tuple[str, str]]:
    """
    Generate pair combinations from the provided symbols.

    The combinations are produced in lexicographic order on the symbol strings,
    mirroring the behaviour requested for deterministic pair selection.
    """
    deduped = list(dict.fromkeys(symbols))
    ordered = sorted(deduped)
    combos = itertools.combinations(ordered, 2)
    pairs: List[Tuple[str, str]] = []
    for pair in combos:
        pairs.append(pair)
        if len(pairs) >= max_pairs:
            break
    return pairs


# Filesystem helpers ----------------------------------------------------------


def ensure_directory(path: Path) -> Path:
    """
    Ensure that *path* exists as a directory and return the Path instance.

    This helper is safe under concurrent usage and only attempts to create the
    directory if it is missing. It is useful for cache/output folders.
    """
    path.mkdir(parents=True, exist_ok=True)
    return path


def deterministic_sort(records: Iterable[dict]) -> List[dict]:
    """
    Sort a list of dictionaries deterministically by their keys and values.

    This helper makes it easy to maintain consistent ordering when writing JSON
    payloads to disk, ensuring stable cache files across runs.
    """
    return sorted(records, key=lambda item: tuple(item.items()))


# Maths helpers ----------------------------------------------------------------


def safe_float(value: float | int | str | None) -> float:
    """
    Convert incoming values to float safely, returning NaN on failure.

    This keeps the data cleaning logic uniform across the backend.
    """
    try:
        return float(value) if value is not None else math.nan
    except (TypeError, ValueError):
        return math.nan
