"""Cálculo de 16 sectores direccionales, tablas pivote y frecuencia conjunta Hs-Tp."""
"""Cálculo de 16 sectores direccionales, tablas pivote y frecuencia conjunta Hs-Tp."""

from dataclasses import dataclass
import numpy as np
import pandas as pd

SECTORS_16 = [
    ("[348.75, 11.25)", 0.0, "norte"),
    ("[11.25, 33.75)", 22.5, "nornoreste"),
    ("[33.75, 56.25)", 45.0, "noreste"),
    ("[56.25, 78.75)", 67.5, "estenoreste"),
    ("[78.75, 101.25)", 90.0, "este"),
    ("[101.25, 123.75)", 112.5, "estesureste"),
    ("[123.75, 146.25)", 135.0, "sureste"),
    ("[146.25, 168.75)", 157.5, "sursureste"),
    ("[168.75, 191.25)", 180.0, "sur"),
    ("[191.25, 213.75)", 202.5, "sursuroeste"),
    ("[213.75, 236.25)", 225.0, "suroeste"),
    ("[236.25, 258.75)", 247.5, "oestesuroeste"),
    ("[258.75, 281.25)", 270.0, "oeste"),
    ("[281.25, 303.75)", 292.5, "oestenoroeste"),
    ("[303.75, 326.25)", 315.0, "noroeste"),
    ("[326.25, 348.75)", 337.5, "nornoroeste"),
]


@dataclass
class DirectionalResult:
    table: pd.DataFrame
    dir_means: list[float | str]
    dominant_sector_name: str
    dominant_sector_deg: float
    dominant_sector_pct: float


@dataclass
class JointHsTpResult:
    table: pd.DataFrame
    mode_hs: float
    mode_tp: float
    mode_pct: float


def compute_bin_edges(values: np.ndarray, step: float, min_bins: int = 5) -> np.ndarray:
    """Genera bordes [0, step, ..., top] garantizando que max(values) < top."""
    vmax = float(np.nanmax(values))
    top = max((np.floor(vmax / step) + 1.0) * step, step * min_bins)
    n_edges = int(round(top / step)) + 1
    return np.round(np.linspace(0.0, top, n_edges), 4)


def build_directional_table(
    values: np.ndarray,
    directions: np.ndarray,
    step: float,
) -> DirectionalResult:
    """Construye tabla pivote de frecuencias (%) para 16 sectores direccionales."""
    vals = np.asarray(values, dtype=float)
    dirs = np.asarray(directions, dtype=float)

    # Desplaza 11.25° para que [348.75, 11.25) caiga completo en el sector 0 (Norte)
    shifted = (dirs + 11.25) % 360.0
    sector_idx = (np.floor(shifted / 22.5).astype(int)) % 16

    edges = compute_bin_edges(vals, step)
    val_cat = pd.cut(vals, bins=edges, right=False, include_lowest=True)

    df_tmp = pd.DataFrame({"sector_idx": sector_idx, "val_cat": val_cat})
    counts = (
        df_tmp.groupby(["sector_idx", "val_cat"], observed=False)
        .size()
        .unstack(fill_value=0)
        .reindex(range(16), fill_value=0)
    )
    pct = (counts / len(vals)) * 100.0

    # Identifica el sector dominante antes de añadir totales
    sector_totals = pct.sum(axis=1)
    dom_idx = int(sector_totals.idxmax())
    dom_deg = SECTORS_16[dom_idx][1]
    dom_name = SECTORS_16[dom_idx][2]
    dom_pct = float(sector_totals.iloc[dom_idx])

    pct.index = [s[0] for s in SECTORS_16]
    pct.columns = [f"[{iv.left:g}, {iv.right:g})" for iv in pct.columns]
    pct["TOTAL"] = pct.sum(axis=1)
    pct.loc["0,360"] = pct.sum(axis=0)

    dir_means: list[float | str] = [s[1] for s in SECTORS_16] + ["TOTAL"]

    return DirectionalResult(
        table=pct,
        dir_means=dir_means,
        dominant_sector_name=dom_name,
        dominant_sector_deg=dom_deg,
        dominant_sector_pct=dom_pct,
    )


def build_hs_tp_table(
    hs: np.ndarray,
    tp: np.ndarray,
    hs_step: float = 0.5,
    tp_step: float = 1.0,
) -> JointHsTpResult:
    """Construye la tabla conjunta de frecuencias (%) de Tp vs Hs y detecta la moda."""
    hs_arr = np.asarray(hs, dtype=float)
    tp_arr = np.asarray(tp, dtype=float)

    hs_edges = compute_bin_edges(hs_arr, hs_step)
    tp_edges = compute_bin_edges(tp_arr, tp_step)

    df_tmp = pd.DataFrame(
        {
            "tp_cat": pd.cut(tp_arr, bins=tp_edges, right=False, include_lowest=True),
            "hs_cat": pd.cut(hs_arr, bins=hs_edges, right=False, include_lowest=True),
        }
    )
    counts = (
        df_tmp.groupby(["tp_cat", "hs_cat"], observed=False)
        .size()
        .unstack(fill_value=0)
    )
    pct = (counts / len(hs_arr)) * 100.0

    # Celda modal (par Hs-Tp más frecuente)
    flat_idx = int(np.argmax(pct.values))
    r_idx, c_idx = np.unravel_index(flat_idx, pct.shape)
    mode_tp = float(pct.index[r_idx].mid)
    mode_hs = float(pct.columns[c_idx].mid)
    mode_pct = float(pct.values[r_idx, c_idx])

    pct.index = [f"[{iv.left:g}, {iv.right:g})" for iv in pct.index]
    pct.columns = [f"[{iv.left:g}, {iv.right:g})" for iv in pct.columns]
    pct["TOTAL"] = pct.sum(axis=1)
    pct.loc["TOTAL"] = pct.sum(axis=0)

    return JointHsTpResult(
        table=pct,
        mode_hs=mode_hs,
        mode_tp=mode_tp,
        mode_pct=mode_pct,
    )