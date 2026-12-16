"""Rosas anuales y estacionales compuestas."""
"""Rosas direccionales compuestas (anual + 4 estacionales) con escalas dinámicas."""

from pathlib import Path
import matplotlib.cm as cm
import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from windrose import WindroseAxes  # noqa: F401 (registra proyección polar 'windrose')

from climareport.plotting.style import apply_plot_style, save_and_close, resolve_locale
from climareport.i18n import Locale


SEASON_MONTHS: list[list[int]] = [
    [1, 2, 3],
    [4, 5, 6],
    [7, 8, 9],
    [10, 11, 12],
]

_NO_DATA_TEXT: dict[str, str] = {
    "es": "Sin datos",
    "en": "No data",
    "fr": "Aucune donnée",
}

def _auto_rose_bins(values: np.ndarray, n_bins: int = 6) -> np.ndarray:
    """Calcula intervalos limpios de magnitud según el percentil 99.5 de la serie."""
    p995 = float(np.nanpercentile(values, 99.5))
    raw_step = max(p995 / n_bins, 0.05)
    nice_steps = [0.05, 0.1, 0.2, 0.25, 0.5, 1.0, 2.0, 5.0]
    step = min(nice_steps, key=lambda s: abs(s - raw_step))
    return np.round(np.arange(0.0, step * (n_bins + 0.5), step), 3)

def _season_label(month_list: list[int], loc: Locale) -> str:
    """Construye el rango trimestral localizado (ej. 'Enero-Marzo', 'Janvier-Mars')."""
    start_m = loc.month_name(month_list[0]).capitalize()
    end_m = loc.month_name(month_list[-1]).capitalize()
    return f"{start_m}-{end_m}"

def _localize_compass_labels(ax, loc: Locale) -> None:
    """Localiza los 8 rumbos cardinales de WindroseAxes según el idioma activo."""
    # Índices pares de compass_16 -> [N, NE, E, SE, S, SO/SW, O/W, NO/NW]
    c8 = loc.compass_16[::2]

    # WindroseAxes usa por defecto 0° en el Este en sentido antihorario;
    # si alguna versión usa 0° en el Norte horario, se adapta automáticamente.
    is_north_cw = (
        np.isclose(ax.get_theta_offset(), np.pi / 2.0)
        and ax.get_theta_direction() == -1
    )
    labels = c8 if is_north_cw else [c8[2], c8[1], c8[0], c8[7], c8[6], c8[5], c8[4], c8[3]]
    ax.set_thetagrids(range(0, 360, 45), labels=labels)


def plot_roses_composite(
    df: pd.DataFrame,
    dir_col: str,
    val_col: str,
    legend_title: str,
    out_path: str | Path,
    bins: np.ndarray | list[float] | None = None,
    loc: Locale | None = None,
) -> Path:
    """Genera una figura única con la rosa anual (a) y las 4 estacionales (b-e)."""
    loc = resolve_locale(loc)
    apply_plot_style()
    if bins is None:
        bins = _auto_rose_bins(df[val_col].values)

    fig = plt.figure(figsize=(12, 14))
    gs = gridspec.GridSpec(3, 4, figure=fig, hspace=0.35, wspace=0.45)

    months = pd.to_datetime(df["time"]).dt.month
    no_data_txt = _NO_DATA_TEXT.get(loc.code, "No data")

    specs = [
        (gs[0, 1:3], loc.t("plots.annual"), df, "a"),
        (gs[1, 0:2], _season_label(SEASON_MONTHS[0], loc), df[months.isin(SEASON_MONTHS[0])], "b"),
        (gs[1, 2:4], _season_label(SEASON_MONTHS[1], loc), df[months.isin(SEASON_MONTHS[1])], "c"),
        (gs[2, 0:2], _season_label(SEASON_MONTHS[2], loc), df[months.isin(SEASON_MONTHS[2])], "d"),
        (gs[2, 2:4], _season_label(SEASON_MONTHS[3], loc), df[months.isin(SEASON_MONTHS[3])], "e"),
    ]

    for grid_pos, title, sub_df, letter in specs:
        if sub_df.empty:
            ax = fig.add_subplot(grid_pos)
            ax.text(0.5, 0.5, f"{title}\n({no_data_txt})", ha="center", va="center")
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

        _localize_compass_labels(ax, loc)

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
            bbox_to_anchor=(1.4, 1.0),
            loc="upper right",
            fontsize=8,
            title_fontsize=8.5,
        )
        ax.text(1.06, -0.06, letter, transform=ax.transAxes, fontsize=13, fontweight="bold")

    return save_and_close(fig, out_path)