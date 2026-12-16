"""Gráficas estadísticas: histograma/CDF/ajuste, densidad Hs-Tp y POT-GPD."""

from dataclasses import dataclass
import logging
from pathlib import Path

import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib import ticker as mticker
import numpy as np
import pandas as pd
from scipy.optimize import curve_fit
from scipy.stats import norm
import seaborn as sns

from climareport.analysis.distributions import DistributionAnalysisResult
from climareport.analysis.extremes import PotGpdResult
from climareport.i18n import Locale
from climareport.plotting.style import apply_plot_style, resolve_locale, save_and_close


logger = logging.getLogger(__name__)

# Textos específicos de estas gráficas que no requieren agregar claves nuevas a los YAML
_OCCURRENCE_FREQ_LABEL: dict[str, str] = {
    "es": "Frecuencia de ocurrencia (%)",
    "en": "Occurrence frequency (%)",
    "fr": "Fréquence d'occurrence (%)",
}

_QUARTILE_WORD: dict[str, str] = {
    "es": "Cuartil",
    "en": "Quartile",
    "fr": "Quartile",
}

_POT_TITLE: dict[str, str] = {
    "es": "Excedencia sobre un umbral (POT)",
    "en": "Peaks Over Threshold (POT)",
    "fr": "Dépassement au-dessus d'un seuil (POT)",
}


def plot_distribution_panel(
    values: np.ndarray,
    dist_res: DistributionAnalysisResult,
    xlabel: str,
    var_symbol: str,
    unit: str,
    out_path: str | Path,
    include_fit: bool = True,
    loc: Locale | None = None,
) -> Path:
    """Genera (a) histograma, (b) CDF con cuartiles y opcionalmente (c) papel probabilístico."""
    loc = resolve_locale(loc)
    apply_plot_style()
    arr = np.asarray(values, dtype=float)
    arr = arr[~np.isnan(arr)]

    q25 = dist_res.percentiles[25.0]
    q50 = dist_res.percentiles[50.0]
    q75 = dist_res.percentiles[75.0]

    if include_fit:
        fig = plt.figure(figsize=(11, 9))
        gs = gridspec.GridSpec(2, 4, figure=fig, hspace=0.32, wspace=0.35)
        ax0 = fig.add_subplot(gs[0, 0:2])
        ax1 = fig.add_subplot(gs[0, 2:4])
        ax2 = fig.add_subplot(gs[1, 1:3])
    else:
        fig, (ax0, ax1) = plt.subplots(1, 2, figsize=(11, 4.3))
        ax2 = None

    # (a) Histograma de frecuencias (%)
    weights = np.ones(len(arr)) / len(arr)
    ax0.hist(arr, bins=40, color="blue", edgecolor="black", linewidth=0.6, weights=weights)
    ax0.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x * 100:.0f}"))
    ax0.set_xlabel(xlabel)
    ax0.set_ylabel(_OCCURRENCE_FREQ_LABEL.get(loc.code, "Occurrence frequency (%)"))
    ax0.grid(True)
    ax0.text(0.94, 0.88, "a", transform=ax0.transAxes, fontsize=13, fontweight="bold")

    # (b) Probabilidad acumulada empírica (CDF)
    xs = np.sort(arr)
    cdf = np.arange(1, len(xs) + 1) / len(xs)
    ax1.plot(xs, cdf, "b-", linewidth=1.6)
    ax1.set_xlim(0, float(np.max(xs)) * 1.02)
    ax1.set_ylim(0, 1.05)
    ax1.set_xlabel(xlabel)
    ax1.set_ylabel(loc.t("plots.cum_prob"))
    ax1.grid(True)

    quartile_word = _QUARTILE_WORD.get(loc.code, "Quartile")
    for q_val, q_prob, lw in [(q25, 0.25, 1.0), (q50, 0.50, 1.3), (q75, 0.75, 1.7)]:
        ax1.plot(
            [q_val, q_val],
            [0, q_prob],
            "k--",
            linewidth=lw,
            label=f"{quartile_word} {int(q_prob * 100)}% ({var_symbol}) = {q_val:.2f} {unit}",
        )
        ax1.plot([0, q_val], [q_prob, q_prob], "k--", linewidth=lw)

    ax1.legend(loc="lower right", fontsize=8.5)
    ax1.text(0.94, 0.88, "b", transform=ax1.transAxes, fontsize=13, fontweight="bold")

    # (c) Papel probabilístico (intensidad vs. probabilidad de no excedencia)
    if ax2 is not None:
        best = dist_res.best_fit
        x_s = best.x_sorted
        p_emp = best.p_emp
        x_teo = best.dist_obj.ppf(p_emp, *best.params)

        valid = np.isfinite(x_teo) & np.isfinite(x_s) & (x_s > 0) & (x_teo > 0)
        x_s = x_s[valid]
        p_emp = p_emp[valid]
        x_teo = x_teo[valid]

        # Conserva las colas completas (150 primeros y 150 últimos) + submuestreo central
        n_pts = len(x_s)
        if n_pts > 3000:
            idx_mid = np.linspace(0, n_pts - 1, 2500).astype(int)
            idx_tails = np.concatenate(
                [np.arange(min(150, n_pts)), np.arange(max(0, n_pts - 150), n_pts)]
            )
            idx_sub = np.unique(np.concatenate([idx_mid, idx_tails]))
        else:
            idx_sub = np.arange(n_pts)

        x_fn, is_log_y, fit_label = _prob_paper_spec(best.name, best.params, best.r2, loc=loc)
        y_fn = np.log if is_log_y else (lambda y: y)

        x_plot = x_fn(p_emp[idx_sub])
        y_emp_plot = y_fn(x_s[idx_sub])
        y_teo_plot = y_fn(x_teo[idx_sub])

        ax2.plot(x_plot, y_emp_plot, "o", markersize=2.6, alpha=0.6, label=loc.t("plots.empirical_data"))
        ax2.plot(x_plot, y_teo_plot, "r--", linewidth=1.8, label=fit_label)

        # Ticks reales de probabilidad en el eje X
        base_probs = [0.001, 0.01, 0.05, 0.2, 0.5, 0.8, 0.95, 0.99, 0.999]
        probs_vis = [p for p in base_probs if p >= p_emp[0] * 0.5 and p <= 1.0 - (1.0 - p_emp[-1]) * 0.5]
        if len(probs_vis) < 3:
            probs_vis = base_probs
        ax2.set_xticks(x_fn(np.array(probs_vis)))
        ax2.set_xticklabels([f"{p:g}" for p in probs_vis], rotation=45, fontsize=9)
        ax2.set_xlim(float(x_fn(probs_vis[0])) - 0.3, float(x_fn(probs_vis[-1])) + 0.3)

        # Ticks reales de intensidad en el eje Y
        if is_log_y:
            y_low = max(float(np.percentile(x_s, 0.1)), float(x_s.min()))
            y_high = float(max(x_s.max(), np.percentile(x_teo, 99.95))) * 1.1
            y_ticks = _select_log_ticks(y_low * 0.9, y_high)
            if y_ticks:
                ax2.set_yticks(np.log(y_ticks))
                ax2.set_yticklabels([f"{t:g}" for t in y_ticks], fontsize=9)
            ax2.set_ylim(np.log(y_low * 0.85), np.log(y_high))
        else:
            ax2.set_ylim(0, float(max(x_s.max(), x_teo.max())) * 1.05)

        ax2.set_xlabel(loc.t("plots.probability_non_exceedance"))
        ax2.set_ylabel(xlabel)
        ax2.set_title(loc.t("plots.prob_paper_title", dist=loc.dist_name(best.name)), fontsize=10.5)
        ax2.grid(True, linestyle="--", alpha=0.5)
        ax2.legend(loc="upper left", fontsize=8.2)
        ax2.text(0.95, 0.06, "c", transform=ax2.transAxes, fontsize=13, fontweight="bold")

    return save_and_close(fig, out_path)


@dataclass
class HsTpFitResult:
    """Resultado del mejor ajuste funcional Tp = f(Hs)."""
    name: str
    params: tuple[float, ...]
    r2: float
    rmse: float
    bic: float
    label: str
    predict: object  # Callable[[np.ndarray], np.ndarray]
    all_scores: dict[str, dict[str, float]]


def fit_best_hs_tp_model(
    hs: np.ndarray,
    tp: np.ndarray,
    loc: Locale | None = None,
) -> HsTpFitResult:
    """Evalúa varios modelos Tp = f(Hs) y devuelve el de mejor ajuste (menor BIC)."""
    loc = resolve_locale(loc)
    valid = np.isfinite(hs) & np.isfinite(tp) & (hs > 0) & (tp > 0)
    x = hs[valid].astype(float)
    y = tp[valid].astype(float)
    n = len(x)
    x_check = np.linspace(float(x.min()), float(x.max()), 200)
    tss = float(np.sum((y - y.mean()) ** 2))

    # Estimación inicial log-log para la ley potencial
    b0_pow, ln_a0_pow = np.polyfit(np.log(x), np.log(y), 1)
    a0_pow = float(np.exp(ln_a0_pow))
    tp_p10 = float(np.percentile(y, 10))

    candidates: list[HsTpFitResult] = []
    all_scores: dict[str, dict[str, float]] = {}

    def _register(name: str, k: int, params: tuple[float, ...], pred_fn, eq_latex: str) -> None:
        y_hat = pred_fn(x)
        y_grid = pred_fn(x_check)
        if not np.all(np.isfinite(y_hat)) or not np.all(np.isfinite(y_grid)) or np.any(y_grid <= 0):
            return
        rss = float(np.sum((y - y_hat) ** 2))
        if rss <= 0:
            return
        r2 = float(1.0 - rss / tss) if tss > 0 else 0.0
        rmse = float(np.sqrt(rss / n))
        bic = float(n * np.log(rss / n) + k * np.log(n))
        all_scores[name] = {"r2": round(r2, 4), "rmse": round(rmse, 4), "bic": round(bic, 2)}
        label = f"{name}\n{eq_latex}\n($R^2={r2:.3f}$, RMSE={rmse:.2f} s)"
        candidates.append(
            HsTpFitResult(
                name=name,
                params=tuple(float(p) for p in params),
                r2=r2,
                rmse=rmse,
                bic=bic,
                label=label,
                predict=pred_fn,
                all_scores=all_scores,
            )
        )

    # 1. Potencial clásica: Tp = a * Hs^b
    try:
        f_pow = lambda v, a, b: a * np.power(v, b)
        popt, _ = curve_fit(
            f_pow, x, y,
            p0=[max(a0_pow, 0.1), float(np.clip(b0_pow, -1.5, 2.5))],
            bounds=([0.0, -2.0], [np.inf, 3.0]),
            maxfev=8000,
        )
        a, b = popt
        _register(
            loc.t("hs_tp_models.power"), 2, popt,
            lambda v, p=popt: f_pow(v, *p),
            f"$T_p = {a:.2f}H_s^{{{b:.2f}}}$",
        )
    except Exception as exc:
        logger.debug("Ajuste Potencial falló: %s", exc)

    # 2. Potencial desplazada: Tp = a + b * Hs^c
    try:
        f_spow = lambda v, a, b, c: a + b * np.power(v, c)
        popt, _ = curve_fit(
            f_spow, x, y,
            p0=[tp_p10, 2.0, 0.5],
            bounds=([0.0, -25.0, 0.05], [25.0, 35.0, 3.0]),
            maxfev=10000,
        )
        a, b, c = popt
        _register(
            loc.t("hs_tp_models.shifted_power"), 3, popt,
            lambda v, p=popt: f_spow(v, *p),
            f"$T_p = {a:.2f} {b:+.2f}H_s^{{{c:.2f}}}$",
        )
    except Exception as exc:
        logger.debug("Ajuste Potencial desplazada falló: %s", exc)

    # 3. Logarítmica: Tp = a + b * ln(Hs)
    try:
        b_log, a_log = np.polyfit(np.log(x), y, 1)
        popt = (float(a_log), float(b_log))
        _register(
            loc.t("hs_tp_models.logarithmic"), 2, popt,
            lambda v, p=popt: p[0] + p[1] * np.log(v),
            f"$T_p = {a_log:.2f} {b_log:+.2f}\\ln(H_s)$",
        )
    except Exception as exc:
        logger.debug("Ajuste Logarítmica falló: %s", exc)

    # 4. Exponencial amortiguada: Tp = a + b * Hs * exp(-c * Hs)
    try:
        f_exp = lambda v, a, b, c: a + b * v * np.exp(-c * v)
        popt, _ = curve_fit(
            f_exp, x, y,
            p0=[tp_p10, 5.0, 0.5],
            bounds=([0.0, -30.0, 0.0], [25.0, 50.0, 5.0]),
            maxfev=10000,
        )
        a, b, c = popt
        _register(
            loc.t("hs_tp_models.damped_exp"), 3, popt,
            lambda v, p=popt: f_exp(v, *p),
            f"$T_p = {a:.2f} {b:+.2f}H_s e^{{{-c:.2f}H_s}}$",
        )
    except Exception as exc:
        logger.debug("Ajuste Exponencial amortiguada falló: %s", exc)

    # 5. Polinómica cuadrática: Tp = a*Hs^2 + b*Hs + c
    coeffs = np.polyfit(x, y, 2)
    a, b, c = coeffs
    _register(
        loc.t("hs_tp_models.poly2"), 3, tuple(coeffs),
        lambda v, p=coeffs: np.polyval(p, v),
        f"$T_p = {a:.2f}H_s^2 {b:+.2f}H_s {c:+.2f}$",
    )

    best = min(candidates, key=lambda res: res.bic)
    logger.info(
        "Mejor ajuste Hs-Tp: %s (R2=%.3f, RMSE=%.2f s) | Comparativa: %s",
        best.name, best.r2, best.rmse, all_scores,
    )
    return best


def plot_hs_tp_joint(
    df: pd.DataFrame,
    out_path: str | Path,
    loc: Locale | None = None,
) -> Path:
    """Genera el diagrama de densidad conjunta Hs-Tp con el mejor ajuste funcional."""
    loc = resolve_locale(loc)
    apply_plot_style()
    clean = df[["hs", "tp"]].dropna()
    clean = clean[(clean["hs"] > 0) & (clean["tp"] > 0)]

    g = sns.jointplot(
        data=clean,
        x="hs",
        y="tp",
        cmap=plt.cm.jet,
        kind="hist",
        bins=150,
        marginal_kws={"color": "blue", "alpha": 1.0, "bins": 40},
    )
    g.ax_joint.set_xlabel(loc.t("vars.wave_hs_math"))
    g.ax_joint.set_ylabel(loc.t("vars.wave_tp_math"))
    g.fig.set_size_inches(6.0, 6.0)

    hs_vals = clean["hs"].to_numpy(dtype=float)
    tp_vals = clean["tp"].to_numpy(dtype=float)
    x_grid = np.linspace(float(hs_vals.min()), float(hs_vals.max()), 200)

    best_fit = fit_best_hs_tp_model(hs_vals, tp_vals, loc=loc)
    y_fit = best_fit.predict(x_grid)

    g.ax_joint.plot(x_grid, y_fit, "k-", linewidth=1.9, label=best_fit.label)
    g.ax_joint.legend(
        loc="upper right",
        fontsize=8.2,
        frameon=True,
        facecolor="white",
        framealpha=0.9,
    )
    return save_and_close(g.fig, out_path)


def plot_pot_gpd(
    pot_res: PotGpdResult,
    ylabel: str,
    title_var: str,
    unit: str,
    out_path: str | Path,
    loc: Locale | None = None,
) -> Path:
    """Grafica periodos de retorno POT-GPD con banda de confianza bootstrap al 95%."""
    loc = resolve_locale(loc)
    apply_plot_style()
    fig, ax = plt.subplots(figsize=(8.2, 5.2))

    ax.plot(
        pot_res.t_emp,
        pot_res.storms_sorted,
        "ko",
        markersize=3.8,
        alpha=0.75,
        label=loc.t("plots.pot_empirical"),
    )
    ax.plot(
        pot_res.t_plot,
        pot_res.z_teo,
        "b-",
        linewidth=1.8,
        label=f"{loc.t('plots.pot_fit')} ($\\xi$={pot_res.shape:.3f}, $\\sigma$={pot_res.scale:.3f})",
    )
    ax.fill_between(
        pot_res.t_plot,
        pot_res.z_low,
        pot_res.z_high,
        color="b",
        alpha=0.12,
        label=loc.t("cols.ci_95"),
    )
    ax.plot(pot_res.t_plot, pot_res.z_high, "k--", alpha=0.65, linewidth=1.0)
    ax.plot(pot_res.t_plot, pot_res.z_low, "k--", alpha=0.65, linewidth=1.0)

    ax.set_xscale("log")
    ticks = [1, 2, 5, 10, 20, 50, 100, 200, 500]
    ax.set_xticks(ticks)
    ax.set_xticklabels([str(t) for t in ticks])

    x_min = max(0.2, float(np.min(pot_res.t_emp)) * 0.8)
    ax.set_xlim(x_min, 550)
    ax.set_xlabel(loc.t("plots.return_period_years"))
    ax.set_ylabel(ylabel)
    pot_title = _POT_TITLE.get(loc.code, "Peaks Over Threshold (POT)")
    ax.set_title(
        f"{pot_title}\n"
        f"{title_var}$_{{{pot_res.percentile}}}$ = {pot_res.threshold:.2f} {unit}",
        fontsize=12,
    )
    ax.legend(loc="upper left")
    ax.grid(True, which="both", alpha=0.35)

    fig.tight_layout()
    return save_and_close(fig, out_path)


def _prob_paper_spec(
    name: str,
    params: tuple[float, ...],
    r2: float,
    loc: Locale | None = None,
):
    """Devuelve (transform_x, is_log_y, legend_label) según la distribución ganadora."""
    dist_label = loc.dist_name(name) if loc is not None else name

    if name == "Weibull":
        k, _, lam = params
        x_fn = lambda p: np.log(-np.log(1.0 - p))
        label = f"{dist_label} ($k$={k:.3f}, $\\lambda$={lam:.3f}, $R^2$={r2:.3f})"
        return x_fn, True, label

    if name == "Log-Normal":
        sigma, _, scale = params
        mu = float(np.log(scale))
        x_fn = lambda p: norm.ppf(p)
        label = f"{dist_label} ($\\mu$={mu:.3f}, $\\sigma$={sigma:.3f}, $R^2$={r2:.3f})"
        return x_fn, True, label

    if name == "Gumbel":
        mu, beta = params
        x_fn = lambda p: -np.log(-np.log(p))
        label = f"{dist_label} ($\\mu$={mu:.3f}, $\\beta$={beta:.3f}, $R^2$={r2:.3f})"
        return x_fn, False, label

    # Normal
    mu, sigma = params
    x_fn = lambda p: norm.ppf(p)
    label = f"{dist_label} ($\\mu$={mu:.3f}, $\\sigma$={sigma:.3f}, $R^2$={r2:.3f})"
    return x_fn, False, label


def _select_log_ticks(ymin: float, ymax: float) -> list[float]:
    """Elige marcas legibles (escala 1-2-5 o fina) para ejes Y en escala logarítmica."""
    coarse = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100]
    ticks = [t for t in coarse if ymin <= t <= ymax]
    if len(ticks) < 5:
        fine = [
            0.05, 0.1, 0.15, 0.2, 0.3, 0.5, 0.7, 1, 1.5,
            2, 3, 5, 7, 10, 15, 20, 30, 50,
        ]
        ticks = [t for t in fine if ymin <= t <= ymax]
    return ticks