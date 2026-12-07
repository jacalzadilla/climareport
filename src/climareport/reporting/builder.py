"""Ensamblado de plantilla LaTeX con Jinja2 y compilación opcional a PDF."""

import json
import logging
from pathlib import Path
import shutil
import subprocess

from jinja2 import Environment, FileSystemLoader
import pandas as pd

from climareport.reporting.latex_tables import (
    dataframe_to_heatmap_tex,
    dataframe_to_simple_tex,
    escape_latex,
)

logger = logging.getLogger(__name__)


def _create_latex_jinja_env(templates_dir: Path) -> Environment:
    """Configura Jinja2 con delimitadores que no colisionan con la sintaxis de LaTeX."""
    env = Environment(
        loader=FileSystemLoader(str(templates_dir)),
        block_start_string=r"\BLOCK{",
        block_end_string="}",
        variable_start_string=r"\VAR{",
        variable_end_string="}",
        comment_start_string=r"\#{",
        comment_end_string="}",
        line_statement_prefix="%%",
        line_comment_prefix="%#",
        trim_blocks=True,
        lstrip_blocks=True,
        autoescape=False,
    )
    env.filters["tex"] = escape_latex
    env.filters["fmt"] = lambda val, dec=2: f"{float(val):.{dec}f}"
    return env


def _build_extraction_nodes_table(summary: dict, out_path: Path) -> Path:
    """Genera la tabla LaTeX con los nodos oceánicos reales extraídos por CMEMS."""
    labels = {
        "wind": "Viento (CMEMS L4)",
        "wave": "Oleaje (WAVERYS)",
        "current": "Corrientes (GLORYS12V1)",
        "sea_level": "Nivel del mar (DUACS)",
    }
    rows = []
    for cat, info in summary["extraction_nodes"].items():
        rows.append(
            {
                "Variable": labels.get(cat, cat),
                "Latitud (°)": round(info["extracted_lat"], 4),
                "Longitud (°)": round(info["extracted_lon"], 4),
                "Distancia (km)": round(info["distance_km"], 2),
                "Registros": info["n_records"],
            }
        )
    df_nodes = pd.DataFrame(rows).set_index("Variable")
    return dataframe_to_simple_tex(
        df_nodes,
        out_path=out_path,
        caption="Nodos oceánicos válidos extraídos de CMEMS respecto al punto de referencia.",
        label="tab:nodos_extraccion",
        index_header="Base de datos",
    )


def _generate_all_latex_tables(summary: dict, site_out_dir: Path, tex_tables_dir: Path) -> dict[str, str]:
    """Convierte las tablas CSV del sitio y los metadatos de nodos a archivos .tex."""
    csv_dir = site_out_dir / "tables"
    tex_tables_dir.mkdir(parents=True, exist_ok=True)

    _build_extraction_nodes_table(summary, tex_tables_dir / "nodos_extraccion.tex")

    heatmap_specs = [
        (
            "viento_direccional",
            "Distribución direccional de la velocidad del viento (\\%).",
            "tab:viento_dir",
            "Sector (°)",
        ),
        (
            "oleaje_direccional",
            "Distribución direccional de la altura de ola significante $H_s$ (\\%).",
            "tab:oleaje_dir",
            "Sector (°)",
        ),
        (
            "corriente_direccional",
            "Distribución direccional de la velocidad de la corriente superficial (\\%).",
            "tab:corriente_dir",
            "Sector (°)",
        ),
        (
            "oleaje_hs_tp",
            "Distribución conjunta de frecuencia (\\%) del periodo pico $T_p$ frente a $H_s$.",
            "tab:oleaje_hs_tp",
            "$T_p$ (s) / $H_s$ (m)",
        ),
    ]

    generated: dict[str, str] = {"nodos_extraccion": "tables/nodos_extraccion.tex"}
    for name, caption, label, idx_header in heatmap_specs:
        csv_path = csv_dir / f"{name}.csv"
        if csv_path.exists():
            df = pd.read_csv(csv_path, index_col=0)
            tex_path = tex_tables_dir / f"{name}.tex"
            dataframe_to_heatmap_tex(df, tex_path, caption=caption, label=label, index_header=idx_header)
            generated[name] = f"tables/{name}.tex"

    pr_csv = csv_dir / "periodos_retorno.csv"
    if pr_csv.exists():
        df_pr = pd.read_csv(pr_csv, index_col=0)
        tex_path = tex_tables_dir / "periodos_retorno.tex"
        dataframe_to_simple_tex(
            df_pr,
            tex_path,
            caption="Valores extremos estimados mediante POT-GPD para distintos periodos de retorno.",
            label="tab:periodos_retorno",
            index_header="PR (años)",
        )
        generated["periodos_retorno"] = "tables/periodos_retorno.tex"

    return generated


def compile_latex_pdf(tex_path: Path) -> Path | None:
    """Compila el archivo .tex a PDF ejecutando pdflatex dos veces (índice y referencias)."""
    if shutil.which("pdflatex") is None:
        logger.warning(
            "No se encontró 'pdflatex' en el PATH. Se generó el código fuente .tex en %s; "
            "instala MiKTeX/TeX Live o compílalo en Overleaf.",
            tex_path.resolve(),
        )
        return None

    cmd = ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", tex_path.name]
    for run in (1, 2):
        logger.info("Compilando PDF con pdflatex (pasada %d/2)...", run)
        proc = subprocess.run(cmd, cwd=tex_path.parent, capture_output=True, text=True)
        if proc.returncode != 0:
            logger.error("Error de compilación en pdflatex:\n%s", proc.stdout[-1500:])
            raise RuntimeError(f"pdflatex falló al compilar {tex_path.name}")

    pdf_path = tex_path.with_suffix(".pdf")
    logger.info("PDF generado correctamente: %s", pdf_path.resolve())
    return pdf_path


def build_latex_report(
    summary_path: str | Path,
    templates_dir: str | Path = "templates",
    template_name: str = "report_template.tex.j2",
    compile_pdf: bool = True,
) -> tuple[Path, Path | None]:
    """Construye el informe .tex a partir de summary.json y opcionalmente compila a PDF."""
    summary_path = Path(summary_path)
    site_out_dir = summary_path.parent
    report_dir = site_out_dir / "report"
    report_dir.mkdir(parents=True, exist_ok=True)

    with summary_path.open("r", encoding="utf-8") as f:
        summary = json.load(f)

    # Normaliza barras invertidas de Windows a '/' para \includegraphics en LaTeX
    figures = {
        k: v.replace("\\", "/") for k, v in summary["artifacts"]["figures"].items()
    }
    tables = _generate_all_latex_tables(summary, site_out_dir, report_dir / "tables")

    env = _create_latex_jinja_env(Path(templates_dir))
    template = env.get_template(template_name)

    rendered = template.render(
        summary=summary,
        figures=figures,
        tables=tables,
    )

    tex_path = report_dir / f"informe_{site_out_dir.name}.tex"
    tex_path.write_text(rendered, encoding="utf-8")
    logger.info("Archivo LaTeX generado: %s", tex_path.resolve())

    pdf_path = compile_latex_pdf(tex_path) if compile_pdf else None
    return tex_path, pdf_path