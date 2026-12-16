"""Pruebas unitarias para las tablas estadísticas (describe, mensuales, operatividad, fuentes)."""

from dataclasses import dataclass
from pathlib import Path
import numpy as np
import pandas as pd
import pytest

from climareport.analysis.summary_tables import (
    build_describe_table,
    build_monthly_stats_table,
    build_readme_table,
    build_sources_table,
    build_variable_describe_table,
    build_workability_table,
)
from climareport.i18n import SUPPORTED_LANGS, load_locale


@dataclass
class _DummyDataset:
    df: pd.DataFrame
    extracted_lat: float
    extracted_lon: float
    distance_km: float


def _make_dummy_datasets() -> dict[str, _DummyDataset]:
    rng = np.random.default_rng(42)
    times_h = pd.date_range("2020-01-01", "2021-12-31", freq="6h")
    times_d = pd.date_range("2020-01-01", "2021-12-31", freq="D")

    wind_df = pd.DataFrame(
        {
            "time": times_h,
            "speed": rng.weibull(2.0, size=len(times_h)) * 6.0,
            "direction": rng.uniform(0, 360, size=len(times_h)),
        }
    )
    wave_df = pd.DataFrame(
        {
            "time": times_h,
            "hs": rng.gamma(2.2, 0.45, size=len(times_h)),
            "tp": rng.normal(7.0, 1.5, size=len(times_h)).clip(2.0, 18.0),
            "dp": rng.uniform(0, 360, size=len(times_h)),
        }
    )
    cur_df = pd.DataFrame(
        {
            "time": times_d,
            "speed": rng.gamma(2.0, 0.12, size=len(times_d)),
            "direction": rng.uniform(0, 360, size=len(times_d)),
        }
    )
    sl_df = pd.DataFrame(
        {
            "time": times_d,
            "swl": rng.normal(0.0, 0.08, size=len(times_d)),
        }
    )

    return {
        "wind": _DummyDataset(wind_df, 21.3125, -89.6875, 3.4),
        "wave": _DummyDataset(wave_df, 21.4000, -89.6000, 12.1),
        "current": _DummyDataset(cur_df, 21.3333, -89.6667, 4.8),
        "sea_level": _DummyDataset(sl_df, 21.3125, -89.6875, 3.4),
    }


@pytest.mark.parametrize("lang", SUPPORTED_LANGS)
def test_describe_table_full_and_compact(lang: str):
    loc = load_locale(lang, config_dir=Path("config"))
    datasets = _make_dummy_datasets()

    df_full = build_describe_table(datasets, loc=loc, include_count=True)
    df_pdf = build_describe_table(datasets, loc=loc, include_count=False)

    assert len(df_full) == 5
    assert loc.t("cols.count") in df_full.columns
    assert loc.t("cols.valid_pct") in df_full.columns
    assert loc.t("cols.count") not in df_pdf.columns

    # Orden estadístico monótono: Min <= P25 <= Mediana <= P75 <= P90 <= P99 <= Max
    for _, row in df_full.iterrows():
        assert row[loc.t("cols.min")] <= row["P25"] <= row[loc.t("cols.median")]
        assert row[loc.t("cols.median")] <= row["P75"] <= row["P90"] <= row["P99"] <= row[loc.t("cols.max")]


def test_variable_describe_table_custom_columns():
    loc = load_locale("es", config_dir=Path("config"))
    datasets = _make_dummy_datasets()

    df_wave = build_variable_describe_table(
        datasets["wave"].df,
        [("hs", "Altura significante $H_s$ (m)"), ("tp", "Periodo pico $T_p$ (s)")],
        loc=loc,
    )
    assert len(df_wave) == 2
    assert df_wave.index.name == loc.t("cols.parameter")


@pytest.mark.parametrize("lang", SUPPORTED_LANGS)
def test_monthly_stats_and_workability_tables(lang: str):
    loc = load_locale(lang, config_dir=Path("config"))
    datasets = _make_dummy_datasets()

    monthly = build_monthly_stats_table(datasets["wave"].df, "hs", loc=loc)
    assert len(monthly) == 12
    assert list(monthly.index) == loc.months_full
    assert (monthly["P90"] <= monthly[loc.t("cols.max")]).all()

    thresholds = [0.5, 1.0, 1.5, 2.0, 2.5]
    work = build_workability_table(
        datasets["wave"].df,
        val_col="hs",
        thresholds=thresholds,
        var_symbol="Hs",
        unit="m",
        loc=loc,
    )
    assert len(work) == len(thresholds)
    assert list(work.columns) == loc.months_abbr + [loc.t("cols.year")]
    # Porcentaje bajo umbral debe crecer (o mantenerse) al aumentar el umbral
    year_col = loc.t("cols.year")
    assert work[year_col].is_monotonic_increasing
    assert (work.values >= 0.0).all() and (work.values <= 100.0).all()


@pytest.mark.parametrize("lang", SUPPORTED_LANGS)
def test_sources_and_readme_tables(lang: str):
    loc = load_locale(lang, config_dir=Path("config"))
    datasets = _make_dummy_datasets()

    sources = build_sources_table(datasets, loc=loc, include_node_coords=True)
    assert len(sources) == 4
    assert loc.t("cols.doi") in sources.columns
    assert loc.t("cols.distance_km") in sources.columns
    assert "10.48670/moi-00022" in sources[loc.t("cols.doi")].values

    readme = build_readme_table(
        site_name="Puerto Progreso",
        target_lat=21.29,
        target_lon=-89.66,
        start_date="1995-01-01",
        end_date="2024-12-31",
        loc=loc,
        issue_date="2026-12-16",
    )
    joined = "\n".join(readme.iloc[:, 0].astype(str).tolist())
    assert "Puerto Progreso" in joined
    assert "10.48670/moi-00185" in joined
