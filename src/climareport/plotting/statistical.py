"""Histogramas, CDF, ajustes teóricos, densidad Hs-Tp y POT."""
"""Gráficas estadísticas: histograma/CDF/ajuste, densidad Hs-Tp y POT-GPD."""

from pathlib import Path
import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib import ticker as mticker
import numpy as np
import pandas as pd
import seaborn as sns
from scipy.optimize import curve_fit

from climareport.analysis.distributions import DistributionAnalysisResult
from climareport.analysis.extremes import PotGpdResult
from climareport.plotting.style import apply_plot_style, save_and_close


def plot_distribution_panel(
    values: np.ndarray,
    dist_res: DistributionAnalysisResult,
    xlabel: str,
    var_symbol: str,
    unit: str,
    out_path: str | Path,
    include_fit: bool = True,
) -> Path:
    """Genera (a) histograma, (b) CDF con cuartiles y opcionalmente (c) ajuste teórico."""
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
    ax0.set_ylabel("Frecuencia de ocurrencia (%)")
    ax0.grid(True)
    ax0.text(0.94, 0.88, "a", transform=ax0.transAxes, fontsize=13, fontweight="bold")

    # (b) Probabilidad acumulada empírica (CDF)
    xs = np.sort(arr)
    cdf = np.arange(1, len(xs) + 1) / len(xs)
    ax1.plot(xs, cdf, "b-", linewidth=1.6)
    ax1.set_xlim(0, float(np.max(xs)) * 1.02)
    ax1.set_ylim(0, 1.05)
    ax1.set_xlabel(xlabel)
    ax1.set_ylabel("Probabilidad acumulada")
    ax1.grid(True)

    for q_val, q_prob, lw in [(q25, 0.25, 1.0), (q50, 0.50, 1.3), (q75, 0.75, 1.7)]:
        ax1.plot(
            [q_val, q_val],
            [0, q_prob],
            "k--",
            linewidth=lw,
            label=f"Cuartil {int(q_prob * 100)}% ({var_symbol}) = {q_val:.2f} {unit}",
        )
        ax1.plot([0, q_val], [q_prob, q_prob], "k--", linewidth=lw)

    ax1.legend(loc="lower right", fontsize=8.5)
    ax1.text(0.94, 0.88, "b", transform=ax1.transAxes, fontsize=13, fontweight="bold")

    # (c) Ajuste de mejor distribución (Q-Q teórico vs empírico)
    if ax2 is not None:
        best = dist_res.best_fit
        x_s = best.x_sorted
        x_teo = best.dist_obj.ppf(best.p_emp, *best.params)

        finite_mask = np.isfinite(x_teo) & np.isfinite(x_s)
        x_s = x_s[finite_mask]
        x_teo = x_teo[finite_mask]

        # Submuestreo uniforme para aligerar archivos vectoriales sin perder forma
        idx_sub = np.unique(np.linspace(0, len(x_s) - 1, min(3000, len(x_s))).astype(int))
        ax2.plot(x_teo[idx_sub], x_s[idx_sub], "o", markersize=2.5, alpha=0.6, label="Datos empíricos")

        lim_max = float(max(np.max(x_s), np.max(x_teo[idx_sub])))
        ax2.plot(
            [0, lim_max],
            [0, lim_max],
            "r--",
            linewidth=1.8,
            label=f"Ajuste {best.name} ($R^2$ = {best.r2:.3f})",
        )
        ax2.set_xlim(0, lim_max * 1.02)
        ax2.set_ylim(0, lim_max * 1.02)
        ax2.set_xlabel(f"Cuantil teórico {best.name} ({unit})")
        ax2.set_ylabel(f"{xlabel} empírico")
        ax2.grid(True)
        ax2.legend(loc="upper left", fontsize=9)
        ax2.text(0.94, 0.88, "c", transform=ax2.transAxes, fontsize=13, fontweight="bold")

    return save_and_close(fig, out_path)


def plot_hs_tp_joint(df: pd.DataFrame, out_path: str | Path) -> Path:
    """Genera el diagrama de densidad conjunta Hs-Tp con curva de ajuste."""
    apply_plot_style()
    g = sns.jointplot(
        data=df,
        x="hs",
        y="tp",
        cmap=plt.cm.jet,
        kind="hist",
        bins=150,
    )
    g.ax_joint.set_xlabel("$H_s$ (m)")
    g.ax_joint.set_ylabel("$T_p$ (s)")
    g.plot_marginals(sns.histplot, color="blue", alpha=1.0, bins=40)
    g.fig.set_size_inches(5.8, 5.8)

    hs_vals = df["hs"].values.astype(float)
    tp_vals = df["tp"].values.astype(float)
    x_grid = np.linspace(float(hs_vals.min()), float(hs_vals.max()), 200)

    try:
        model = lambda x, a, b, c: a + x * b * np.exp(-c * x)
        p0 = [float(np.percentile(tp_vals, 10)), 5.0, 0.5]
        popt, _ = curve_fit(model, hs_vals, tp_vals, p0=p0, maxfev=5000)
        y_fit = model(x_grid, *popt)
        label = f"$T_p = {popt[0]:.2f} + {popt[1]:.2f}H_s e^{{{popt[2]:.2f}H_s}}$"
    except Exception:
        coeffs = np.polyfit(hs_vals, tp_vals, 2)
        y_fit = np.polyval(coeffs, x_grid)
        label = f"$T_p = {coeffs[0]:.2f}H_s^2 + {coeffs[1]:.2f}H_s + {coeffs[2]:.2f}$"

    g.ax_joint.plot(x_grid, y_fit, "k-", linewidth=1.8, label=label)
    g.ax_joint.legend(loc="upper left", fontsize=8.5)
    return save_and_close(g.fig, out_path)


def plot_pot_gpd(
    pot_res: PotGpdResult,
    ylabel: str,
    title_var: str,
    unit: str,
    out_path: str | Path,
) -> Path:
    """Grafica periodos de retorno POT-GPD con banda de confianza bootstrap al 95%."""
    apply_plot_style()
    fig, ax = plt.subplots(figsize=(8.2, 5.2))

    ax.plot(pot_res.t_emp, pot_res.storms_sorted, "ko", markersize=3.8, alpha=0.75, label="Eventos empíricos")
    ax.plot(
        pot_res.t_plot,
        pot_res.z_teo,
        "b-",
        linewidth=1.8,
        label=f"GPD ($\\xi$={pot_res.shape:.3f}, $\\sigma$={pot_res.scale:.3f})",
    )
    ax.fill_between(pot_res.t_plot, pot_res.z_low, pot_res.z_high, color="b", alpha=0.12, label="IC 95%")
    ax.plot(pot_res.t_plot, pot_res.z_high, "k--", alpha=0.65, linewidth=1.0)
    ax.plot(pot_res.t_plot, pot_res.z_low, "k--", alpha=0.65, linewidth=1.0)

    ax.set_xscale("log")
    ticks = [1, 2, 5, 10, 20, 50, 100, 200, 500]
    ax.set_xticks(ticks)
    ax.set_xticklabels([str(t) for t in ticks])

    x_min = max(0.2, float(np.min(pot_res.t_emp)) * 0.8)
    ax.set_xlim(x_min, 550)
    ax.set_xlabel("Periodo de retorno (años)")
    ax.set_ylabel(ylabel)
    ax.set_title(
        f"Excedencia sobre un umbral (POT)\n"
        f"{title_var}$_{{{pot_res.percentile}}}$ = {pot_res.threshold:.2f} {unit}",
        fontsize=12,
    )
    ax.legend(loc="upper left")
    ax.grid(True, which="both", alpha=0.35)

    fig.tight_layout()
    return save_and_close(fig, out_path)