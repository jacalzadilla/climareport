"""Análisis robusto de tendencia, ciclo estacional y variabilidad del nivel del mar."""

from dataclasses import dataclass
import numpy as np
import pandas as pd
from scipy import stats

MONTH_NAMES_ES = {
    1: "enero", 2: "febrero", 3: "marzo", 4: "abril",
    5: "mayo", 6: "junio", 7: "julio", 8: "agosto",
    9: "septiembre", 10: "octubre", 11: "noviembre", 12: "diciembre",
}

MONTH_ABBR_ES = [
    "Ene", "Feb", "Mar", "Abr", "May", "Jun",
    "Jul", "Ago", "Sep", "Oct", "Nov", "Dic",
]


@dataclass
class SeaLevelTrendResult:
    """Resultados consolidados de tendencia, estacionalidad y varianza del nivel del mar."""
    slope_m_yr: float
    trend_mm_yr: float
    trend_ci95_mm_yr: float
    p_value: float
    is_significant: bool
    r1_autocorr: float
    n_months: int
    n_eff: float
    theil_sen_mm_yr: float
    theil_sen_ci95_low_mm_yr: float
    theil_sen_ci95_high_mm_yr: float
    r2: float
    range_m: float
    percentiles: dict[float, float]
    max_val_m: float
    max_date: str
    min_val_m: float
    min_date: str
    duration_years: float
    is_long_term: bool
    seasonal_amplitude_m: float
    peak_month_name: str
    trough_month_name: str
    var_trend_pct: float
    var_seasonal_pct: float
    var_residual_pct: float
    trend_line: np.ndarray
    monthly_series: pd.DataFrame
    seasonal_table: pd.DataFrame


def _to_decimal_year(times: pd.Series) -> np.ndarray:
    """Convierte una serie de Timestamps a año decimal continuo."""
    return (times.dt.year + (times.dt.dayofyear - 1) / 365.25).to_numpy(dtype=float)


def _harmonic_design_matrix(t_dec: np.ndarray) -> np.ndarray:
    """Matriz de diseño: [1, t, cos(2pi*t), sin(2pi*t), cos(4pi*t), sin(4pi*t)]."""
    w1 = 2.0 * np.pi * t_dec
    w2 = 4.0 * np.pi * t_dec
    return np.column_stack([
        np.ones_like(t_dec),
        t_dec,
        np.cos(w1),
        np.sin(w1),
        np.cos(w2),
        np.sin(w2),
    ])


def compute_sea_level_trend(
    df: pd.DataFrame,
    time_col: str = "time",
    val_col: str = "swl",
    long_term_min_years: float = 20.0,
) -> SeaLevelTrendResult:
    """Calcula tendencia desestacionalizada, IC 95% (Neff), Theil-Sen y ciclo mensual."""
    clean = df[[time_col, val_col]].dropna().sort_values(time_col).reset_index(drop=True)
    times = pd.to_datetime(clean[time_col])
    y = clean[val_col].to_numpy(dtype=float)
    t_dec = _to_decimal_year(times)

    duration_years = float((times.iloc[-1] - times.iloc[0]).total_seconds() / (365.25 * 86400.0))
    is_long_term = duration_years >= long_term_min_years

    # Estadísticos básicos y extremos observados con fecha
    perc_levels = [1.0, 5.0, 50.0, 95.0, 99.0]
    percentiles = {p: float(np.percentile(y, p)) for p in perc_levels}
    range_m = float(percentiles[99.0] - percentiles[1.0])

    idx_max = int(np.argmax(y))
    idx_min = int(np.argmin(y))
    max_val_m = float(y[idx_max])
    max_date = times.iloc[idx_max].strftime("%Y-%m-%d")
    min_val_m = float(y[idx_min])
    min_date = times.iloc[idx_min].strftime("%Y-%m-%d")

    # 1. Ajuste conjunto lineal + armónicos (anual y semianual) sobre datos diarios
    if len(y) >= 12 and duration_years >= 0.5:
        X = _harmonic_design_matrix(t_dec)
        beta, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
        intercept, slope_daily = float(beta[0]), float(beta[1])
        harm_coefs = beta[2:]
        y_trend_daily = intercept + slope_daily * t_dec
        y_seas_daily = X[:, 2:] @ harm_coefs
        y_full_fit = y_trend_daily + y_seas_daily
    else:
        # Respaldo para series muy cortas (< 6 meses)
        reg = stats.linregress(t_dec, y)
        intercept, slope_daily = float(reg.intercept), float(reg.slope)
        harm_coefs = np.zeros(4)
        y_trend_daily = intercept + slope_daily * t_dec
        y_seas_daily = np.zeros_like(y)
        y_full_fit = y_trend_daily

    # 2. Descomposición de varianza (tendencia / ciclo estacional / residual-mesoescala)
    var_tot = float(np.var(y))
    var_res = float(np.var(y - y_full_fit))
    var_exp = max(0.0, var_tot - var_res)
    raw_tr = float(np.var(y_trend_daily))
    raw_seas = float(np.var(y_seas_daily))
    denom = raw_tr + raw_seas
    if var_tot > 0 and denom > 0:
        var_trend_pct = 100.0 * (var_exp * (raw_tr / denom)) / var_tot
        var_seasonal_pct = 100.0 * (var_exp * (raw_seas / denom)) / var_tot
        var_residual_pct = 100.0 * var_res / var_tot
    else:
        var_trend_pct, var_seasonal_pct, var_residual_pct = 0.0, 0.0, 100.0

    r2_model = float(1.0 - var_res / var_tot) if var_tot > 0 else 0.0

    # 3. Medias mensuales y anomalías desestacionalizadas para tendencia robusta e IC 95%
    monthly_df = (
        clean.assign(ym=times.dt.to_period("M"), deseas=y - y_seas_daily)
        .groupby("ym", as_index=False)
        .agg(swl_mean=(val_col, "mean"), swl_deseas=("deseas", "mean"))
    )
    monthly_df["time"] = monthly_df["ym"].dt.to_timestamp() + pd.Timedelta(days=14)
    monthly_df["t_dec"] = _to_decimal_year(monthly_df["time"])
    monthly_df["rolling_12m"] = (
        monthly_df["swl_mean"].rolling(window=12, center=True, min_periods=6).mean()
    )

    n_months = len(monthly_df)
    if n_months >= 6:
        tm = monthly_df["t_dec"].to_numpy(dtype=float)
        ym_deseas = monthly_df["swl_deseas"].to_numpy(dtype=float)

        reg_m = stats.linregress(tm, ym_deseas)
        slope_m_yr = float(reg_m.slope)
        intercept_m = float(reg_m.intercept)
        res_m = ym_deseas - (intercept_m + slope_m_yr * tm)

        # Autocorrelación de rezago 1 y grados de libertad efectivos (Santer et al., 2000)
        r1 = float(np.corrcoef(res_m[:-1], res_m[1:])[0, 1]) if np.std(res_m) > 0 else 0.0
        r1_pos = float(np.clip(r1, 0.0, 0.98))
        n_eff = max(3.0, float(n_months * (1.0 - r1_pos) / (1.0 + r1_pos)))
        df_eff = max(1.0, n_eff - 2.0)

        ss_t = float(np.sum((tm - tm.mean()) ** 2))
        se_eff = float(np.sqrt(np.sum(res_m ** 2) / (df_eff * ss_t))) if ss_t > 0 else 0.0
        t_crit = float(stats.t.ppf(0.975, df=df_eff))
        ci95_m_yr = t_crit * se_eff
        p_val = float(2.0 * stats.t.sf(abs(slope_m_yr / se_eff), df=df_eff)) if se_eff > 0 else 1.0

        # Pendiente no paramétrica de Theil-Sen (alpha=0.95 -> IC 95%)
        ts_slope, _, ts_low, ts_high = stats.theilslopes(ym_deseas, tm, alpha=0.95)
        theil_sen_mm_yr = float(ts_slope * 1000.0)
        ts_low_mm_yr = float(ts_low * 1000.0)
        ts_high_mm_yr = float(ts_high * 1000.0)

        # Recta alineada a la serie diaria
        trend_line = intercept_m + slope_m_yr * t_dec
    else:
        slope_m_yr = slope_daily
        r1_pos = 0.0
        n_eff = float(n_months)
        ci95_m_yr = float("nan")
        p_val = 1.0
        theil_sen_mm_yr = float(slope_daily * 1000.0)
        ts_low_mm_yr = float("nan")
        ts_high_mm_yr = float("nan")
        trend_line = y_trend_daily

    # 4. Climatología mensual (sobre serie sin tendencia lineal)
    detrended = y - (trend_line - float(np.mean(trend_line)))
    clim_df = pd.DataFrame({"month": times.dt.month, "val": detrended})

    rows = []
    for m in range(1, 13):
        vals_m = clim_df.loc[clim_df["month"] == m, "val"].to_numpy(dtype=float)
        # Fase aproximada a mitad de cada mes (0..1)
        frac = (m - 0.5) / 12.0
        harm_val = float(
            harm_coefs[0] * np.cos(2.0 * np.pi * frac)
            + harm_coefs[1] * np.sin(2.0 * np.pi * frac)
            + harm_coefs[2] * np.cos(4.0 * np.pi * frac)
            + harm_coefs[3] * np.sin(4.0 * np.pi * frac)
            + float(np.mean(detrended))
        )
        if len(vals_m) > 0:
            rows.append({
                "mes_num": m,
                "mes": MONTH_ABBR_ES[m - 1],
                "media": float(np.mean(vals_m)),
                "mediana": float(np.median(vals_m)),
                "p05": float(np.percentile(vals_m, 5)),
                "p25": float(np.percentile(vals_m, 25)),
                "p75": float(np.percentile(vals_m, 75)),
                "p95": float(np.percentile(vals_m, 95)),
                "armonico": harm_val,
            })
        else:
            rows.append({
                "mes_num": m,
                "mes": MONTH_ABBR_ES[m - 1],
                "media": np.nan,
                "mediana": np.nan,
                "p05": np.nan,
                "p25": np.nan,
                "p75": np.nan,
                "p95": np.nan,
                "armonico": harm_val,
            })

    seasonal_table = pd.DataFrame(rows).set_index("mes_num")
    valid_means = seasonal_table["media"].dropna()
    if not valid_means.empty:
        peak_m = int(valid_means.idxmax())
        trough_m = int(valid_means.idxmin())
        seasonal_amplitude_m = float(valid_means.max() - valid_means.min())
    else:
        peak_m, trough_m, seasonal_amplitude_m = 1, 1, 0.0

    return SeaLevelTrendResult(
        slope_m_yr=slope_m_yr,
        trend_mm_yr=float(slope_m_yr * 1000.0),
        trend_ci95_mm_yr=float(ci95_m_yr * 1000.0) if np.isfinite(ci95_m_yr) else 0.0,
        p_value=p_val,
        is_significant=bool(p_val < 0.05),
        r1_autocorr=r1_pos,
        n_months=n_months,
        n_eff=n_eff,
        theil_sen_mm_yr=theil_sen_mm_yr,
        theil_sen_ci95_low_mm_yr=ts_low_mm_yr,
        theil_sen_ci95_high_mm_yr=ts_high_mm_yr,
        r2=r2_model,
        range_m=range_m,
        percentiles=percentiles,
        max_val_m=max_val_m,
        max_date=max_date,
        min_val_m=min_val_m,
        min_date=min_date,
        duration_years=duration_years,
        is_long_term=is_long_term,
        seasonal_amplitude_m=seasonal_amplitude_m,
        peak_month_name=MONTH_NAMES_ES[peak_m],
        trough_month_name=MONTH_NAMES_ES[trough_m],
        var_trend_pct=var_trend_pct,
        var_seasonal_pct=var_seasonal_pct,
        var_residual_pct=var_residual_pct,
        trend_line=trend_line,
        monthly_series=monthly_df[["time", "swl_mean", "rolling_12m"]],
        seasonal_table=seasonal_table,
    )