"""Ajuste de distribuciones estadísticas (Normal, Log-Normal, Weibull, Gumbel)."""
"""Estadísticos descriptivos y ajuste comparativo de distribuciones."""

from dataclasses import dataclass
import numpy as np
from scipy import stats
from scipy.stats import gumbel_r, lognorm, norm, weibull_min


@dataclass
class DistributionFit:
    name: str
    params: tuple[float, ...]
    r2: float
    r2_pct: float
    dist_obj: object
    x_sorted: np.ndarray
    p_emp: np.ndarray


@dataclass
class DistributionAnalysisResult:
    mean: float
    std: float
    min_val: float
    max_val: float
    percentiles: dict[float, float]
    best_fit: DistributionFit
    all_r2: dict[str, float]


def compute_descriptive_stats(
    values: np.ndarray,
    percentiles: list[float] | tuple[float, ...] = (25, 50, 75, 95, 99, 99.9),
) -> tuple[float, float, float, float, dict[float, float]]:
    """Devuelve media, desviación estándar, mínimo, máximo y diccionario de percentiles."""
    arr = np.asarray(values, dtype=float)
    arr = arr[~np.isnan(arr)]
    perc_vals = np.percentile(arr, percentiles)
    perc_dict = {float(p): float(v) for p, v in zip(percentiles, perc_vals)}
    return (
        float(np.mean(arr)),
        float(np.std(arr, ddof=1)),
        float(np.min(arr)),
        float(np.max(arr)),
        perc_dict,
    )


def analyze_distribution(
    values: np.ndarray,
    percentiles: list[float] | tuple[float, ...] = (25, 50, 75, 95, 99, 99.9),
) -> DistributionAnalysisResult:
    """Calcula estadísticos descriptivos y elige la mejor distribución por R²."""
    mean_v, std_v, min_v, max_v, perc_dict = compute_descriptive_stats(values, percentiles)

    # Filtramos valores estrictamente positivos para Log-Normal y Weibull con floc=0
    arr = np.asarray(values, dtype=float)
    x_sorted = np.sort(arr[(~np.isnan(arr)) & (arr > 0)])
    n = len(x_sorted)
    if n < 5:
        raise ValueError("Se necesitan al menos 5 observaciones positivas para ajustar distribuciones.")

    p_emp = np.arange(1, n + 1) / (n + 1)

    candidates = [
        ("Normal", norm, {}),
        ("Log-Normal", lognorm, {"floc": 0}),
        ("Weibull", weibull_min, {"floc": 0}),
        ("Gumbel", gumbel_r, {}),
    ]

    fits: list[DistributionFit] = []
    all_r2: dict[str, float] = {}

    for label, dist_obj, fit_kwargs in candidates:
        params = tuple(float(p) for p in dist_obj.fit(x_sorted, **fit_kwargs))
        p_teo = dist_obj.cdf(x_sorted, *params)
        r2 = float(stats.pearsonr(p_teo, p_emp).statistic ** 2)
        all_r2[label] = r2 * 100.0
        fits.append(
            DistributionFit(
                name=label,
                params=params,
                r2=r2,
                r2_pct=r2 * 100.0,
                dist_obj=dist_obj,
                x_sorted=x_sorted,
                p_emp=p_emp,
            )
        )

    best_fit = max(fits, key=lambda f: f.r2)

    return DistributionAnalysisResult(
        mean=mean_v,
        std=std_v,
        min_val=min_v,
        max_val=max_v,
        percentiles=perc_dict,
        best_fit=best_fit,
        all_r2=all_r2,
    )