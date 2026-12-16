"""Tablas estadísticas descriptivas (tipo describe), mensuales, operatividad y fuentes."""

from __future__ import annotations

from datetime import date
from typing import Any, Mapping

import numpy as np
import pandas as pd

from climareport.i18n import Locale
from climareport.loaders import LoadedDataset

DEFAULT_CMEMS_METADATA: dict[str, dict[str, str]] = {
    "wind": {
        "name": "Global Ocean Hourly Reprocessed Sea Surface Wind and Stress (L4)",
        "product_id": "WIND_GLO_PHY_L4_MY_012_006",
        "resolution": "0.25° / 0.125° · 1 h",
        "coverage": "1994–present",
        "doi": "10.48670/moi-00185",
    },
    "wave": {
        "name": "Global Ocean Waves Reanalysis (WAVERYS)",
        "product_id": "GLOBAL_MULTIYEAR_WAV_001_032",
        "resolution": "0.20° · 3 h",
        "coverage": "1980–present",
        "doi": "10.48670/moi-00022",
    },
    "current": {
        "name": "Global Ocean Physics Reanalysis (GLORYS12V1)",
        "product_id": "GLOBAL_MULTIYEAR_PHY_001_030",
        "resolution": "0.083° (1/12°) · 24 h",
        "coverage": "1993–present",
        "doi": "10.48670/moi-00021",
    },
    "sea_level": {
        "name": "Global Ocean Gridded L4 Sea Surface Heights (DUACS)",
        "product_id": "SEALEVEL_GLO_PHY_L4_MY_008_047",
        "resolution": "0.125° · 24 h",
        "coverage": "1993–present",
        "doi": "10.48670/moi-00148",
    },
}


def _describe_series(
    s_raw: pd.Series,
    loc: Locale,
    include_count: bool = True,
    decimals: int = 2,
) -> dict[str, Any]:
    """Calcula estadísticos descriptivos estilo pandas.Series.describe() + P90 y P99."""
    s = pd.to_numeric(s_raw, errors="coerce").dropna()
    total_n = len(s_raw)
    valid_n = len(s)

    row: dict[str, Any] = {}
    if include_count:
        row[loc.t("cols.count")] = int(valid_n)
        row[loc.t("cols.valid_pct")] = round(100.0 * valid_n / total_n, 1) if total_n > 0 else 0.0

    if valid_n == 0:
        for col in (
            loc.t("cols.mean"),
            loc.t("cols.std"),
            loc.t("cols.min"),
            "P25",
            loc.t("cols.median"),
            "P75",
            "P90",
            "P99",
            loc.t("cols.max"),
        ):
            row[col] = np.nan
        return row

    desc = s.describe(percentiles=[0.25, 0.50, 0.75, 0.90, 0.99])
    std_val = float(desc["std"]) if np.isfinite(desc["std"]) else 0.0
    row.update(
        {
            loc.t("cols.mean"): round(float(desc["mean"]), decimals),
            loc.t("cols.std"): round(std_val, decimals),
            loc.t("cols.min"): round(float(desc["min"]), decimals),
            "P25": round(float(desc["25%"]), decimals),
            loc.t("cols.median"): round(float(desc["50%"]), decimals),
            "P75": round(float(desc["75%"]), decimals),
            "P90": round(float(desc["90%"]), decimals),
            "P99": round(float(desc["99%"]), decimals),
            loc.t("cols.max"): round(float(desc["max"]), decimals),
        }
    )
    return row


def build_describe_table(
    datasets: Mapping[str, LoadedDataset],
    loc: Locale,
    include_count: bool = True,
    decimals: int = 2,
) -> pd.DataFrame:
    """Tabla resumen multivariable estilo pandas.describe() (viento, Hs, Tp, corriente, SLA)."""
    specs: list[tuple[str, str, str]] = [
        ("wind", "speed", "vars.wind_speed"),
        ("wave", "hs", "vars.wave_hs"),
        ("wave", "tp", "vars.wave_tp"),
        ("current", "speed", "vars.current_speed"),
        ("sea_level", "swl", "vars.sea_level_sla"),
    ]

    index_col = loc.t("cols.variable")
    rows: list[dict[str, Any]] = []
    for cat, col_name, label_key in specs:
        ds = datasets.get(cat)
        if ds is None or col_name not in ds.df.columns:
            continue
        row = {index_col: loc.t(label_key)}
        row.update(_describe_series(ds.df[col_name], loc=loc, include_count=include_count, decimals=decimals))
        rows.append(row)

    return pd.DataFrame(rows).set_index(index_col)


def build_variable_describe_table(
    df: pd.DataFrame,
    col_specs: list[tuple[str, str]],
    loc: Locale,
    include_count: bool = True,
    decimals: int = 2,
) -> pd.DataFrame:
    """Tabla describe() detallada para una o varias columnas escalares de un DataFrame."""
    index_col = loc.t("cols.parameter")
    rows: list[dict[str, Any]] = []
    for col_name, label in col_specs:
        if col_name not in df.columns:
            continue
        row = {index_col: label}
        row.update(_describe_series(df[col_name], loc=loc, include_count=include_count, decimals=decimals))
        rows.append(row)

    return pd.DataFrame(rows).set_index(index_col)


def build_monthly_stats_table(
    df: pd.DataFrame,
    val_col: str,
    loc: Locale,
    time_col: str = "time",
    decimals: int = 2,
) -> pd.DataFrame:
    """Climatología mensual (Media, Desv. est., Mediana, P90, Máx.) para cualquier variable."""
    clean = df[[time_col, val_col]].dropna().copy()
    clean["month"] = pd.to_datetime(clean[time_col]).dt.month

    index_col = loc.t("cols.month")
    rows: list[dict[str, Any]] = []
    for m in range(1, 13):
        vals = clean.loc[clean["month"] == m, val_col].to_numpy(dtype=float)
        if len(vals) == 0:
            row = {
                index_col: loc.months_full[m - 1],
                loc.t("cols.mean"): np.nan,
                loc.t("cols.std"): np.nan,
                loc.t("cols.median"): np.nan,
                "P90": np.nan,
                loc.t("cols.max"): np.nan,
            }
        else:
            std_val = float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0
            row = {
                index_col: loc.months_full[m - 1],
                loc.t("cols.mean"): round(float(np.mean(vals)), decimals),
                loc.t("cols.std"): round(std_val, decimals),
                loc.t("cols.median"): round(float(np.percentile(vals, 50)), decimals),
                "P90": round(float(np.percentile(vals, 90)), decimals),
                loc.t("cols.max"): round(float(np.max(vals)), decimals),
            }
        rows.append(row)

    return pd.DataFrame(rows).set_index(index_col)


def build_workability_table(
    df: pd.DataFrame,
    val_col: str,
    thresholds: list[float],
    var_symbol: str,
    unit: str,
    loc: Locale,
    time_col: str = "time",
    decimals: int = 1,
) -> pd.DataFrame:
    """Porcentaje del tiempo mensual y anual por debajo de umbrales operativos (< umbral)."""
    clean = df[[time_col, val_col]].dropna().copy()
    clean["month"] = pd.to_datetime(clean[time_col]).dt.month
    all_vals = clean[val_col].to_numpy(dtype=float)

    index_col = loc.t("cols.threshold")
    month_cols = loc.months_abbr
    year_col = loc.t("cols.year")

    rows: list[dict[str, Any]] = []
    for thr in thresholds:
        row: dict[str, Any] = {index_col: f"{var_symbol} < {thr:g} {unit}"}
        for m in range(1, 13):
            vals_m = clean.loc[clean["month"] == m, val_col].to_numpy(dtype=float)
            row[month_cols[m - 1]] = (
                round(100.0 * float(np.mean(vals_m < thr)), decimals) if len(vals_m) > 0 else np.nan
            )
        row[year_col] = (
            round(100.0 * float(np.mean(all_vals < thr)), decimals) if len(all_vals) > 0 else np.nan
        )
        rows.append(row)

    return pd.DataFrame(rows).set_index(index_col)


def _resolve_meta(cat: str, datasets_cfg: Mapping[str, Any] | None) -> dict[str, str]:
    """Combina metadatos de config/datasets.yaml con valores por defecto de CMEMS."""
    base = dict(DEFAULT_CMEMS_METADATA.get(cat, {}))
    if datasets_cfg and isinstance(datasets_cfg.get(cat), Mapping):
        cfg_cat = datasets_cfg[cat]
        for key in ("name", "product_id", "dataset_id", "resolution", "coverage", "doi"):
            if cfg_cat.get(key):
                base[key] = str(cfg_cat[key])
    return base


def build_sources_table(
    datasets: Mapping[str, LoadedDataset],
    loc: Locale,
    datasets_cfg: Mapping[str, Any] | None = None,
    include_node_coords: bool = False,
) -> pd.DataFrame:
    """Tabla de trazabilidad de productos CMEMS (nombre, resolución, cobertura, DOI, distancia)."""
    index_col = loc.t("cols.dataset")
    rows: list[dict[str, Any]] = []

    for cat in ("wind", "wave", "current", "sea_level"):
        ds = datasets.get(cat)
        if ds is None:
            continue
        meta = _resolve_meta(cat, datasets_cfg)
        row: dict[str, Any] = {
            index_col: meta.get("name", cat),
            loc.t("cols.resolution"): meta.get("resolution", "-"),
            loc.t("cols.period"): meta.get("coverage", "-"),
            loc.t("cols.doi"): meta.get("doi", "-"),
        }
        if include_node_coords:
            row[loc.t("cols.latitude")] = round(float(ds.extracted_lat), 4)
            row[loc.t("cols.longitude")] = round(float(ds.extracted_lon), 4)
        row[loc.t("cols.distance_km")] = round(float(ds.distance_km), 1)
        rows.append(row)

    return pd.DataFrame(rows).set_index(index_col)


def build_readme_table(
    site_name: str,
    target_lat: float,
    target_lon: float,
    start_date: str,
    end_date: str,
    loc: Locale,
    datasets_cfg: Mapping[str, Any] | None = None,
    issue_date: str | None = None,
) -> pd.DataFrame:
    """Construye la pestaña inicial Léame / ReadMe / Lisez-moi con metadatos y atribución CMEMS."""
    today_str = issue_date or date.today().isoformat()
    lines = [
        loc.t("readme.engine_title"),
        "",
        f"{loc.t('readme.site_label')}: {site_name}",
        f"{loc.t('readme.coords_label')}: {loc.format_coords(target_lat, target_lon, decimals=4)}",
        f"{loc.t('readme.period_label')}: {start_date} {loc.t('report.to_word')} {end_date}",
        f"{loc.t('readme.generated_label')}: {today_str}",
        "",
        loc.t("readme.credit_line"),
    ]
    for cat in ("wind", "wave", "current", "sea_level"):
        meta = _resolve_meta(cat, datasets_cfg)
        name = meta.get("name", cat)
        prod = meta.get("product_id") or meta.get("dataset_id") or ""
        doi = meta.get("doi", "")
        prod_part = f" ({prod})" if prod else ""
        doi_part = f" — https://doi.org/{doi}" if doi else ""
        lines.append(f"{name}{prod_part}{doi_part}")

    lines.extend(
        [
            "",
            loc.t("readme.licence_line"),
            loc.t("readme.disclaimer_line"),
            loc.t("readme.keep_attribution"),
        ]
    )
    return pd.DataFrame({loc.t("sheets.readme"): lines})
