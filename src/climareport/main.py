"""Orquestador principal de climareport: descarga, carga, análisis, figuras y exportación."""

import argparse
import logging
from pathlib import Path
import pandas as pd

from climareport.analysis.directional import build_directional_table, build_hs_tp_table
from climareport.analysis.distributions import analyze_distribution
from climareport.analysis.extremes import compute_pot_gpd
from climareport.analysis.summary_tables import (
    build_describe_table,
    build_monthly_stats_table,
    build_readme_table,
    build_sources_table,
    build_workability_table,
)
from climareport.analysis.trends import SeaLevelTrendResult, compute_sea_level_trend
from climareport.config import load_datasets_config, load_settings_config
from climareport.downloader import download_site_datasets, slugify_site
from climareport.exporter import (
    build_return_periods_table,
    export_summary_json,
    export_tables,
)
from climareport.i18n import Locale, load_locale, resolve_languages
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
    plot_sea_level_seasonal,
    plot_sea_level_series,
)
from climareport.reporting.builder import build_latex_report
from climareport.reporting.docx_builder import build_docx_report

logger = logging.getLogger(__name__)

_POT_SHORT_VAR: dict[str, dict[str, str]] = {
    "es": {"wind": "Intensidad del viento", "wave": "$H_s$", "current": "Velocidad corriente"},
    "en": {"wind": "Wind speed", "wave": "$H_s$", "current": "Current speed"},
    "fr": {"wind": "Vitesse du vent", "wave": "$H_s$", "current": "Vitesse courant"},
}


def _localize_sea_level_monthly(swl_trend: SeaLevelTrendResult, loc: Locale) -> pd.DataFrame:
    """Traduce índice y columnas principales de la tabla estacional de nivel del mar."""
    st = swl_trend.seasonal_table.reset_index().copy()
    month_col = loc.t("cols.month")
    if "mes_num" in st.columns:
        st[month_col] = [loc.months_full[int(m) - 1] for m in st["mes_num"]]
    elif "mes" in st.columns:
        st[month_col] = st["mes"]
    drop_cols = [c for c in ("mes", "mes_num", "index") if c in st.columns]
    st = st.drop(columns=drop_cols).set_index(month_col)
    rename_map = {
        "media": loc.t("cols.mean"),
        "mediana": loc.t("cols.median"),
        "armonico": loc.t("plots.sl_harmonic"),
        "p05": "P5",
        "p25": "P25",
        "p75": "P75",
        "p95": "P95",
    }
    return st.rename(columns={k: v for k, v in rename_map.items() if k in st.columns})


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
    map_basemap: str | None = None,
    lang: str = "es",
    compile_pdf: bool = True,
    export_docx: bool = False,
) -> dict[str, Path]:
    """Ejecuta el flujo completo para un sitio en uno o varios idiomas (es, en, fr, all)."""
    languages = resolve_languages(lang)
    datasets_cfg = load_datasets_config(config_dir)
    settings = load_settings_config(config_dir)

    site_slug = slugify_site(site_name)
    site_root = Path(output_root) / site_slug

    plot_cfg = settings["plotting"]
    ext = plot_cfg["fig_format"].lstrip(".")
    hs_thresholds = settings.get("workability", {}).get("hs_thresholds_m", [0.5, 1.0, 1.5, 2.0, 2.5])

    # ==========================================================
    # FASE A: Descarga, carga y cálculo numérico (UNA SOLA VEZ)
    # ==========================================================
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

    logger.info("=== [2/6] Lectura de NetCDF y búsqueda de nodos válidos ===")
    datasets = load_site_datasets(files, target_lat=lat, target_lon=lon)

    logger.info("=== [3/6] Cálculo estadístico, tendencias y POT-GPD ===")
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

    # ==========================================================
    # FASE B: Presentación localizada (figuras, tablas, PDF)
    # ==========================================================
    summaries: dict[str, Path] = {}

    for lang_code in languages:
        loc = load_locale(lang_code, config_dir=config_dir)
        out_dir = site_root / lang_code
        fig_dir = out_dir / "figures"
        tables_dir = out_dir / "tables"

        logger.info("=== [%s] Generando tablas direccionales, estadísticas y figuras (.%s) ===", lang_code.upper(), ext)

        dir_results = {
            "wind": build_directional_table(
                datasets["wind"].df["speed"], datasets["wind"].df["direction"], step=steps["wind"], loc=loc
            ),
            "wave": build_directional_table(
                datasets["wave"].df["hs"], datasets["wave"].df["dp"], step=steps["wave_hs"], loc=loc
            ),
            "current": build_directional_table(
                datasets["current"].df["speed"], datasets["current"].df["direction"], step=cur_step, loc=loc
            ),
        }

        hs_tp_res = build_hs_tp_table(
            datasets["wave"].df["hs"],
            datasets["wave"].df["tp"],
            hs_step=steps["wave_hs"],
            tp_step=steps["wave_tp"],
            loc=loc,
        )

        # 4. Figuras localizadas
        pot_short = _POT_SHORT_VAR.get(lang_code, _POT_SHORT_VAR["en"])
        figure_paths = {
            "viento_serie": plot_multivariable_series(
                datasets["wind"].df,
                [
                    ("speed", loc.t("vars.wind_speed"), False),
                    ("direction", loc.t("vars.wind_dir"), True),
                ],
                fig_dir / f"viento_serie.{ext}",
                loc=loc,
            ),
            "oleaje_serie": plot_multivariable_series(
                datasets["wave"].df,
                [
                    ("hs", loc.t("vars.wave_hs_math"), False),
                    ("tp", loc.t("vars.wave_tp_math"), False),
                    ("dp", loc.t("vars.wave_dp_math"), True),
                ],
                fig_dir / f"oleaje_serie.{ext}",
                loc=loc,
            ),
            "corriente_serie": plot_multivariable_series(
                datasets["current"].df,
                [
                    ("speed", loc.t("vars.current_speed"), False),
                    ("direction", loc.t("vars.current_dir"), True),
                ],
                fig_dir / f"corriente_serie.{ext}",
                loc=loc,
            ),
            "nivel_mar_serie": plot_sea_level_series(
                datasets["sea_level"].df, swl_trend, fig_dir / f"nivel_mar_serie.{ext}", loc=loc
            ),
            "viento_rosas": plot_roses_composite(
                datasets["wind"].df, "direction", "speed", loc.t("vars.wind_speed"),
                fig_dir / f"viento_rosas.{ext}", loc=loc,
            ),
            "oleaje_rosas": plot_roses_composite(
                datasets["wave"].df, "dp", "hs", loc.t("vars.wave_hs_math"),
                fig_dir / f"oleaje_rosas.{ext}", loc=loc,
            ),
            "corriente_rosas": plot_roses_composite(
                datasets["current"].df, "direction", "speed", loc.t("vars.current_speed"),
                fig_dir / f"corriente_rosas.{ext}", loc=loc,
            ),
            "viento_dist": plot_distribution_panel(
                datasets["wind"].df["speed"], dist_results["wind"],
                loc.t("vars.wind_speed"), "$W$", "m/s",
                fig_dir / f"viento_dist.{ext}", include_fit=True, loc=loc,
            ),
            "oleaje_dist": plot_distribution_panel(
                datasets["wave"].df["hs"], dist_results["wave"],
                loc.t("vars.wave_hs_math"), "$H_s$", "m",
                fig_dir / f"oleaje_dist.{ext}", include_fit=True, loc=loc,
            ),
            "corriente_dist": plot_distribution_panel(
                datasets["current"].df["speed"], dist_results["current"],
                loc.t("vars.current_speed"), "$U$", "m/s",
                fig_dir / f"corriente_dist.{ext}", include_fit=False, loc=loc,
            ),
            "oleaje_hs_tp": plot_hs_tp_joint(
                datasets["wave"].df, fig_dir / f"oleaje_hs_tp.{ext}", loc=loc
            ),
            "viento_pot": plot_pot_gpd(
                pot_results["wind"], loc.t("vars.wind_speed"), pot_short["wind"], "m/s",
                fig_dir / f"viento_pot.{ext}", loc=loc,
            ),
            "oleaje_pot": plot_pot_gpd(
                pot_results["wave"], loc.t("vars.wave_hs_math"), pot_short["wave"], "m",
                fig_dir / f"oleaje_pot.{ext}", loc=loc,
            ),
            "corriente_pot": plot_pot_gpd(
                pot_results["current"], loc.t("vars.current_speed"), pot_short["current"], "m/s",
                fig_dir / f"corriente_pot.{ext}", loc=loc,
            ),
            "nivel_mar_estacional": plot_sea_level_seasonal(
                swl_trend, fig_dir / f"nivel_mar_estacional.{ext}", loc=loc
            ),
            "mapa_ubicacion": plot_extraction_map(
                site_name=site_name,
                target_lat=lat,
                target_lon=lon,
                out_path=fig_dir / f"mapa_ubicacion.{ext}",
                datasets=datasets,
                show_nodes=plot_cfg.get("show_extraction_nodes", False),
                half_span_deg=plot_cfg.get("map_half_span_deg", 0.45),
                basemap=map_basemap or plot_cfg.get("map_basemap", "satellite"),
                gshhs_scale=plot_cfg.get("gshhs_scale", "full"),
                satellite_zoom=plot_cfg.get("satellite_zoom", 10),
                loc=loc,
            ),
        }

        # 5. Exportación de tablas (.csv / .xlsx con describe, mensuales, operatividad, fuentes y Léame)
        logger.info("=== [5/6] [%s] Exportando tablas CSV/Excel y summary.json ===", lang_code.upper())
        readme_df = build_readme_table(
            site_name=site_name,
            target_lat=lat,
            target_lon=lon,
            start_date=start_date,
            end_date=end_date,
            loc=loc,
            datasets_cfg=datasets_cfg,
        )
        tables = {
            "summary_describe": build_describe_table(datasets, loc=loc, include_count=True),
            "sources": build_sources_table(datasets, loc=loc, datasets_cfg=datasets_cfg, include_node_coords=True),
            "monthly_wind": build_monthly_stats_table(datasets["wind"].df, "speed", loc=loc),
            "monthly_wave": build_monthly_stats_table(datasets["wave"].df, "hs", loc=loc),
            "monthly_current": build_monthly_stats_table(datasets["current"].df, "speed", loc=loc),
            "monthly_sea_level": _localize_sea_level_monthly(swl_trend, loc=loc),
            "dir_wind": dir_results["wind"].table,
            "dir_wave": dir_results["wave"].table,
            "dir_current": dir_results["current"].table,
            "hs_tp": hs_tp_res.table,
            "workability": build_workability_table(
                datasets["wave"].df,
                val_col="hs",
                thresholds=hs_thresholds,
                var_symbol="Hs",
                unit="m",
                loc=loc,
            ),
            "return_periods": build_return_periods_table(pot_results, loc=loc),
        }
        table_paths = export_tables(
            tables=tables,
            tables_dir=tables_dir,
            loc=loc,
            readme_df=readme_df,
            excel_path=out_dir / f"tablas_climatologia_{lang_code}.xlsx",
        )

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
            lang=lang_code,
        )

        # 6. Generación del reporte LaTeX (.tex y compilación PDF, misma estructura traducida)
        logger.info("=== [6/6] [%s] Generando reporte LaTeX y PDF ===", lang_code.upper())
        build_latex_report(
            summary_path,
            compile_pdf=compile_pdf,
            lang=lang_code,
            config_dir=config_dir,
        )
        if export_docx:
            logger.info("=== [6/6] [%s] Generando informe editable en Word (.docx) ===", lang_code.upper())
            build_docx_report(
                summary_path,
                lang=lang_code,
                config_dir=config_dir,
            )
        summaries[lang_code] = summary_path

    logger.info("Proceso finalizado para idiomas: %s", ", ".join(summaries.keys()))
    return summaries


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Genera caracterización climatológica CMEMS.")
    parser.add_argument("--site", default="Caribe 6Y", help="Nombre del sitio de estudio.")
    parser.add_argument("--lat", type=float, default=20.2528, help="Latitud objetivo (grados).")
    parser.add_argument("--lon", type=float, default=-86.5206, help="Longitud objetivo (grados).")
    parser.add_argument("--start", default="2017-01-01", help="Fecha inicial YYYY-MM-DD.")
    parser.add_argument("--end", default="2022-12-31", help="Fecha final YYYY-MM-DD.")
    parser.add_argument(
        "--lang",
        default="es",
        help="Idioma(s) del reporte: es, en, fr, lista separada por coma (ej. es,en) o 'all'.",
    )
    parser.add_argument("--overwrite", action="store_true", help="Fuerza re-descarga CMEMS.")
    parser.add_argument(
        "--map",
        default=None,
        choices=[
            "satellite",
            "gshhs",
            "natural_earth",
            "osm",
            "maptiler_satellite",
            "mapbox_satellite",
            "sentinel2",
        ],
        help="Sobrescribe el mapa base de settings.yaml.",
    )
    parser.add_argument("--no-pdf", action="store_true", help="Genera el .tex sin ejecutar pdflatex.")
    parser.add_argument("--docx", action="store_true", help="Exporta también el informe editable en Microsoft Word (.docx).")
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
        map_basemap=args.map,
        lang=args.lang,
        compile_pdf=not args.no_pdf,
        export_docx=args.docx,
    )