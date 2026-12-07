"""Orquestador principal de climareport: descarga, carga, análisis, figuras y exportación."""

import argparse
import logging
from pathlib import Path

from climareport.analysis.directional import build_directional_table, build_hs_tp_table
from climareport.analysis.distributions import analyze_distribution
from climareport.analysis.extremes import compute_pot_gpd
from climareport.analysis.trends import compute_sea_level_trend
from climareport.config import load_datasets_config, load_settings_config
from climareport.downloader import download_site_datasets, slugify_site
from climareport.exporter import (
    build_return_periods_table,
    export_summary_json,
    export_tables,
)
from climareport.loaders import load_site_datasets
from climareport.plotting.maps import plot_extraction_map
from climareport.plotting.roses import plot_roses_composite
from climareport.plotting.statistical import (
    plot_distribution_panel,
    plot_hs_tp_joint,
    plot_pot_gpd,
)
from climareport.plotting.timeseries import (
    plot_multivariable_series,
    plot_sea_level_series,
)
from climareport.reporting.builder import build_latex_report

logger = logging.getLogger(__name__)


def run_site_pipeline(
    site_name: str,
    lat: float,
    lon: float,
    start_date: str,
    end_date: str,
    config_dir: str | Path = "config",
    raw_root: str | Path = "data/raw",
    output_root: str | Path = "outputs",
    overwrite_download: bool = False,
) -> Path:
    """Ejecuta el flujo completo para un sitio y devuelve la ruta a summary.json."""
    datasets_cfg = load_datasets_config(config_dir)
    settings = load_settings_config(config_dir)

    site_slug = slugify_site(site_name)
    out_dir = Path(output_root) / site_slug
    fig_dir = out_dir / "figures"
    tables_dir = out_dir / "tables"

    plot_cfg = settings["plotting"]
    ext = plot_cfg["fig_format"].lstrip(".")

    # 1. Descarga con caché local
    logger.info("=== [1/6] Descarga / caché de datos para '%s' ===", site_name)
    files = download_site_datasets(
        site_name=site_name,
        lat=lat,
        lon=lon,
        start_date=start_date,
        end_date=end_date,
        datasets_cfg=datasets_cfg,
        raw_root=raw_root,
        overwrite=overwrite_download,
        dry_run=False,
    )

    # 2. Carga y estandarización de series
    logger.info("=== [2/6] Lectura de NetCDF y búsqueda de nodos válidos ===")
    datasets = load_site_datasets(files, target_lat=lat, target_lon=lon)

    # 3. Análisis numérico
    logger.info("=== [3/6] Cálculo estadístico, direccional, tendencias y POT-GPD ===")
    percs = settings["percentiles"]
    steps = settings["directional"]["bin_steps"]
    ext_cfg = settings["extremes"]

    dist_results = {
        "wind": analyze_distribution(datasets["wind"].df["speed"], percentiles=percs),
        "wave": analyze_distribution(datasets["wave"].df["hs"], percentiles=percs),
        "current": analyze_distribution(datasets["current"].df["speed"], percentiles=percs),
    }

    # Paso automático para corrientes según régimen de energía (P99 < 0.8 m/s)
    cur_p99 = dist_results["current"].percentiles[99.0]
    cur_step = steps["current_low"] if cur_p99 < 0.8 else steps["current_high"]

    dir_results = {
        "wind": build_directional_table(
            datasets["wind"].df["speed"], datasets["wind"].df["direction"], step=steps["wind"]
        ),
        "wave": build_directional_table(
            datasets["wave"].df["hs"], datasets["wave"].df["dp"], step=steps["wave_hs"]
        ),
        "current": build_directional_table(
            datasets["current"].df["speed"], datasets["current"].df["direction"], step=cur_step
        ),
    }

    hs_tp_res = build_hs_tp_table(
        datasets["wave"].df["hs"],
        datasets["wave"].df["tp"],
        hs_step=steps["wave_hs"],
        tp_step=steps["wave_tp"],
    )

    swl_trend = compute_sea_level_trend(datasets["sea_level"].df)

    pot_results = {}
    for cat, col in [("wind", "speed"), ("wave", "hs"), ("current", "speed")]:
        c_ext = ext_cfg[cat]
        pot_results[cat] = compute_pot_gpd(
            datasets[cat].df,
            val_col=col,
            percentile=c_ext["percentile"],
            decluster_hours=c_ext["decluster_hours"],
            return_periods=ext_cfg["return_periods"],
            n_bootstrap=ext_cfg["n_bootstrap"],
            seed=ext_cfg["seed"],
            min_events=ext_cfg.get("min_events", 5),
        )

    # 4. Generación de las 15 figuras
    logger.info("=== [4/6] Generación de figuras (.%s) ===", ext)
    figure_paths = {
        "viento_serie": plot_multivariable_series(
            datasets["wind"].df,
            [("speed", "Velocidad (m/s)", False), ("direction", "Dirección (°)", True)],
            fig_dir / f"viento_serie.{ext}",
        ),
        "oleaje_serie": plot_multivariable_series(
            datasets["wave"].df,
            [("hs", "$H_s$ (m)", False), ("tp", "$T_p$ (s)", False), ("dp", "$D_p$ (°)", True)],
            fig_dir / f"oleaje_serie.{ext}",
        ),
        "corriente_serie": plot_multivariable_series(
            datasets["current"].df,
            [("speed", "Velocidad (m/s)", False), ("direction", "Dirección (°)", True)],
            fig_dir / f"corriente_serie.{ext}",
        ),
        "nivel_mar_serie": plot_sea_level_series(
            datasets["sea_level"].df, swl_trend, fig_dir / f"nivel_mar_serie.{ext}"
        ),
        "viento_rosas": plot_roses_composite(
            datasets["wind"].df, "direction", "speed", "Velocidad (m/s)", fig_dir / f"viento_rosas.{ext}"
        ),
        "oleaje_rosas": plot_roses_composite(
            datasets["wave"].df, "dp", "hs", "$H_s$ (m)", fig_dir / f"oleaje_rosas.{ext}"
        ),
        "corriente_rosas": plot_roses_composite(
            datasets["current"].df, "direction", "speed", "Velocidad (m/s)", fig_dir / f"corriente_rosas.{ext}"
        ),
        "viento_dist": plot_distribution_panel(
            datasets["wind"].df["speed"], dist_results["wind"],
            "Velocidad del viento (m/s)", "$W$", "m/s",
            fig_dir / f"viento_dist.{ext}", include_fit=True,
        ),
        "oleaje_dist": plot_distribution_panel(
            datasets["wave"].df["hs"], dist_results["wave"],
            "Altura de ola significante (m)", "$H_s$", "m",
            fig_dir / f"oleaje_dist.{ext}", include_fit=True,
        ),
        "corriente_dist": plot_distribution_panel(
            datasets["current"].df["speed"], dist_results["current"],
            "Velocidad de la corriente (m/s)", "$U$", "m/s",
            fig_dir / f"corriente_dist.{ext}", include_fit=False,
        ),
        "oleaje_hs_tp": plot_hs_tp_joint(datasets["wave"].df, fig_dir / f"oleaje_hs_tp.{ext}"),
        "viento_pot": plot_pot_gpd(
            pot_results["wind"], "Velocidad del viento (m/s)", "Intensidad del viento", "m/s",
            fig_dir / f"viento_pot.{ext}",
        ),
        "oleaje_pot": plot_pot_gpd(
            pot_results["wave"], "Altura significativa $H_s$ (m)", "$H_s$", "m",
            fig_dir / f"oleaje_pot.{ext}",
        ),
        "corriente_pot": plot_pot_gpd(
            pot_results["current"], "Velocidad de la corriente (m/s)", "Velocidad corriente", "m/s",
            fig_dir / f"corriente_pot.{ext}",
        ),
        "mapa_ubicacion": plot_extraction_map(
            site_name=site_name,
            target_lat=lat,
            target_lon=lon,
            datasets=datasets,
            out_path=fig_dir / f"mapa_ubicacion.{ext}",
            basemap=plot_cfg.get("map_basemap", "gshhs"),
            gshhs_scale=plot_cfg.get("gshhs_scale", "high"),
            satellite_zoom=plot_cfg.get("satellite_zoom", 10),
        ),
    }

    # 5. Exportación de tablas (.csv / .xlsx) y summary.json
    logger.info("=== [5/6] Exportando tablas y summary.json ===")
    tables = {
        "viento_direccional": dir_results["wind"].table,
        "oleaje_direccional": dir_results["wave"].table,
        "corriente_direccional": dir_results["current"].table,
        "oleaje_hs_tp": hs_tp_res.table,
        "periodos_retorno": build_return_periods_table(pot_results),
    }
    table_paths = export_tables(tables, tables_dir)

    summary_path = export_summary_json(
        site_name=site_name,
        target_lat=lat,
        target_lon=lon,
        start_date=start_date,
        end_date=end_date,
        datasets=datasets,
        dir_results=dir_results,
        hs_tp_res=hs_tp_res,
        dist_results=dist_results,
        pot_results=pot_results,
        swl_trend=swl_trend,
        figure_paths=figure_paths,
        table_paths=table_paths,
        out_dir=out_dir,
    )

    # 6. Generación del reporte LaTeX (.tex y compilación PDF si pdflatex está instalado)
    logger.info("=== [6/6] Generando reporte LaTeX y tablas con mapa de calor ===")
    build_latex_report(summary_path, compile_pdf=True)


    logger.info("Proceso finalizado. Resumen guardado en: %s", summary_path.resolve())
    return summary_path

## Aquí se puede cambiar la configuración de procesamiento (fecha de inicio, fin, sitio, lat/lon) desde la línea de comandos.
def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Genera caracterización climatológica CMEMS.")
    parser.add_argument("--site", default="Caribe 6Y", help="Nombre del sitio de estudio.")
    parser.add_argument("--lat", type=float, default=20.2528, help="Latitud objetivo (grados).")
    parser.add_argument("--lon", type=float, default=-86.5206, help="Longitud objetivo (grados).")
    parser.add_argument("--start", default="2017-01-01", help="Fecha inicial YYYY-MM-DD.")
    parser.add_argument("--end", default="2022-12-31", help="Fecha final YYYY-MM-DD.")
    parser.add_argument("--overwrite", action="store_true", help="Fuerza re-descarga CMEMS.")
    return parser.parse_args()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
    args = _parse_args()
    run_site_pipeline(
        site_name=args.site,
        lat=args.lat,
        lon=args.lon,
        start_date=args.start,
        end_date=args.end,
        overwrite_download=args.overwrite,
    )