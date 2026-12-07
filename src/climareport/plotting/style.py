"""Estilos globales de matplotlib (fuentes, DPI, colores)."""
"""Estilos globales de matplotlib para figuras del reporte climatológico."""

from pathlib import Path
import matplotlib

matplotlib.use("Agg")  # Backend no interactivo para generación automática
import matplotlib.pyplot as plt


def apply_plot_style() -> None:
    """Aplica estilo tipográfico y de cuadrícula consistente a todas las figuras."""
    plt.rcParams.update(
        {
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "axes.edgecolor": "#333333",
            "axes.linewidth": 0.9,
            "axes.labelsize": 11,
            "axes.titlesize": 12,
            "xtick.labelsize": 9.5,
            "ytick.labelsize": 9.5,
            "legend.fontsize": 9,
            "grid.linestyle": "--",
            "grid.alpha": 0.4,
            "savefig.dpi": 300,
            "savefig.bbox": "tight",
        }
    )


def save_and_close(fig: plt.Figure, out_path: str | Path) -> Path:
    """Crea la carpeta destino si no existe, guarda la figura y libera memoria."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path)
    plt.close(fig)
    return out_path