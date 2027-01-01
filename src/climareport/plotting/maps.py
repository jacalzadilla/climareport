"""Mapa de localización del punto de análisis y nodos de extracción CMEMS."""

import logging
import os
from pathlib import Path

import cartopy.crs as ccrs
import cartopy.feature as cfeature
from cartopy.io.img_tiles import GoogleTiles, OSM
import matplotlib.pyplot as plt
import numpy as np

from climareport.i18n import Locale
from climareport.loaders import LoadedDataset
from climareport.plotting.style import apply_plot_style, resolve_locale, save_and_close

logger = logging.getLogger(__name__)

MARKER_STYLES = {
    "wave": {"marker": "s", "color": "#1f77b4", "size": 95, "fill": True},
    "current": {"marker": "^", "color": "#ff7f0e", "size": 95, "fill": True},
    "sea_level": {"marker": "D", "color": "#9467bd", "size": 65, "fill": True},
    "wind": {"marker": "o", "color": "#2ca02c", "size": 145, "fill": False},
}

# Orden de dibujado: primero rellenos grandes, luego rombo pequeño y al final aro hueco
_DRAW_ORDER = ("wave", "current", "sea_level", "wind")

_NODE_LABELS: dict[str, dict[str, str]] = {
    "es": {
        "wave": "Oleaje (WAVERYS)",
        "wind": "Viento (CMEMS L4)",
        "current": "Corrientes (GLORYS12V1)",
        "sea_level": "Nivel del mar (DUACS)",
    },
    "en": {
        "wave": "Waves (WAVERYS)",
        "wind": "Wind (CMEMS L4)",
        "current": "Currents (GLORYS12V1)",
        "sea_level": "Sea level (DUACS)",
    },
    "fr": {
        "wave": "Houle (WAVERYS)",
        "wind": "Vent (CMEMS L4)",
        "current": "Courants (GLORYS12V1)",
        "sea_level": "Niveau marin (DUACS)",
    },
}


def _add_vector_basemap(ax: plt.Axes, basemap: str, gshhs_scale: str) -> None:
    """Agrega fondo vectorial (GSHHS 'full' ~100-200 m o Natural Earth 10m)."""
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


def _build_tiler(basemap: str):
    """Devuelve (tiler, attribution_text, is_dark_bg) para teselas comerciales."""
    if basemap == "osm":
        tiler = OSM(user_agent="climareport/1.0 (coastal-reports)", cache=True)
        return tiler, "© OpenStreetMap contributors", False

    if basemap == "maptiler_satellite":
        key = os.getenv("MAPTILER_KEY", "").strip()
        if not key:
            raise ValueError("Falta la variable MAPTILER_KEY en .env")
        url = f"https://api.maptiler.com/tiles/satellite-v2/{{z}}/{{x}}/{{y}}.jpg?key={key}"
        return GoogleTiles(url=url, cache=True), "© MapTiler © OpenStreetMap", True

    if basemap == "mapbox_satellite":
        token = os.getenv("MAPBOX_TOKEN", "").strip()
        if not token:
            raise ValueError("Falta la variable MAPBOX_TOKEN en .env")
        url = (
            "https://api.mapbox.com/v4/mapbox.satellite/"
            f"{{z}}/{{x}}/{{y}}@2x.jpg90?access_token={token}"
        )
        return GoogleTiles(url=url, cache=True), "© Mapbox © Maxar", True

    if basemap == "sentinel2":
        url = (
            "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2021_3857/"
            "default/GoogleMapsCompatible/{z}/{y}/{x}.jpg"
        )
        return GoogleTiles(url=url, cache=True), "Sentinel-2 cloudless by EOX (Copernicus)", True

    return None, "", False


def plot_extraction_map(
    site_name: str,
    target_lat: float,
    target_lon: float,
    out_path: str | Path,
    datasets: dict[str, LoadedDataset] | None = None,
    show_nodes: bool = True,
    half_span_deg: float = 0.45,
    basemap: str = "satellite",
    gshhs_scale: str = "full",
    satellite_zoom: int = 10,
    loc: Locale | None = None,
) -> Path:
    """Genera el mapa de localización del punto de referencia y los nodos de extracción."""
    loc = resolve_locale(loc)
    apply_plot_style()
    data_crs = ccrs.PlateCarree()
    show_nodes_active = bool(show_nodes and datasets)

    if show_nodes_active:
        all_lats = [target_lat] + [ds.extracted_lat for ds in datasets.values()]
        all_lons = [target_lon] + [ds.extracted_lon for ds in datasets.values()]
        span_lat = max(half_span_deg, (max(all_lats) - min(all_lats)) * 1.8)
        span_lon = max(half_span_deg, (max(all_lons) - min(all_lons)) * 1.8)
        center_lat = float(np.mean([min(all_lats), max(all_lats)]))
        center_lon = float(np.mean([min(all_lons), max(all_lons)]))
    else:
        span_lat = half_span_deg
        span_lon = half_span_deg
        center_lat = target_lat
        center_lon = target_lon

    extent = [
        center_lon - span_lon,
        center_lon + span_lon,
        center_lat - span_lat,
        center_lat + span_lat,
    ]

    tiler, attribution, is_dark = _build_tiler(basemap)
    if tiler is not None:
        fig, ax = plt.subplots(figsize=(7.5, 6.5), subplot_kw={"projection": tiler.crs})
        ax.set_extent(extent, crs=data_crs)
        try:
            ax.add_image(tiler, satellite_zoom)
        except Exception as exc:
            logger.warning("No se pudo cargar '%s' (%s). Usando GSHHS.", basemap, exc)
            is_dark = False
            attribution = "GSHHS"
            _add_vector_basemap(ax, "gshhs", gshhs_scale)
    else:
        fig, ax = plt.subplots(figsize=(7.5, 6.5), subplot_kw={"projection": data_crs})
        ax.set_extent(extent, crs=data_crs)
        _add_vector_basemap(ax, basemap, gshhs_scale)
        is_dark = False
        attribution = "GSHHS" if basemap == "gshhs" else "Natural Earth"

    # Nodos de extracción CMEMS
    node_labels = _NODE_LABELS.get(loc.code, _NODE_LABELS["en"])
    if show_nodes_active:
        ordered_cats = [c for c in _DRAW_ORDER if c in datasets] + [
            c for c in datasets if c not in _DRAW_ORDER
        ]
        line_color = "#ffffff" if is_dark else "#444444"

        for idx, cat in enumerate(ordered_cats):
            ds = datasets[cat]
            st = MARKER_STYLES.get(
                cat,
                {"marker": "o", "color": "#555555", "size": 80, "fill": True},
            )
            cat_label = node_labels.get(cat, cat)

            # Línea punteada desde el punto de referencia al nodo extraído
            ax.plot(
                [target_lon, ds.extracted_lon],
                [target_lat, ds.extracted_lat],
                linestyle=":",
                linewidth=0.9,
                color=line_color,
                alpha=0.7,
                transform=data_crs,
                zorder=3,
            )

            face = st["color"] if st["fill"] else "none"
            edge = st["color"] if not st["fill"] else ("white" if is_dark else "black")
            ax.scatter(
                ds.extracted_lon,
                ds.extracted_lat,
                s=st["size"],
                marker=st["marker"],
                facecolors=face,
                edgecolors=edge,
                linewidths=2.0 if not st["fill"] else 0.9,
                label=f"{cat_label} ({ds.distance_km:.1f} km)",
                transform=data_crs,
                zorder=4 + idx * 0.1,
            )

    # Punto de análisis de referencia con coordenadas localizadas (N/S, E/O o E/W)
    coords_str = loc.format_coords(target_lat, target_lon, decimals=3)
    ax.scatter(
        target_lon,
        target_lat,
        s=200,
        marker="*",
        color="#d62728",
        edgecolors="white" if is_dark else "black",
        linewidths=0.9,
        label=f"{site_name} ({coords_str})",
        transform=data_crs,
        zorder=5,
    )

    grid_color = "#ffffff" if is_dark else "#555555"
    gl = ax.gridlines(crs=data_crs, draw_labels=True, linestyle="--", alpha=0.5, color=grid_color)
    gl.top_labels = False
    gl.right_labels = False

    title_key = "plots.map_title_nodes" if show_nodes_active else "plots.map_title_point"
    ax.set_title(loc.t(title_key, site=site_name), fontsize=12, pad=10)
    ax.legend(loc="best", frameon=True, facecolor="white", framealpha=0.92, fontsize=9)

    ax.text(
        0.99,
        0.01,
        attribution,
        transform=ax.transAxes,
        ha="right",
        va="bottom",
        fontsize=7,
        color="white" if is_dark else "#333333",
        bbox=dict(facecolor="black" if is_dark else "white", alpha=0.55, edgecolor="none", pad=2),
        zorder=6,
    )
    fig.tight_layout()
    return save_and_close(fig, out_path)