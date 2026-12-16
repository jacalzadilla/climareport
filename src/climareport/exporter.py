"""Exportación de tablas (.csv/.xlsx) y resumen estructurado (summary.json)."""

from datetime import datetime, timezone
import hashlib
from importlib.metadata import PackageNotFoundError, version as pkg_version
import json
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from climareport.analysis.directional import DirectionalResult, JointHsTpResult
from climareport.analysis.distributions import DistributionAnalysisResult
from climareport.analysis.extremes import PotGpdResult
from climareport.analysis.trends import SeaLevelTrendResult
from climareport.i18n import Locale, load_locale
from climareport.loaders import LoadedDataset
from climareport.registry_db import upsert_report_record


# Tablas que ya vienen con redondeo específico por columna (no forzar .round(2))
_PRESERVE_PRECISION_KEYS = {
    "summary_describe",
    "sources",
    "monthly_wind",
    "monthly_wave",
    "monthly_current",
    "workability",
    "return_periods",
    "periodos_retorno",
}



def get_engine_version() -> str:
    """Devuelve la versión instalada de climareport (o '0.1.0' en entorno local)."""
    try:
        return pkg_version("climareport")
    except PackageNotFoundError:
        return "0.1.0"


def generate_report_id(
    site_name: str,
    target_lat: float,
    target_lon: float,
    start_date: str,
    end_date: str,
    lang: str = "es",
    date_str: str | None = None,
) -> str:
    """Genera un folio único y trazable (p. ej., CR-20261216-A1B2C3-ES)."""
    stamp = date_str or datetime.now(timezone.utc).strftime("%Y%m%d")
    raw = f"{site_name}|{target_lat:.4f}|{target_lon:.4f}|{start_date}|{end_date}".encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()[:6].upper()
    return f"CR-{stamp}-{digest}-{lang.upper()}"


def _json_default(obj: Any) -> Any:
    """Convierte tipos de NumPy, Pandas y Path a tipos nativos de JSON."""
    if isinstance(obj, (np.floating,)):
        return float(obj)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, (pd.Timestamp, datetime)):
        return obj.isoformat()
    if isinstance(obj, Path):
        return obj.as_posix()
    raise TypeError(f"Tipo no serializable a JSON: {type(obj)}")


def build_return_periods_table(
    pot_results: dict[str, PotGpdResult],
    loc: Locale | None = None,
) -> pd.DataFrame:
    """Consolida en una sola tabla los niveles de retorno de viento, oleaje y corrientes."""
    first = next(iter(pot_results.values()))
    periods = sorted(first.return_levels.keys())

    if loc is not None:
        index_name = loc.t("cols.return_period")
        labels = {
            "wind": loc.t("cols.wind_rp"),
            "wave": loc.t("vars.wave_hs"),
            "current": loc.t("cols.current_rp"),
        }
    else:
        index_name = "PR_anios"
        labels = {
            "wind": "Viento (m/s)",
            "wave": "Oleaje Hs (m)",
            "current": "Corriente (m/s)",
        }

    rows = []
    for T in periods:
        row: dict[str, Any] = {index_name: T}
        for cat, pot in pot_results.items():
            row[labels.get(cat, cat)] = round(pot.return_levels[T], 3)
        rows.append(row)
    return pd.DataFrame(rows).set_index(index_name)


def export_tables(
    tables: Mapping[str, pd.DataFrame],
    tables_dir: str | Path,
    loc: Locale | None = None,
    readme_df: pd.DataFrame | None = None,
    excel_path: str | Path | None = None,
) -> dict[str, Path]:
    """Exporta cada DataFrame a CSV y consolida todos en un libro Excel localizado."""
    tdir = Path(tables_dir)
    tdir.mkdir(parents=True, exist_ok=True)
    exported: dict[str, Path] = {}

    sheet_map = loc.section("sheets") if loc is not None else {}

    # Exporta CSVs individuales preservando precisión en tablas pre-formateadas
    prepared: dict[str, pd.DataFrame] = {}
    for key, df in tables.items():
        df_out = df if key in _PRESERVE_PRECISION_KEYS else df.round(2)
        prepared[key] = df_out
        csv_path = tdir / f"{key}.csv"
        df_out.to_csv(csv_path, encoding="utf-8-sig")
        exported[key] = csv_path

    if excel_path is not None:
        xlsx_path = Path(excel_path)
    elif loc is not None:
        xlsx_path = tdir / f"tablas_climatologia_{loc.code}.xlsx"
    else:
        xlsx_path = tdir / "tablas_climatologia.xlsx"
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)

    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        if readme_df is not None:
            readme_sheet = sheet_map.get("readme", "ReadMe")[:31]
            readme_df.to_excel(writer, sheet_name=readme_sheet, index=False)

        for key, df_out in prepared.items():
            sheet_name = sheet_map.get(key, key)[:31]
            df_out.to_excel(writer, sheet_name=sheet_name, index=True)

    exported["excel_workbook"] = xlsx_path
    return exported


def _serialize_pot(pot: PotGpdResult) -> dict[str, Any]:
    periods = sorted(pot.return_levels.keys())
    # t_plot[0] es el mínimo empírico; t_plot[1:] corresponde a return_periods
    return {
        "percentile": pot.percentile,
        "threshold": round(pot.threshold, 4),
        "n_events": pot.n_events,
        "n_obs_per_year": round(pot.n_obs_per_year, 2),
        "shape_xi": round(pot.shape, 5),
        "scale_sigma": round(pot.scale, 5),
        "return_levels": {
            str(T): {
                "value": round(pot.return_levels[T], 3),
                "ci95_low": round(float(pot.z_low[idx + 1]), 3),
                "ci95_high": round(float(pot.z_high[idx + 1]), 3),
            }
            for idx, T in enumerate(periods)
        },
    }


def _serialize_distribution(dist: DistributionAnalysisResult) -> dict[str, Any]:
    return {
        "mean": round(dist.mean, 4),
        "std": round(dist.std, 4),
        "min": round(dist.min_val, 4),
        "max": round(dist.max_val, 4),
        "percentiles": {str(k): round(v, 4) for k, v in dist.percentiles.items()},
        "best_fit": {
            "name": dist.best_fit.name,
            "r2": round(dist.best_fit.r2, 5),
            "r2_pct": round(dist.best_fit.r2_pct, 2),
            "params": [round(p, 5) for p in dist.best_fit.params],
        },
        "all_r2_pct": {k: round(v, 2) for k, v in dist.all_r2.items()},
    }


def export_summary_json(
    site_name: str,
    target_lat: float,
    target_lon: float,
    start_date: str,
    end_date: str,
    datasets: dict[str, LoadedDataset],
    dir_results: dict[str, DirectionalResult],
    hs_tp_res: JointHsTpResult,
    dist_results: dict[str, DistributionAnalysisResult],
    pot_results: dict[str, PotGpdResult],
    swl_trend: SeaLevelTrendResult,
    figure_paths: dict[str, Path],
    table_paths: dict[str, Path],
    out_dir: Path,
    lang: str = "es",
) -> Path:
    """Construye y guarda outputs/<sitio>/<lang>/summary.json listo para Jinja2/LaTeX."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "summary.json"

    payload = {
        "metadata": {
            "site_name": site_name,
            "language": lang,
            "report_id": generate_report_id(
                site_name=site_name,
                target_lat=target_lat,
                target_lon=target_lon,
                start_date=start_date,
                end_date=end_date,
                lang=lang,
            ),
            "engine_version": get_engine_version(),
            "target_lat": target_lat,
            "target_lon": target_lon,
            "requested_start": start_date,
            "requested_end": end_date,
            "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
        "extraction_nodes": {
            cat: {
                "extracted_lat": round(ds.extracted_lat, 5),
                "extracted_lon": round(ds.extracted_lon, 5),
                "distance_km": round(ds.distance_km, 2),
                "n_records": len(ds.df),
                "period_start": ds.df["time"].min().isoformat(),
                "period_end": ds.df["time"].max().isoformat(),
                "source_files": ds.source_files,
            }
            for cat, ds in datasets.items()
        },
        "directional": {
            cat: {
                "dominant_sector_name": res.dominant_sector_name,
                "dominant_sector_code": res.dominant_sector_code,
                "dominant_sector_deg": res.dominant_sector_deg,
                "dominant_sector_pct": round(res.dominant_sector_pct, 2),
            }
            for cat, res in dir_results.items()
        },
        "wave_joint_hs_tp": {
            "mode_hs_m": round(hs_tp_res.mode_hs, 2),
            "mode_tp_s": round(hs_tp_res.mode_tp, 2),
            "mode_pct": round(hs_tp_res.mode_pct, 2),
        },
        "distributions": {
            cat: _serialize_distribution(res) for cat, res in dist_results.items()
        },
        "extremes_pot_gpd": {
            cat: _serialize_pot(res) for cat, res in pot_results.items()
        },
        "sea_level_trend": {
            "trend_mm_yr": round(swl_trend.trend_mm_yr, 2),
            "trend_ci95_mm_yr": round(swl_trend.trend_ci95_mm_yr, 2),
            "slope_m_yr": round(swl_trend.slope_m_yr, 6),
            "p_value": float(swl_trend.p_value),
            "is_significant": bool(swl_trend.is_significant),
            "r1_autocorr": round(swl_trend.r1_autocorr, 3),
            "n_months": int(swl_trend.n_months),
            "n_eff": round(swl_trend.n_eff, 1),
            "theil_sen_mm_yr": round(swl_trend.theil_sen_mm_yr, 2),
            "theil_sen_ci95_low_mm_yr": round(swl_trend.theil_sen_ci95_low_mm_yr, 2),
            "theil_sen_ci95_high_mm_yr": round(swl_trend.theil_sen_ci95_high_mm_yr, 2),
            "r2": round(swl_trend.r2, 5),
            "range_p99_p1_m": round(swl_trend.range_m, 4),
            "percentiles": {str(k): round(v, 4) for k, v in swl_trend.percentiles.items()},
            "max_val_m": round(swl_trend.max_val_m, 4),
            "max_date": swl_trend.max_date,
            "min_val_m": round(swl_trend.min_val_m, 4),
            "min_date": swl_trend.min_date,
            "duration_years": round(swl_trend.duration_years, 2),
            "is_long_term": bool(swl_trend.is_long_term),
            "seasonal_amplitude_m": round(swl_trend.seasonal_amplitude_m, 4),
            "peak_month_name": swl_trend.peak_month_name,
            "trough_month_name": swl_trend.trough_month_name,
            "variance_pct": {
                "trend": round(swl_trend.var_trend_pct, 2),
                "seasonal": round(swl_trend.var_seasonal_pct, 2),
                "residual": round(swl_trend.var_residual_pct, 2),
            },
        },
        "artifacts": {
            "figures": {k: Path(p).relative_to(out_dir).as_posix() for k, p in figure_paths.items()},
            "tables": {k: Path(p).relative_to(out_dir).as_posix() for k, p in table_paths.items()},
        },
    }

    with summary_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False, default=_json_default)

    upsert_report_record(
        report_id=payload["metadata"]["report_id"],
        site_name=site_name,
        site_slug=out_dir.parent.name,
        lang=lang,
        target_lat=target_lat,
        target_lon=target_lon,
        start_date=start_date,
        end_date=end_date,
        engine_version=payload["metadata"]["engine_version"],
        summary_path=summary_path,
        excel_path=table_paths.get("excel_workbook"),
    )

    return summary_path
