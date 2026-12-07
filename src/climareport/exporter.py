"""Exportación de tablas (.csv/.xlsx) y resumen estructurado (summary.json)."""

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from climareport.analysis.directional import DirectionalResult, JointHsTpResult
from climareport.analysis.distributions import DistributionAnalysisResult
from climareport.analysis.extremes import PotGpdResult
from climareport.analysis.trends import SeaLevelTrendResult
from climareport.loaders import LoadedDataset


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
        return str(obj)
    raise TypeError(f"Tipo no serializable a JSON: {type(obj)}")


def build_return_periods_table(pot_results: dict[str, PotGpdResult]) -> pd.DataFrame:
    """Consolida en una sola tabla los niveles de retorno de viento, oleaje y corrientes."""
    first = next(iter(pot_results.values()))
    periods = sorted(first.return_levels.keys())

    labels = {
        "wind": "Viento (m/s)",
        "wave": "Oleaje Hs (m)",
        "current": "Corriente (m/s)",
    }
    rows = []
    for T in periods:
        row: dict[str, Any] = {"PR_anios": T}
        for cat, pot in pot_results.items():
            row[labels.get(cat, cat)] = round(pot.return_levels[T], 3)
        rows.append(row)
    return pd.DataFrame(rows).set_index("PR_anios")


def export_tables(tables: dict[str, pd.DataFrame], tables_dir: Path) -> dict[str, Path]:
    """Exporta cada DataFrame a CSV y consolida todos en un solo libro Excel."""
    tables_dir.mkdir(parents=True, exist_ok=True)
    exported: dict[str, Path] = {}

    for name, df in tables.items():
        csv_path = tables_dir / f"{name}.csv"
        df.round(2).to_csv(csv_path, encoding="utf-8-sig")
        exported[name] = csv_path

    xlsx_path = tables_dir / "tablas_climatologia.xlsx"
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        for name, df in tables.items():
            # Excel limita los nombres de pestaña a 31 caracteres
            df.round(2).to_excel(writer, sheet_name=name[:31])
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
) -> Path:
    """Construye y guarda outputs/<sitio>/summary.json listo para Jinja2/LaTeX."""
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "summary.json"

    payload = {
        "metadata": {
            "site_name": site_name,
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
            "trend_mm_yr": round(swl_trend.trend_mm_yr, 3),
            "slope_m_yr": round(swl_trend.slope_m_yr, 6),
            "r2": round(swl_trend.r2, 5),
            "p_value": float(swl_trend.p_value),
            "range_p99_p1_m": round(swl_trend.range_m, 4),
        },
        "artifacts": {
            "figures": {k: str(p.relative_to(out_dir)) for k, p in figure_paths.items()},
            "tables": {k: str(p.relative_to(out_dir)) for k, p in table_paths.items()},
        },
    }

    with summary_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False, default=_json_default)

    return summary_path