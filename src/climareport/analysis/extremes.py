"""Análisis extremal POT-GPD, declustering y bootstrap."""
"""Análisis extremal POT-GPD con declustering temporal e intervalos bootstrap."""

from dataclasses import dataclass
import numpy as np
import pandas as pd
from scipy.stats import genpareto


@dataclass
class PotGpdResult:
    percentile: float
    threshold: float
    n_events: int
    lambda_u: float
    n_obs_per_year: float
    shape: float
    scale: float
    t_emp: np.ndarray
    storms_sorted: np.ndarray
    t_plot: np.ndarray
    z_teo: np.ndarray
    z_low: np.ndarray
    z_high: np.ndarray
    return_levels: dict[int, float]


def _decluster_peaks(
    times: np.ndarray,
    values: np.ndarray,
    threshold: float,
    window_hours: float,
) -> np.ndarray:
    """Extrae el máximo independiente dentro de cada ventana de sobrepaso."""
    if window_hours <= 0:
        return values[values > threshold]

    peaks = []
    dt_win = np.timedelta64(int(round(window_hours * 3600)), "s")
    i = 0
    n = len(values)
    while i < n:
        if values[i] > threshold:
            t_end = times[i] + dt_win
            j = i
            while j < n and times[j] <= t_end:
                j += 1
            peaks.append(float(np.max(values[i:j])))
            i = j
        else:
            i += 1
    return np.asarray(peaks, dtype=float)


def _gpd_return_level(
    u: float,
    shape: float | np.ndarray,
    scale: float | np.ndarray,
    rate_per_year: float,
    T: float,
):
    """Evalúa el cuantil GPD para un periodo de retorno T (años)."""
    m = rate_per_year * T
    return np.where(
        np.abs(shape) > 1e-8,
        u + (scale / np.where(np.abs(shape) > 1e-8, shape, 1.0)) * (m ** shape - 1.0),
        u + scale * np.log(m),
    )


def compute_pot_gpd(
    df: pd.DataFrame,
    val_col: str,
    percentile: float = 99.9,
    decluster_hours: float = 12.0,
    return_periods: list[int] | tuple[int, ...] = (1, 2, 5, 10, 20, 50, 100, 200, 500),
    n_bootstrap: int = 1000,
    seed: int = 42,
    min_events: int = 10,
) -> PotGpdResult:
    """Ajusta una distribución Pareto Generalizada (GPD) mediante POT y calcula PR."""
    clean = df[["time", val_col]].dropna().sort_values("time").reset_index(drop=True)
    times = pd.to_datetime(clean["time"]).values
    values = clean[val_col].values.astype(float)

    if len(values) < 20:
        raise ValueError(f"Serie demasiado corta ({len(values)} registros) para análisis POT-GPD.")

    # Paso temporal mediano en horas -> observaciones por año
    dt_hours = float(np.median(np.diff(times) / np.timedelta64(1, "h")))
    n_obs_per_year = (24.0 * 365.25) / dt_hours

    u = float(np.percentile(values, percentile))
    storms = _decluster_peaks(times, values, u, decluster_hours)

    if len(storms) < min_events:
        raise ValueError(
            f"Solo se detectaron {len(storms)} eventos sobre el percentil {percentile}% "
            f"(mínimo requerido: {min_events}). Amplía el rango de años o reduce el percentil."
        )

    exceedances = storms - u
    lambda_u = len(exceedances) / len(values)
    rate_per_year = n_obs_per_year * lambda_u

    # Ajuste GPD con localización fija en 0 (estándar para excedencias)
    shape, _, scale = genpareto.fit(exceedances, floc=0)
    shape, scale = float(shape), float(scale)

    # Periodos de retorno empíricos (posición de graficado de Weibull)
    storms_sorted = np.sort(storms)[::-1]
    ranks = np.arange(1, len(storms_sorted) + 1)
    prob_exceed = ranks / (len(storms_sorted) + 1)
    t_emp = 1.0 / (rate_per_year * prob_exceed)

    # Bootstrap paramétrico para intervalos de confianza del 95%
    rng = np.random.default_rng(seed)
    bs_shapes, bs_scales = [], []
    for _ in range(n_bootstrap):
        sample = genpareto.rvs(shape, loc=0, scale=scale, size=len(exceedances), random_state=rng)
        try:
            s_bs, _, sc_bs = genpareto.fit(sample, floc=0)
            bs_shapes.append(s_bs)
            bs_scales.append(sc_bs)
        except Exception:
            continue

    bs_shapes_arr = np.asarray(bs_shapes, dtype=float)
    bs_scales_arr = np.asarray(bs_scales, dtype=float)

    # Evaluación en el mínimo empírico + periodos de retorno estándar
    t_plot = np.array([float(np.min(t_emp)), *return_periods], dtype=float)
    z_teo, z_low, z_high = [], [], []

    for T in t_plot:
        z_t = float(_gpd_return_level(u, shape, scale, rate_per_year, T))
        z_teo.append(z_t)

        bs_q = _gpd_return_level(u, bs_shapes_arr, bs_scales_arr, rate_per_year, T)
        z_low.append(float(np.percentile(bs_q, 2.5)))
        z_high.append(float(np.percentile(bs_q, 97.5)))

    z_teo_arr = np.asarray(z_teo, dtype=float)
    return_levels = {int(T): float(val) for T, val in zip(return_periods, z_teo_arr[1:])}

    return PotGpdResult(
        percentile=percentile,
        threshold=u,
        n_events=len(storms),
        lambda_u=lambda_u,
        n_obs_per_year=n_obs_per_year,
        shape=shape,
        scale=scale,
        t_emp=t_emp,
        storms_sorted=storms_sorted,
        t_plot=t_plot,
        z_teo=z_teo_arr,
        z_low=np.asarray(z_low, dtype=float),
        z_high=np.asarray(z_high, dtype=float),
        return_levels=return_levels,
    )