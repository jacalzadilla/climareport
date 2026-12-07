"""Series temporales de viento, oleaje, corrientes y nivel del mar."""
"""Series temporales de viento, oleaje, corrientes y nivel del mar."""

from pathlib import Path
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from climareport.analysis.trends import SeaLevelTrendResult
from climareport.plotting.style import apply_plot_style, save_and_close


def _format_time_axis(ax: plt.Axes, times: pd.Series) -> None:
    """Adapta las marcas del eje temporal según la duración total de la serie."""
    t_min, t_max = times.min(), times.max()
    span_days = (t_max - t_min).days

    if span_days >= 700:
        years = pd.date_range(start=t_min, end=t_max, freq="YS")
        step = max(1, len(years) // 32)
        ticks = years[::step]
        ax.set_xticks(ticks)
        ax.set_xticklabels(ticks.year, rotation=45)
        ax.set_xlabel("Año")
    else:
        ax.xaxis.set_major_locator(mdates.AutoDateLocator())
        ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(ax.xaxis.get_major_locator()))
        ax.set_xlabel("Fecha")


def plot_multivariable_series(
    df: pd.DataFrame,
    panels: list[tuple[str, str, bool]],
    out_path: str | Path,
) -> Path:
    """
    Grafica una serie temporal de 2 o 3 paneles compartiendo el eje X.
    Cada tupla de `panels` es: (columna, etiqueta_y, es_direccion).
    """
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

    _format_time_axis(axes[-1], df["time"])
    fig.tight_layout()
    return save_and_close(fig, out_path)


def plot_sea_level_series(
    df: pd.DataFrame,
    trend_res: SeaLevelTrendResult,
    out_path: str | Path,
) -> Path:
    """Grafica la serie temporal de nivel del mar (SWL) y su recta de tendencia."""
    apply_plot_style()
    fig, ax = plt.subplots(figsize=(12, 3.4))

    ax.plot(df["time"], df["swl"], "k-", linewidth=0.75)
    ax.plot(
        df["time"],
        trend_res.trend_line,
        "r--",
        linewidth=1.7,
        label=f"Tendencia ({trend_res.trend_mm_yr:.2f} mm/año)",
    )

    max_abs = float(np.max(np.abs(df["swl"])))
    pad = max(0.15, max_abs * 1.15)
    ax.set_ylim(-pad, pad)
    ax.set_ylabel("SWL (m)")
    ax.legend(loc="upper left")
    ax.grid(True)
    _format_time_axis(ax, df["time"])

    fig.tight_layout()
    return save_and_close(fig, out_path)