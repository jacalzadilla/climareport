"""Conversión de DataFrames a tablas LaTeX (booktabs) con mapa de calor."""

from pathlib import Path
import numpy as np
import pandas as pd
import re

_LATEX_SPECIALS = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    ("#"): r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "[": "{[}",
    "]": "{]}",
}
_LATEX_RE = re.compile("|".join(re.escape(k) for k in _LATEX_SPECIALS))


def escape_latex(text: object) -> str:
    """Escapa caracteres reservados de LaTeX y protege corchetes tras saltos de fila."""
    return _LATEX_RE.sub(lambda m: _LATEX_SPECIALS[m.group(0)], str(text))

def _heatmap_rgb(norm: float) -> tuple[int, int, int]:
    """Interpola un color RGB limpio: blanco (0) -> celeste (0.5) -> azul (1)."""
    t = float(np.clip(norm, 0.0, 1.0))
    if t <= 0.5:
        u = t / 0.5
        c0, c1 = (255, 255, 255), (158, 202, 225)
    else:
        u = (t - 0.5) / 0.5
        c0, c1 = (158, 202, 225), (33, 113, 181)
    return tuple(int(round(a + (b - a) * u)) for a, b in zip(c0, c1))


def dataframe_to_heatmap_tex(
    df: pd.DataFrame,
    out_path: str | Path,
    caption: str,
    label: str,
    index_header: str,
    total_rows: tuple[str, ...] = ("0,360", "TOTAL"),
    total_cols: tuple[str, ...] = ("TOTAL",),
    decimals: int = 2,
) -> Path:
    """Exporta una tabla de frecuencias (%) a LaTeX con sombreado de mapa de calor."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # Calcula el máximo solo en celdas interiores (sin filas/columnas de totales)
    data_rows = [idx for idx in df.index if str(idx) not in total_rows]
    data_cols = [col for col in df.columns if str(col) not in total_cols]
    interior = df.loc[data_rows, data_cols].to_numpy(dtype=float)
    vmax = float(np.nanmax(interior)) if interior.size and np.nanmax(interior) > 0 else 1.0

    col_spec = "l" + "r" * len(df.columns)
    headers = [f"\\textbf{{{escape_latex(index_header)}}}"] + [
        f"\\textbf{{{escape_latex(c)}}}" for c in df.columns
    ]

    lines = [
        r"\begin{table}[H]",
        r"\centering",
        f"\\caption{{{caption}}}",
        f"\\label{{{label}}}",
        r"\resizebox{\textwidth}{!}{%",
        f"\\begin{{tabular}}{{{col_spec}}}",
        r"\toprule",
        " & ".join(headers) + r" \\",
        r"\midrule",
    ]

    for idx, row in df.iterrows():
        is_total_row = str(idx) in total_rows
        if is_total_row:
            lines.append(r"\midrule")

        cells = [
            f"\\textbf{{{escape_latex(idx)}}}" if is_total_row else escape_latex(idx)
        ]
        for col in df.columns:
            val = float(row[col])
            is_total_col = str(col) in total_cols
            formatted = f"{val:.{decimals}f}"

            if is_total_row or is_total_col:
                cells.append(f"\\textbf{{{formatted}}}")
            elif val <= 0.0:
                cells.append("--")
            else:
                norm = val / vmax
                r, g, b = _heatmap_rgb(norm)
                txt = f"\\textcolor{{white}}{{{formatted}}}" if norm > 0.65 else formatted
                cells.append(f"\\cellcolor[RGB]{{{r},{g},{b}}}{txt}")

        lines.append(" & ".join(cells) + r" \\")

    lines.extend(
        [
            r"\bottomrule",
            r"\end{tabular}%",
            r"}",
            r"\end{table}",
        ]
    )

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


def dataframe_to_simple_tex(
    df: pd.DataFrame,
    out_path: str | Path,
    caption: str,
    label: str,
    index_header: str | None = None,
) -> Path:
    """Exporta un DataFrame limpio (sin mapa de calor) con formato booktabs."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    include_idx = index_header is not None
    col_spec = ("l" if include_idx else "") + "r" * len(df.columns)
    headers = ([f"\\textbf{{{escape_latex(index_header)}}}"] if include_idx else []) + [
        f"\\textbf{{{escape_latex(c)}}}" for c in df.columns
    ]

    lines = [
        r"\begin{table}[H]",
        r"\centering",
        f"\\caption{{{caption}}}",
        f"\\label{{{label}}}",
        f"\\begin{{tabular}}{{{col_spec}}}",
        r"\toprule",
        " & ".join(headers) + r" \\",
        r"\midrule",
    ]

    for idx, row in df.iterrows():
        cells = [escape_latex(idx)] if include_idx else []
        for val in row:
            if isinstance(val, (float, np.floating)):
                cells.append(f"{val:.2f}")
            else:
                cells.append(escape_latex(val))
        lines.append(" & ".join(cells) + r" \\")

    lines.extend(
        [
            r"\bottomrule",
            r"\end{tabular}",
            r"\end{table}",
        ]
    )

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path