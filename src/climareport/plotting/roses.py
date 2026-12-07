"""Rosas anuales y estacionales compuestas."""
"""Rosas direccionales compuestas (anual + 4 estacionales) con escalas dinámicas."""

from pathlib import Path
import matplotlib.cm as cm
import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from windrose import WindroseAxes  # noqa: F401 (registra proyección polar 'windrose')

from climareport.plotting.style import apply_plot_style, save_and_close

SEASONS = [
    ("Enero-Marzo", [1, 2, 3]),
    ("Abril-Junio", [4, 5, 6]),
    ("Julio-Septiembre", [7, 8, 9]),
    ("Octubre-Diciembre", [10, 11, 12]),
]


def _auto_rose_bins(values: np.ndarray, n_bins: int = 6) -> np.ndarray:
    """Calcula intervalos limpios de magnitud según el percentil 99.5 de la serie."""
    p995 = float(np.nanpercentile(values, 99.5))
    raw_step = max(p995 / n_bins, 0.05)
    nice_steps = [0.05, 0.1, 0.2, 0.25, 0.5, 1.0, 2.0, 5.0]
    step = min(nice_steps, key=lambda s: abs(s - raw_step))
    return np.round(np.arange(0.0, step * (n_bins + 0.5), step), 3)


def plot_roses_composite(
    df: pd.DataFrame,
    dir_col: str,
    val_col: str,
    legend_title: str,
    out_path: str | Path,
    bins: np.ndarray | list[float] | None = None,
) -> Path:
    """Genera una figura única con la rosa anual (a) y las 4 estacionales (b-e)."""
    apply_plot_style()
    if bins is None:
        bins = _auto_rose_bins(df[val_col].values)

    fig = plt.figure(figsize=(12, 14))
    gs = gridspec.GridSpec(3, 4, figure=fig, hspace=0.35, wspace=0.45)

    months = df["time"].dt.month
    specs = [
        (gs[0, 1:3], "Anual", df, "a"),
        (gs[1, 0:2], SEASONS[0][0], df[months.isin(SEASONS[0][1])], "b"),
        (gs[1, 2:4], SEASONS[1][0], df[months.isin(SEASONS[1][1])], "c"),
        (gs[2, 0:2], SEASONS[2][0], df[months.isin(SEASONS[2][1])], "d"),
        (gs[2, 2:4], SEASONS[3][0], df[months.isin(SEASONS[3][1])], "e"),
    ]

    for grid_pos, title, sub_df, letter in specs:
        if sub_df.empty:
            ax = fig.add_subplot(grid_pos)
            ax.text(0.5, 0.5, f"{title}\n(Sin datos)", ha="center", va="center")
            ax.axis("off")
            continue

        ax = fig.add_subplot(grid_pos, projection="windrose")
        ax.bar(
            sub_df[dir_col].values,
            sub_df[val_col].values,
            normed=True,
            opening=0.95,
            edgecolor="white",
            bins=bins,
            cmap=cm.jet,
        )

        # Escala radial dinámica sobre la suma del sector más frecuente
        max_freq = float(np.max(ax._info["table"].sum(axis=0)))
        rmax = max(20, int(np.ceil(max_freq / 10.0) * 10))
        rstep = 5 if rmax <= 25 else 10
        yticks = list(range(rstep, rmax + 1, rstep))

        ax.set_yticks(yticks)
        ax.set_yticklabels([f"{y}%" for y in yticks], fontsize=9)
        ax.set_ylim(0, rmax)
        ax.set_title(title, fontsize=11, pad=12)
        ax.legend(
            title=legend_title,
            bbox_to_anchor=(1.32, 1.0),
            loc="upper right",
            fontsize=8,
            title_fontsize=8.5,
        )
        ax.text(1.06, -0.06, letter, transform=ax.transAxes, fontsize=13, fontweight="bold")

    return save_and_close(fig, out_path)