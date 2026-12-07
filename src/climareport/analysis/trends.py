"""Cálculo de tendencias lineales (nivel del mar)."""
"""Cálculo de tendencias lineales (nivel del mar)."""

from dataclasses import dataclass
import numpy as np
import pandas as pd
from scipy.stats import linregress


@dataclass
class SeaLevelTrendResult:
    trend_mm_yr: float
    slope_m_yr: float
    intercept_m: float
    r2: float
    p_value: float
    range_m: float
    trend_line: np.ndarray


def compute_sea_level_trend(df: pd.DataFrame, col: str = "swl") -> SeaLevelTrendResult:
    """Ajusta una regresión lineal del nivel del mar respecto al año decimal."""
    times = pd.to_datetime(df["time"])
    dec_year = (times.dt.year + (times.dt.dayofyear - 1) / 365.25).values
    values = df[col].values.astype(float)

    res = linregress(dec_year, values)
    trend_line = res.intercept + res.slope * dec_year
    # Rango robusto (P99 - P1) para evitar distorsión por un único pico atípico
    range_m = float(np.percentile(values, 99) - np.percentile(values, 1))

    return SeaLevelTrendResult(
        trend_mm_yr=float(res.slope * 1000.0),
        slope_m_yr=float(res.slope),
        intercept_m=float(res.intercept),
        r2=float(res.rvalue ** 2),
        p_value=float(res.pvalue),
        range_m=range_m,
        trend_line=trend_line,
    )