"""Ensamblado de plantilla LaTeX con Jinja2 y compilación opcional a PDF."""

import json
import logging
import os
from pathlib import Path
import shutil
import subprocess

from jinja2 import Environment, FileSystemLoader
import pandas as pd

from climareport.analysis.directional import SECTOR_FULL_NAMES, SECTORS_16
from climareport.downloader import slugify_site
from climareport.exporter import generate_report_id, get_engine_version
from climareport.i18n import Locale, load_locale
from climareport.registry_db import upsert_report_record
from climareport.reporting.latex_tables import (
    dataframe_to_heatmap_tex,
    dataframe_to_simple_tex,
    escape_latex,
)

logger = logging.getLogger(__name__)

_COMPASS_ES = [
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSO", "SO", "OSO", "O", "ONO", "NO", "NNO",
]
_COMPASS_EN = [
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
]
_MONTHS_ES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]
_SECTOR_INDEX_HEADER = {"es": "Sector (°)", "en": "Sector (°)", "fr": "Secteur (°)"}
_RP_INDEX_HEADER = {"es": "PR (años)", "en": "RP (years)", "fr": "PR (ans)"}
_REPORT_PREFIX = {"es": "informe", "en": "report", "fr": "rapport"}


def _create_latex_jinja_env(templates_dir: Path, loc: Locale) -> Environment:
    """Configura Jinja2 con delimitadores LaTeX y filtros de traducción."""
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

    es_full_names = [s[2] for s in SECTORS_16]
    target_full_names = SECTOR_FULL_NAMES.get(loc.code, SECTOR_FULL_NAMES["en"])

    def tr_sector(name: str) -> str:
        s = str(name).strip()
        s_low = s.lower()
        if s_low in es_full_names:
            return target_full_names[es_full_names.index(s_low)]
        if s in _COMPASS_ES:
            return loc.compass_16[_COMPASS_ES.index(s)]
        if s in _COMPASS_EN:
            return loc.compass_16[_COMPASS_EN.index(s)]
        return s

    def tr_month(name: str) -> str:
        key = str(name).strip().lower()
        if key in _MONTHS_ES:
            return loc.months_full[_MONTHS_ES.index(key)]
        return str(name)

    env.filters["tex"] = escape_latex
    env.filters["fmt"] = lambda val, dec=2: f"{float(val):.{int(dec)}f}"
    env.filters["tr_sector"] = tr_sector
    env.filters["tr_dist"] = lambda name: loc.dist_name(str(name))
    env.filters["tr_month"] = tr_month
    return env


def _build_extraction_nodes_table(summary: dict, out_path: Path, loc: Locale) -> Path:
    """Genera la tabla LaTeX con la ubicación del punto de análisis climático."""
    meta = summary["metadata"]
    loc_col = loc.t("cols.location")
    lat_col = loc.t("cols.latitude")
    lon_col = loc.t("cols.longitude")

    rows = [
        {
            loc_col: meta["site_name"],
            lat_col: round(meta["target_lat"], 2),
            lon_col: round(meta["target_lon"], 2),
        }
    ]
    df_point = pd.DataFrame(rows).set_index(loc_col)
    return dataframe_to_simple_tex(
        df_point,
        out_path=out_path,
        caption=loc.t("tables.point_caption"),
        label="tab:nodos_extraccion",
        index_header=loc_col,
    )


def _find_csv(csv_dir: Path, candidates: tuple[str, ...]) -> Path | None:
    """Busca el primer CSV existente entre nombres nuevos y heredados."""
    for name in candidates:
        p = csv_dir / f"{name}.csv"
        if p.exists():
            return p
    return None


def _generate_all_latex_tables(
    summary: dict,
    site_out_dir: Path,
    tex_tables_dir: Path,
    loc: Locale,
) -> dict[str, str]:
    """Convierte las tablas CSV del sitio y los metadatos del punto a archivos .tex."""
    csv_dir = site_out_dir / "tables"
    tex_tables_dir.mkdir(parents=True, exist_ok=True)

    _build_extraction_nodes_table(summary, tex_tables_dir / "nodos_extraccion.tex", loc=loc)

    sector_hdr = _SECTOR_INDEX_HEADER.get(loc.code, "Sector (°)")
    heatmap_specs = [
        (
            "viento_direccional",
            ("dir_wind", "viento_direccional"),
            loc.t("tables.wind_dir_caption"),
            "tab:viento_dir",
            sector_hdr,
        ),
        (
            "oleaje_direccional",
            ("dir_wave", "oleaje_direccional"),
            loc.t("tables.wave_dir_caption"),
            "tab:oleaje_dir",
            sector_hdr,
        ),
        (
            "corriente_direccional",
            ("dir_current", "corriente_direccional"),
            loc.t("tables.current_dir_caption"),
            "tab:corriente_dir",
            sector_hdr,
        ),
        (
            "oleaje_hs_tp",
            ("hs_tp", "oleaje_hs_tp"),
            loc.t("tables.hs_tp_caption"),
            "tab:oleaje_hs_tp",
            loc.t("tables.hs_tp_index_header"),
        ),
    ]

    generated: dict[str, str] = {"nodos_extraccion": "tables/nodos_extraccion.tex"}
    for tex_key, csv_candidates, caption, label, idx_header in heatmap_specs:
        csv_path = _find_csv(csv_dir, csv_candidates)
        if csv_path is not None:
            df = pd.read_csv(csv_path, index_col=0)
            tex_path = tex_tables_dir / f"{tex_key}.tex"
            dataframe_to_heatmap_tex(df, tex_path, caption=caption, label=label, index_header=idx_header)
            generated[tex_key] = f"tables/{tex_key}.tex"

    pr_csv = _find_csv(csv_dir, ("return_periods", "periodos_retorno"))
    if pr_csv is not None:
        df_pr = pd.read_csv(pr_csv, index_col=0)
        tex_path = tex_tables_dir / "periodos_retorno.tex"
        dataframe_to_simple_tex(
            df_pr,
            tex_path,
            caption=loc.t("tables.return_periods_caption"),
            label="tab:periodos_retorno",
            index_header=_RP_INDEX_HEADER.get(loc.code, "RP (years)"),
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
    lang: str | None = None,
    config_dir: str | Path = "config",
) -> tuple[Path, Path | None]:
    """Construye el informe .tex localizado a partir de summary.json y compila a PDF."""
    summary_path = Path(summary_path)
    site_out_dir = summary_path.parent
    report_dir = site_out_dir / "report"
    report_dir.mkdir(parents=True, exist_ok=True)

    with summary_path.open("r", encoding="utf-8") as f:
        summary = json.load(f)

    lang_code = (lang or summary.get("metadata", {}).get("language", "es")).strip().lower()
    loc = load_locale(lang_code, config_dir=config_dir)

    # Normaliza barras invertidas de Windows a '/' para \includegraphics en LaTeX
    figures = {
        k: v.replace("\\", "/") for k, v in summary["artifacts"]["figures"].items()
    }
    tables = _generate_all_latex_tables(summary, site_out_dir, report_dir / "tables", loc=loc)

    env = _create_latex_jinja_env(Path(templates_dir), loc=loc)
    template = env.get_template(template_name)
    logo_file = Path(templates_dir) / "assets" / "climareport_logo.png"
    logo_path = (
        os.path.relpath(logo_file.resolve(), report_dir.resolve()).replace("\\", "/")
        if logo_file.exists()
        else None
    )

    meta = summary.get("metadata", {})
    report_id = meta.get("report_id") or generate_report_id(
        site_name=meta.get("site_name", "site"),
        target_lat=float(meta.get("target_lat", 0.0)),
        target_lon=float(meta.get("target_lon", 0.0)),
        start_date=str(meta.get("requested_start", "")),
        end_date=str(meta.get("requested_end", "")),
        lang=loc.code,
    )
    engine_version = meta.get("engine_version") or get_engine_version()

    rendered = template.render(
        loc=loc,
        t=loc.data,
        body_template=f"locales/body_{loc.code}.tex.j2",
        summary=summary,
        figures=figures,
        tables=tables,
        logo_path=logo_path,
        report_id=report_id,
        engine_version=engine_version,
    )

    site_slug = slugify_site(summary["metadata"]["site_name"])
    prefix = _REPORT_PREFIX.get(loc.code, "report")
    tex_path = report_dir / f"{prefix}_{site_slug}_{loc.code}.tex"
    tex_path.write_text(rendered, encoding="utf-8")
    logger.info("Archivo LaTeX (%s) generado: %s", loc.code, tex_path.resolve())

    pdf_path = compile_latex_pdf(tex_path) if compile_pdf else None

    upsert_report_record(
        report_id=report_id,
        site_name=meta.get("site_name", site_out_dir.parent.name),
        site_slug=site_out_dir.parent.name,
        lang=loc.code,
        target_lat=float(meta.get("target_lat", 0.0)),
        target_lon=float(meta.get("target_lon", 0.0)),
        start_date=str(meta.get("requested_start", "")),
        end_date=str(meta.get("requested_end", "")),
        engine_version=engine_version,
        summary_path=summary_path,
        tex_path=tex_path,
        pdf_path=pdf_path,
    )

    return tex_path, pdf_path
