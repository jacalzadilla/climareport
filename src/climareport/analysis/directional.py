"""Cálculo de 16 sectores direccionales, tablas pivote y frecuencia conjunta Hs-Tp."""

from dataclasses import dataclass
import numpy as np
import pandas as pd

from climareport.i18n import Locale


# (intervalo_angular, centro_grados, nombre_es_por_defecto, nombre_abreviado)
SECTORS_16: list[tuple[str, float, str, str]] = [
    ("[348.75, 11.25)", 0.0, "norte", "N"),
    ("[11.25, 33.75)", 22.5, "nornoreste", "NNE"),
    ("[33.75, 56.25)", 45.0, "noreste", "NE"),
    ("[56.25, 78.75)", 67.5, "estenoreste", "ENE"),
    ("[78.75, 101.25)", 90.0, "este", "E"),
    ("[101.25, 123.75)", 112.5, "estesureste", "ESE"),
    ("[123.75, 146.25)", 135.0, "sureste", "SE"),
    ("[146.25, 168.75)", 157.5, "sursureste", "SSE"),
    ("[168.75, 191.25)", 180.0, "sur", "S"),
    ("[191.25, 213.75)", 202.5, "sursuroeste", "SSO"),
    ("[213.75, 236.25)", 225.0, "suroeste", "SO"),
    ("[236.25, 258.75)", 247.5, "oestesuroeste", "OSO"),
    ("[258.75, 281.25)", 270.0, "oeste", "O"),
    ("[281.25, 303.75)", 292.5, "oestenoroeste", "ONO"),
    ("[303.75, 326.25)", 315.0, "noroeste", "NO"),
    ("[326.25, 348.75)", 337.5, "nornoroeste", "NNO"),
]

SECTOR_FULL_NAMES: dict[str, list[str]] = {
    "es": [s[2] for s in SECTORS_16],
    "en": [
        "north", "north-northeast", "northeast", "east-northeast",
        "east", "east-southeast", "southeast", "south-southeast",
        "south", "south-southwest", "southwest", "west-southwest",
        "west", "west-northwest", "northwest", "north-northwest",
    ],
    "fr": [
        "nord", "nord-nord-est", "nord-est", "est-nord-est",
        "est", "est-sud-est", "sud-est", "sud-sud-est",
        "sud", "sud-sud-ouest", "sud-ouest", "ouest-sud-ouest",
        "ouest", "ouest-nord-ouest", "nord-ouest", "nord-nord-ouest",
    ],
}


@dataclass
class DirectionalResult:
    table: pd.DataFrame
    dir_means: list[float | str]
    dominant_sector_name: str
    dominant_sector_deg: float
    dominant_sector_pct: float
    dominant_sector_code: str = ""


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


def compute_adaptive_bins(
    values: np.ndarray,
    step: float,
    max_bins: int = 10,
    min_col_pct: float = 0.05,
) -> tuple[np.ndarray, list[str]]:
    """Genera bordes y etiquetas evitando columnas vacías o casi vacías en la cola superior.

    - Si los intervalos cerrados hasta el máximo caben en ``max_bins`` y las clases
      superiores tienen al menos ``min_col_pct`` (%) de los datos, usa clases cerradas ``[a, b)``.
    - En caso contrario, consolida la cola extrema en una última clase abierta ``>= X``
      para que la tabla permanezca compacta y sume exactamente 100.00%.
    """
    clean = np.asarray(values, dtype=float)
    clean = clean[np.isfinite(clean)]
    if len(clean) == 0:
        raise ValueError("No hay valores finitos para calcular intervalos de clase.")

    vmax = float(np.max(clean))
    n_raw = max(1, int(np.floor(vmax / step)) + 1)
    raw_edges = np.round(np.arange(0, n_raw + 1, dtype=float) * step, 4)

    # Caso 1: cabe en max_bins y el último bin cerrado ya supera el umbral mínimo
    if n_raw <= max_bins:
        top_bin_pct = float(np.mean(clean >= raw_edges[-2]) * 100.0)
        prev_bin_pct = (
            float(np.mean((clean >= raw_edges[-3]) & (clean < raw_edges[-2])) * 100.0)
            if n_raw >= 2
            else top_bin_pct
        )
        if top_bin_pct >= min_col_pct and prev_bin_pct >= min_col_pct:
            labels = [
                f"[{raw_edges[i]:g}, {raw_edges[i + 1]:g})"
                for i in range(len(raw_edges) - 1)
            ]
            return raw_edges, labels

    # Caso 2: consolida la cola superior en la clase abierta ">= cut"
    # El corte máximo deja como mucho (max_bins - 1) clases cerradas + 1 clase abierta
    max_finite_bins = max(1, min(n_raw - 1, max_bins - 1))
    cut_idx = max_finite_bins

    while cut_idx > 1:
        cut_val = round(cut_idx * step, 4)
        prev_val = round((cut_idx - 1) * step, 4)
        tail_pct = float(np.mean(clean >= cut_val) * 100.0)
        prev_pct = float(np.mean((clean >= prev_val) & (clean < cut_val)) * 100.0)
        if tail_pct >= min_col_pct and prev_pct >= min_col_pct:
            break
        cut_idx -= 1

    finite_edges = np.round(np.arange(0, cut_idx + 1, dtype=float) * step, 4)
    edges = np.append(finite_edges, np.inf)
    labels = [
        f"[{finite_edges[i]:g}, {finite_edges[i + 1]:g})"
        for i in range(len(finite_edges) - 1)
    ]
    labels.append(f">= {finite_edges[-1]:g}")
    return edges, labels


def build_directional_table(
    values: np.ndarray | pd.Series,
    directions: np.ndarray | pd.Series,
    step: float,
    loc: Locale | None = None,
    max_bins: int = 10,
    min_col_pct: float = 0.05,
) -> DirectionalResult:
    """Construye tabla pivote de frecuencias (%) para 16 sectores direccionales."""
    vals = np.asarray(values, dtype=float)
    dirs = np.asarray(directions, dtype=float)

    # Descarta pares con NaN para mantener porcentajes consistentes
    valid = np.isfinite(vals) & np.isfinite(dirs)
    vals = vals[valid]
    dirs = dirs[valid]

    # Desplaza 11.25° para que [348.75, 11.25) caiga completo en el sector 0 (Norte)
    shifted = (dirs + 11.25) % 360.0
    sector_idx = (np.floor(shifted / 22.5).astype(int)) % 16

    edges, col_labels = compute_adaptive_bins(
        vals, step=step, max_bins=max_bins, min_col_pct=min_col_pct
    )
    val_cat = pd.cut(vals, bins=edges, labels=col_labels, right=False, include_lowest=True)

    df_tmp = pd.DataFrame({"sector_idx": sector_idx, "val_cat": val_cat})
    counts = (
        df_tmp.groupby(["sector_idx", "val_cat"], observed=False)
        .size()
        .unstack(fill_value=0)
        .reindex(index=range(16), columns=col_labels, fill_value=0)
    )
    pct = (counts / len(vals)) * 100.0

    # Identifica el sector dominante antes de añadir totales
    sector_totals = pct.sum(axis=1)
    dom_idx = int(sector_totals.idxmax())
    dom_deg = SECTORS_16[dom_idx][1]
    dom_pct = float(sector_totals.iloc[dom_idx])

    if loc is not None:
        full_names = SECTOR_FULL_NAMES.get(loc.code, SECTOR_FULL_NAMES["en"])
        compass_codes = list(loc.compass_16)
        dom_name = full_names[dom_idx]
        dom_code = compass_codes[dom_idx]
        total_label = loc.t("cols.total").upper()
    else:
        compass_codes = [s[3] for s in SECTORS_16]
        dom_name = SECTORS_16[dom_idx][2]
        dom_code = compass_codes[dom_idx]
        total_label = "TOTAL"

    # Usa abreviaciones cardinales localizadas (N, NNE, ..., O/W, etc.) en lugar del rango angular
    pct.index = compass_codes
    pct.columns = col_labels
    pct[total_label] = pct.sum(axis=1)
    pct.loc[total_label] = pct.sum(axis=0)

    dir_means: list[float | str] = [s[1] for s in SECTORS_16] + [total_label]

    return DirectionalResult(
        table=pct,
        dir_means=dir_means,
        dominant_sector_name=dom_name,
        dominant_sector_deg=dom_deg,
        dominant_sector_pct=dom_pct,
        dominant_sector_code=dom_code,
    )


def _bin_representative_value(edges: np.ndarray, idx: int, step: float) -> float:
    """Devuelve el punto medio de un intervalo cerrado o una referencia finita para la cola abierta."""
    left = float(edges[idx])
    right = float(edges[idx + 1])
    if np.isfinite(right):
        return 0.5 * (left + right)
    return left + 0.5 * step


def build_hs_tp_table(
    hs: np.ndarray | pd.Series,
    tp: np.ndarray | pd.Series,
    hs_step: float = 0.5,
    tp_step: float = 1.0,
    loc: Locale | None = None,
    max_bins: int = 10,
    min_col_pct: float = 0.05,
) -> JointHsTpResult:
    """Construye la tabla conjunta de frecuencias (%) de Tp vs Hs y detecta la moda."""
    hs_arr = np.asarray(hs, dtype=float)
    tp_arr = np.asarray(tp, dtype=float)

    valid = np.isfinite(hs_arr) & np.isfinite(tp_arr)
    hs_arr = hs_arr[valid]
    tp_arr = tp_arr[valid]

    hs_edges, hs_labels = compute_adaptive_bins(
        hs_arr, step=hs_step, max_bins=max_bins, min_col_pct=min_col_pct
    )
    tp_edges, tp_labels = compute_adaptive_bins(
        tp_arr, step=tp_step, max_bins=max_bins + 4, min_col_pct=min_col_pct
    )

    df_tmp = pd.DataFrame(
        {
            "tp_cat": pd.cut(tp_arr, bins=tp_edges, labels=tp_labels, right=False, include_lowest=True),
            "hs_cat": pd.cut(hs_arr, bins=hs_edges, labels=hs_labels, right=False, include_lowest=True),
        }
    )
    counts = (
        df_tmp.groupby(["tp_cat", "hs_cat"], observed=False)
        .size()
        .unstack(fill_value=0)
        .reindex(index=tp_labels, columns=hs_labels, fill_value=0)
    )
    pct = (counts / len(hs_arr)) * 100.0

    # Celda modal (par Hs-Tp más frecuente)
    flat_idx = int(np.argmax(pct.values))
    r_idx, c_idx = np.unravel_index(flat_idx, pct.shape)
    mode_tp = _bin_representative_value(tp_edges, r_idx, tp_step)
    mode_hs = _bin_representative_value(hs_edges, c_idx, hs_step)
    mode_pct = float(pct.values[r_idx, c_idx])

    total_label = loc.t("cols.total").upper() if loc is not None else "TOTAL"

    pct.index = tp_labels
    pct.columns = hs_labels
    pct[total_label] = pct.sum(axis=1)
    pct.loc[total_label] = pct.sum(axis=0)

    return JointHsTpResult(
        table=pct,
        mode_hs=mode_hs,
        mode_tp=mode_tp,
        mode_pct=mode_pct,
    )