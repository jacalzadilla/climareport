"""Series temporales de viento, oleaje, corrientes y nivel del mar."""

from pathlib import Path
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from climareport.analysis.trends import SeaLevelTrendResult
from climareport.i18n import Locale
from climareport.plotting.style import apply_plot_style, resolve_locale, save_and_close


def _format_time_axis(
    ax: plt.Axes,
    times: pd.Series,
    loc: Locale | None = None,
) -> None:
    """Formatea los ticks temporales y asigna la etiqueta del eje X localizada."""
    loc = resolve_locale(loc)
    span_days = (pd.to_datetime(times).max() - pd.to_datetime(times).min()).days

    if span_days > 730:
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=5, maxticks=10))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
        ax.set_xlabel(loc.t("cols.year"))
    elif span_days > 90:
        ax.xaxis.set_major_locator(mdates.MonthLocator(interval=max(1, span_days // 180)))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
        ax.set_xlabel(loc.t("plots.date"))
    else:
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=4, maxticks=8))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))
        ax.set_xlabel(loc.t("plots.date"))


def plot_multivariable_series(
    df: pd.DataFrame,
    panels: list[tuple[str, str, bool]],
    out_path: str | Path,
    loc: Locale | None = None,
) -> Path:
    """
    Grafica una serie temporal de 2 o 3 paneles compartiendo el eje X.
    Cada tupla de `panels` es: (columna, etiqueta_y, es_direccion).
    """
    loc = resolve_locale(loc)
    apply_plot_style()
    n = len(panels)
    fig, axes = plt.subplots(n, 1, figsize=(13, 2.7 * n), sharex=True)
    if n == 1:
        axes = [axes]

    letters = ["a", "b", "c", "d"]
    for ax, (col, ylabel, is_dir), letter in zip(axes, panels, letters):
        if is_dir:
            ax.plot(df["time"], df[col], "k.", markersize=1.3, rasterized=True)
            ax.set_ylim(0, 360)
            ax.set_yticks([0, 90, 180, 270, 360])
        else:
            ax.plot(df["time"], df[col], "k-", linewidth=0.55)
            ax.set_ylim(bottom=0)

        ax.set_ylabel(ylabel)
        ax.grid(True)
        ax.text(
            0.985,
            0.84,
            letter,
            transform=ax.transAxes,
            fontsize=13,
            fontweight="bold",
            ha="right",
        )

    _format_time_axis(axes[-1], df["time"], loc=loc)
    fig.tight_layout()
    return save_and_close(fig, out_path)


def plot_sea_level_series(
    df: pd.DataFrame,
    trend_res: SeaLevelTrendResult,
    out_path: str | Path,
    loc: Locale | None = None,
) -> Path:
    """Grafica la serie diaria de SLA, media móvil de 12 meses y tendencia desestacionalizada."""
    loc = resolve_locale(loc)
    apply_plot_style()
    fig, ax = plt.subplots(figsize=(10, 4.2))

    times = pd.to_datetime(df["time"])
    vals = df["swl"].to_numpy(dtype=float)

    ax.plot(
        times,
        vals,
        color="#5b9bd5",
        linewidth=0.75,
        alpha=0.65,
        label=loc.t("plots.sl_daily"),
    )

    monthly = trend_res.monthly_series
    if monthly["rolling_12m"].notna().any():
        ax.plot(
            monthly["time"],
            monthly["rolling_12m"],
            color="#1b4f72",
            linewidth=1.8,
            label=loc.t("plots.sl_rolling_12m"),
        )

    sig_txt = (
        loc.t("plots.sl_sig_yes")
        if trend_res.is_significant
        else loc.t("plots.sl_sig_no", p=trend_res.p_value)
    )
    trend_label = loc.t(
        "plots.sl_trend_label",
        trend=trend_res.trend_mm_yr,
        ci=trend_res.trend_ci95_mm_yr,
        sig=sig_txt,
    )
    ax.plot(times, trend_res.trend_line, "r--", linewidth=1.8, label=trend_label)

    max_abs = max(float(np.nanmax(np.abs(vals))) * 1.15, 0.05)
    ax.set_ylim(-max_abs, max_abs)
    ax.axhline(0.0, color="#666666", linewidth=0.7, linestyle=":")

    ax.set_ylabel(loc.t("vars.sea_level_sla"))
    _format_time_axis(ax, times, loc=loc)
    ax.grid(True, linestyle="--", alpha=0.45)
    ax.legend(loc="upper left", frameon=True, facecolor="white", framealpha=0.9, fontsize=8.5)

    fig.tight_layout()
    return save_and_close(fig, out_path)


def plot_sea_level_seasonal(
    trend_res: SeaLevelTrendResult,
    out_path: str | Path,
    loc: Locale | None = None,
) -> Path:
    """Grafica el ciclo estacional mensual del nivel del mar (media, IQR, P5-P95 y armónico)."""
    loc = resolve_locale(loc)
    apply_plot_style()
    fig, ax = plt.subplots(figsize=(8.8, 4.2))

    st = trend_res.seasonal_table.reset_index()
    months = st["mes_num"].to_numpy()
    labels = [loc.months_abbr[int(m) - 1] for m in months]

    ax.fill_between(
        months,
        st["p05"],
        st["p95"],
        color="#a6cee3",
        alpha=0.35,
        label=loc.t("plots.sl_env_p5_p95"),
    )
    ax.fill_between(
        months,
        st["p25"],
        st["p75"],
        color="#1f78b4",
        alpha=0.30,
        label=loc.t("plots.sl_iqr_p25_p75"),
    )
    ax.plot(
        months,
        st["media"],
        "o-",
        color="#084594",
        linewidth=2.0,
        markersize=5.5,
        label=loc.t("plots.sl_monthly_mean"),
    )
    ax.plot(
        months,
        st["armonico"],
        "--",
        color="#d62728",
        linewidth=1.5,
        label=loc.t("plots.sl_harmonic"),
    )
    ax.axhline(0.0, color="#666666", linewidth=0.7, linestyle=":")

    ax.set_xticks(months)
    ax.set_xticklabels(labels)
    ax.set_xlim(0.7, 12.3)
    ax.set_xlabel(loc.t("plots.month"))
    ax.set_ylabel(loc.t("vars.sea_level_sla"))
    ax.set_title(loc.t("plots.sl_seasonal_title"), fontsize=11)
    ax.grid(True, linestyle="--", alpha=0.45)
    ax.legend(loc="upper left", frameon=True, facecolor="white", framealpha=0.9, fontsize=8.5)

    fig.tight_layout()
    return save_and_close(fig, out_path)
