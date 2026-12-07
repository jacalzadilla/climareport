"""Mapa de localización comparando coordenada solicitada vs. nodos reales extraídos."""

import logging
from pathlib import Path
import cartopy.crs as ccrs
import cartopy.feature as cfeature
from cartopy.io.img_tiles import GoogleTiles
import matplotlib.pyplot as plt
import numpy as np

from climareport.loaders import LoadedDataset
from climareport.plotting.style import apply_plot_style, save_and_close

logger = logging.getLogger(__name__)

MARKER_STYLES = {
    "wave": {"marker": "s", "color": "#1f77b4", "size": 95, "label": "Oleaje (WAVERYS)", "fill": True},
    "wind": {"marker": "o", "color": "#2ca02c", "size": 120, "label": "Viento (CMEMS L4)", "fill": False},
    "current": {"marker": "^", "color": "#ff7f0e", "size": 95, "label": "Corrientes (GLORYS12V1)", "fill": True},
    "sea_level": {"marker": "D", "color": "#9467bd", "size": 65, "label": "Nivel del mar (DUACS)", "fill": True},
}


def _add_vector_basemap(ax: plt.Axes, basemap: str, gshhs_scale: str) -> None:
    """Agrega fondo vectorial (GSHHS alta resolución o Natural Earth 10m)."""
    if basemap == "gshhs":
        ax.set_facecolor("#d8ecf8")
        coast = cfeature.GSHHSFeature(
            scale=gshhs_scale,
            levels=[1, 2],
            facecolor="#e6e2d3",
            edgecolor="#444444",
            linewidth=0.7,
        )
        ax.add_feature(coast, zorder=1)
    else:
        land_10m = cfeature.NaturalEarthFeature(
            "physical", "land", "10m", edgecolor="#444444", facecolor="#e6e2d3"
        )
        ocean_10m = cfeature.NaturalEarthFeature(
            "physical", "ocean", "10m", edgecolor="none", facecolor="#d8ecf8"
        )
        ax.add_feature(ocean_10m, zorder=0)
        ax.add_feature(land_10m, linewidth=0.7, zorder=1)


def plot_extraction_map(
    site_name: str,
    target_lat: float,
    target_lon: float,
    datasets: dict[str, LoadedDataset],
    out_path: str | Path,
    min_half_span_deg: float = 0.6,
    basemap: str = "gshhs",
    gshhs_scale: str = "high",
    satellite_zoom: int = 10,
) -> Path:
    """Genera mapa regional mostrando el punto de referencia y cada nodo oceánico extraído."""
    apply_plot_style()
    data_crs = ccrs.PlateCarree()

    all_lats = [target_lat] + [ds.extracted_lat for ds in datasets.values()]
    all_lons = [target_lon] + [ds.extracted_lon for ds in datasets.values()]

    span_lat = max(min_half_span_deg, (max(all_lats) - min(all_lats)) * 1.8)
    span_lon = max(min_half_span_deg, (max(all_lons) - min(all_lons)) * 1.8)

    center_lat = float(np.mean([min(all_lats), max(all_lats)]))
    center_lon = float(np.mean([min(all_lons), max(all_lons)]))
    extent = [
        center_lon - span_lon,
        center_lon + span_lon,
        center_lat - span_lat,
        center_lat + span_lat,
    ]

    use_satellite = basemap == "satellite"
    if use_satellite:
        tiler = GoogleTiles(style="satellite")
        fig, ax = plt.subplots(figsize=(7.5, 6.5), subplot_kw={"projection": tiler.crs})
        ax.set_extent(extent, crs=data_crs)
        try:
            ax.add_image(tiler, satellite_zoom)
        except Exception as exc:
            logger.warning("No se pudo descargar fondo satelital (%s). Usando GSHHS.", exc)
            _add_vector_basemap(ax, "gshhs", gshhs_scale)
    else:
        fig, ax = plt.subplots(figsize=(7.5, 6.5), subplot_kw={"projection": data_crs})
        ax.set_extent(extent, crs=data_crs)
        _add_vector_basemap(ax, basemap, gshhs_scale)

    # Nodos extraídos por cada base de datos
    for cat, ds in datasets.items():
        st = MARKER_STYLES.get(
            cat,
            {"marker": "o", "color": "#555555", "size": 80, "label": cat, "fill": True},
        )
        face = st["color"] if st["fill"] else "none"
        edge = st["color"] if not st["fill"] else ("white" if use_satellite else "black")
        ax.scatter(
            ds.extracted_lon,
            ds.extracted_lat,
            s=st["size"],
            marker=st["marker"],
            facecolors=face,
            edgecolors=edge,
            linewidths=1.8 if not st["fill"] else 0.9,
            label=f"{st['label']} ({ds.distance_km:.1f} km)",
            transform=data_crs,
            zorder=4,
        )

    # Punto solicitado por el usuario
    ax.scatter(
        target_lon,
        target_lat,
        s=190,
        marker="*",
        color="#d62728",
        edgecolors="white" if use_satellite else "black",
        linewidths=0.8,
        label=f"Referencia: {site_name}",
        transform=data_crs,
        zorder=5,
    )

    grid_color = "#ffffff" if use_satellite else "#555555"
    gl = ax.gridlines(crs=data_crs, draw_labels=True, linestyle="--", alpha=0.5, color=grid_color)
    gl.top_labels = False
    gl.right_labels = False

    ax.set_title(f"Ubicación de nodos de extracción — {site_name}", fontsize=12, pad=10)
    ax.legend(loc="best", frameon=True, facecolor="white", framealpha=0.92, fontsize=8.5)

    fig.tight_layout()
    return save_and_close(fig, out_path)