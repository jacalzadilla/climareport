"""Generación de informes editables en Microsoft Word (.docx) a partir de summary.json."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor
import numpy as np
import pandas as pd

from climareport.analysis.directional import SECTOR_FULL_NAMES, SECTORS_16
from climareport.downloader import slugify_site
from climareport.exporter import generate_report_id, get_engine_version
from climareport.i18n import Locale, load_locale
from climareport.registry_db import upsert_report_record

logger = logging.getLogger(__name__)

# Paleta institucional (coincide con templates/report_template.tex.j2)
NAVY_HEX = "143D59"
NAVY_RGB = RGBColor(20, 61, 89)
GRAY_HEX = "5A626A"
GRAY_RGB = RGBColor(90, 98, 106)
CALLOUT_BG_HEX = "F5F8FB"
TOTAL_BG_HEX = "EEF3F7"
BORDER_HEX = "C8D2DC"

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
_FIG_WORD = {"es": "Figura", "en": "Figure", "fr": "Figure"}
_TAB_WORD = {"es": "Tabla", "en": "Table", "fr": "Tableau"}
_TOTAL_LABELS = {"TOTAL", "0,360", "0-360"}


def _tr_sector(name: str, loc: Locale) -> str:
    es_full = [s[2] for s in SECTORS_16]
    target_full = SECTOR_FULL_NAMES.get(loc.code, SECTOR_FULL_NAMES["en"])
    s = str(name).strip()
    s_low = s.lower()
    if s_low in es_full:
        return target_full[es_full.index(s_low)]
    if s in _COMPASS_ES:
        return loc.compass_16[_COMPASS_ES.index(s)]
    if s in _COMPASS_EN:
        return loc.compass_16[_COMPASS_EN.index(s)]
    return s


def _tr_month(name: str, loc: Locale) -> str:
    key = str(name).strip().lower()
    if key in _MONTHS_ES:
        return loc.months_full[_MONTHS_ES.index(key)]
    return str(name)


def _fmt(val: Any, dec: int = 2) -> str:
    return f"{float(val):.{int(dec)}f}"


def _clean_latex_text(text: str) -> str:
    """Limpia marcas LaTeX simples presentes en las claves YAML para texto plano de Word."""
    out = str(text)
    replacements = [
        (r"	exttt{climareport}", "climareport"),
        (r"\%", "%"),
        (r"$H_s$", "Hs"),
        (r"$T_p$", "Tp"),
        (r"$D_p$", "Dp"),
        (r"$P_{25}$--$P_{75}$", "P25–P75"),
        (r"$P_5$--$P_{95}$", "P5–P95"),
        (r"$p < 0.05$", "p < 0.05"),
        ("--", "–"),
    ]
    for old, new in replacements:
        out = out.replace(old, new)
    return out


def _find_csv(csv_dir: Path, candidates: tuple[str, ...]) -> Path | None:
    for name in candidates:
        p = csv_dir / f"{name}.csv"
        if p.exists():
            return p
    return None


def _resolve_figure_for_docx(site_out_dir: Path, rel_path: str | None) -> Path | None:
    """Resuelve la ruta de figura compatible con Word (PNG/JPG; busca .png hermano si era .pdf)."""
    if not rel_path:
        return None
    p = site_out_dir / rel_path
    if p.exists() and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}:
        return p
    if p.suffix.lower() == ".pdf":
        alt_png = p.with_suffix(".png")
        if alt_png.exists():
            return alt_png
        logger.warning(
            "Word no soporta incrustar figuras PDF directamente (%s). "
            "Usa fig_format: 'png' en settings.yaml o genera copias PNG.",
            p.name,
        )
    return None


# ============================================================
# Utilidades XML para formato profesional en python-docx
# ============================================================

def _set_cell_shading(cell, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(old)
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    tc_pr.append(shd)


def _set_cell_margins(cell, top: int = 45, bottom: int = 45, left: int = 65, right: int = 65) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    tc_pr.append(tc_mar)


def _set_table_borders(table, border_hex: str = BORDER_HEX) -> None:
    tbl_pr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'  <w:top w:val="single" w:sz="8" w:space="0" w:color="{NAVY_HEX}"/>'
        f'  <w:bottom w:val="single" w:sz="8" w:space="0" w:color="{NAVY_HEX}"/>'
        f'  <w:insideH w:val="single" w:sz="4" w:space="0" w:color="{border_hex}"/>'
        f'  <w:left w:val="none"/>'
        f'  <w:right w:val="none"/>'
        f'  <w:insideV w:val="none"/>'
        f"</w:tblBorders>"
    )
    tbl_pr.append(borders)


def _set_repeat_header_row(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    tr_pr.append(OxmlElement("w:tblHeader"))


def _add_paragraph_bottom_border(paragraph, color_hex: str = NAVY_HEX, sz: str = "12") -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    p_bdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'  <w:bottom w:val="single" w:sz="{sz}" w:space="4" w:color="{color_hex}"/>'
        f"</w:pBdr>"
    )
    p_pr.append(p_bdr)


def _add_field(run, field_name: str) -> None:
    """Inserta un campo nativo de Word (p. ej., PAGE o NUMPAGES)."""
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {field_name} "
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_sep)
    run._r.append(fld_end)


def _heatmap_color(val: float, vmax: float) -> tuple[str, bool]:
    """Interpola escala oceanográfica (blanco -> celeste -> azul marino). Devuelve (hex, texto_blanco)."""
    if vmax <= 0 or not np.isfinite(val) or val <= 0:
        return "FFFFFF", False
    t = min(max(val / vmax, 0.0), 1.0)
    # 0.0 -> (255,255,255), 0.5 -> (155,206,235), 1.0 -> (20,61,89)
    if t <= 0.5:
        u = t / 0.5
        r = int(round(255 + u * (155 - 255)))
        g = int(round(255 + u * (206 - 255)))
        b = int(round(255 + u * (235 - 255)))
    else:
        u = (t - 0.5) / 0.5
        r = int(round(155 + u * (20 - 155)))
        g = int(round(206 + u * (61 - 206)))
        b = int(round(235 + u * (89 - 235)))
    return f"{r:02X}{g:02X}{b:02X}", (t > 0.65)


# ============================================================
# Constructores de bloques visuales del documento Word
# ============================================================

def _configure_document(doc: Document) -> None:
    section = doc.sections[0]
    section.page_width = Cm(21.0)   # A4
    section.page_height = Cm(29.7)
    section.left_margin = Cm(2.0)
    section.right_margin = Cm(2.0)
    section.top_margin = Cm(2.2)
    section.bottom_margin = Cm(2.5)
    section.different_first_page_header_footer = True

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor(30, 35, 40)
    normal.paragraph_format.line_spacing = 1.15
    normal.paragraph_format.space_after = Pt(6)


def _configure_headers_footers(
    doc: Document,
    site_name: str,
    report_title: str,
    cmems_credit: str,
    report_id: str,
    page_label: str,
) -> None:
    section = doc.sections[0]

    # Encabezado (páginas internas)
    hdr = section.header
    hp = hdr.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.LEFT
    h_tbl = hdr.add_table(rows=1, cols=2, width=Cm(17.0))
    h_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    hp._element.getparent().remove(hp._element)

    left_p = h_tbl.cell(0, 0).paragraphs[0]
    left_p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    r_l = left_p.add_run(site_name)
    r_l.font.name = "Calibri"
    r_l.font.size = Pt(8.5)
    r_l.font.color.rgb = GRAY_RGB

    right_p = h_tbl.cell(0, 1).paragraphs[0]
    right_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r_r = right_p.add_run(report_title)
    r_r.font.name = "Calibri"
    r_r.font.size = Pt(8.5)
    r_r.font.color.rgb = GRAY_RGB

    for c in h_tbl.rows[0].cells:
        tc_pr = c._tc.get_or_add_tcPr()
        tc_pr.append(
            parse_xml(
                f'<w:tcBorders {nsdecls("w")}>'
                f'  <w:bottom w:val="single" w:sz="4" w:space="0" w:color="{BORDER_HEX}"/>'
                f"</w:tcBorders>"
            )
        )

    # Pie de página (páginas internas)
    ftr = section.footer
    fp = ftr.paragraphs[0]
    f_tbl = ftr.add_table(rows=1, cols=3, width=Cm(17.0))
    f_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    fp._element.getparent().remove(fp._element)

    widths = [Cm(7.8), Cm(5.7), Cm(3.5)]
    for cell, w in zip(f_tbl.rows[0].cells, widths):
        cell.width = w
        tc_pr = cell._tc.get_or_add_tcPr()
        tc_pr.append(
            parse_xml(
                f'<w:tcBorders {nsdecls("w")}>'
                f'  <w:top w:val="single" w:sz="4" w:space="0" w:color="{BORDER_HEX}"/>'
                f"</w:tcBorders>"
            )
        )

    p0 = f_tbl.cell(0, 0).paragraphs[0]
    p0.alignment = WD_ALIGN_PARAGRAPH.LEFT
    r0 = p0.add_run(cmems_credit)
    r0.font.size = Pt(7.5)
    r0.font.color.rgb = GRAY_RGB

    p1 = f_tbl.cell(0, 1).paragraphs[0]
    p1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r1 = p1.add_run(report_id)
    r1.font.name = "Consolas"
    r1.font.size = Pt(7.5)
    r1.font.color.rgb = GRAY_RGB

    p2 = f_tbl.cell(0, 2).paragraphs[0]
    p2.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r2a = p2.add_run(f"{page_label} ")
    r2a.font.size = Pt(7.5)
    r2a.font.color.rgb = GRAY_RGB
    r_pg = p2.add_run()
    r_pg.font.size = Pt(7.5)
    r_pg.font.color.rgb = GRAY_RGB
    _add_field(r_pg, "PAGE")
    r2b = p2.add_run(" / ")
    r2b.font.size = Pt(7.5)
    r2b.font.color.rgb = GRAY_RGB
    r_num = p2.add_run()
    r_num.font.size = Pt(7.5)
    r_num.font.color.rgb = GRAY_RGB
    _add_field(r_num, "NUMPAGES")


def _add_title_page(
    doc: Document,
    summary: dict,
    loc: Locale,
    report_id: str,
    engine_version: str,
    logo_file: Path | None,
) -> None:
    meta = summary["metadata"]
    t_rep = loc.section("report")

    if logo_file is not None and logo_file.exists():
        p_logo = doc.add_paragraph()
        p_logo.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_logo.paragraph_format.space_before = Pt(24)
        p_logo.paragraph_format.space_after = Pt(24)
        p_logo.add_run().add_picture(str(logo_file), width=Cm(9.5))
    else:
        p_sp = doc.add_paragraph()
        p_sp.paragraph_format.space_before = Pt(60)

    p_rule1 = doc.add_paragraph()
    p_rule1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_paragraph_bottom_border(p_rule1, color_hex=NAVY_HEX, sz="12")

    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_title.paragraph_format.space_before = Pt(14)
    p_title.paragraph_format.space_after = Pt(14)
    rt = p_title.add_run(t_rep["title"])
    rt.font.size = Pt(23)
    rt.font.bold = True
    rt.font.color.rgb = NAVY_RGB

    p_rule2 = doc.add_paragraph()
    p_rule2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_rule2.paragraph_format.space_after = Pt(36)
    _add_paragraph_bottom_border(p_rule2, color_hex=NAVY_HEX, sz="12")

    p_lbl = doc.add_paragraph()
    p_lbl.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_lbl.paragraph_format.space_after = Pt(6)
    rl = p_lbl.add_run(t_rep["study_site_label"])
    rl.font.size = Pt(12.5)
    rl.font.color.rgb = GRAY_RGB

    p_site = doc.add_paragraph()
    p_site.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_site.paragraph_format.space_after = Pt(72)
    rs = p_site.add_run(meta["site_name"])
    rs.font.size = Pt(20)
    rs.font.bold = True
    rs.font.color.rgb = RGBColor(20, 25, 30)

    p_rule3 = doc.add_paragraph()
    p_rule3.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_rule3.paragraph_format.space_after = Pt(12)
    _add_paragraph_bottom_border(p_rule3, color_hex=GRAY_HEX, sz="6")

    # Metadatos al pie de portada
    p_eng = doc.add_paragraph()
    p_eng.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_eng.paragraph_format.space_after = Pt(4)
    p_eng.add_run(f"{_clean_latex_text(t_rep['subtitle_engine'])} (v{engine_version})").font.size = Pt(10.5)

    p_per = doc.add_paragraph()
    p_per.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_per.paragraph_format.space_after = Pt(4)
    rp1 = p_per.add_run(f"{t_rep['analyzed_period_label']} ")
    rp1.bold = True
    rp1.font.size = Pt(10.5)
    rp2 = p_per.add_run(f"{meta['requested_start']} {t_rep['to_word']} {meta['requested_end']}")
    rp2.font.size = Pt(10.5)

    p_fol = doc.add_paragraph()
    p_fol.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_fol.paragraph_format.space_after = Pt(4)
    rf1 = p_fol.add_run(f"{t_rep['folio_label']} ")
    rf1.bold = True
    rf1.font.size = Pt(10.5)
    rf2 = p_fol.add_run(report_id)
    rf2.font.name = "Consolas"
    rf2.font.size = Pt(10.0)

    gen_date = str(meta.get("generated_utc", ""))[:10]
    p_gen = doc.add_paragraph()
    p_gen.alignment = WD_ALIGN_PARAGRAPH.CENTER
    rg = p_gen.add_run(f"{t_rep['generated_on_label']} {gen_date}")
    rg.font.size = Pt(10)
    rg.font.color.rgb = GRAY_RGB

    doc.add_page_break()


def _add_section_heading(doc: Document, title: str, numbered: str | None = None, page_break: bool = False) -> None:
    if page_break:
        doc.add_page_break()
    text = f"{numbered}. {title}" if numbered else title
    h = doc.add_heading(text, level=1)
    for run in h.runs:
        run.font.name = "Calibri"
        run.font.size = Pt(14)
        run.font.bold = True
        run.font.color.rgb = NAVY_RGB
    h.paragraph_format.space_before = Pt(10)
    h.paragraph_format.space_after = Pt(6)
    h.paragraph_format.keep_with_next = True
    _add_paragraph_bottom_border(h, color_hex=NAVY_HEX, sz="6")


def _add_body_paragraph(doc: Document, parts: list[tuple[str, str]]) -> None:
    """Agrega un párrafo justificado con segmentos (texto, estilo: ''|'b'|'i'|'code')."""
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    for text, style in parts:
        run = p.add_run(text)
        if style == "b":
            run.bold = True
        elif style == "i":
            run.italic = True
        elif style == "code":
            run.font.name = "Consolas"
            run.font.size = Pt(9.5)


def _add_figure(
    doc: Document,
    img_path: Path | None,
    fig_num: int,
    caption: str,
    loc: Locale,
    width_cm: float = 15.5,
) -> None:
    if img_path is None or not img_path.exists():
        return
    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.space_before = Pt(6)
    p_img.paragraph_format.space_after = Pt(2)
    p_img.paragraph_format.keep_with_next = True
    p_img.add_run().add_picture(str(img_path), width=Cm(width_cm))

    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_cap.paragraph_format.space_after = Pt(10)
    r_lbl = p_cap.add_run(f"{_FIG_WORD.get(loc.code, 'Figure')} {fig_num}. ")
    r_lbl.bold = True
    r_lbl.font.size = Pt(9.0)
    r_lbl.font.color.rgb = NAVY_RGB
    r_txt = p_cap.add_run(_clean_latex_text(caption))
    r_txt.italic = True
    r_txt.font.size = Pt(9.0)
    r_txt.font.color.rgb = GRAY_RGB


def _add_simple_table(
    doc: Document,
    df: pd.DataFrame,
    tab_num: int,
    caption: str,
    index_header: str,
    loc: Locale,
    decimals: int = 2,
) -> None:
    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p_cap.paragraph_format.space_before = Pt(8)
    p_cap.paragraph_format.space_after = Pt(3)
    p_cap.paragraph_format.keep_with_next = True
    r_lbl = p_cap.add_run(f"{_TAB_WORD.get(loc.code, 'Table')} {tab_num}. ")
    r_lbl.bold = True
    r_lbl.font.size = Pt(9.5)
    r_lbl.font.color.rgb = NAVY_RGB
    r_txt = p_cap.add_run(_clean_latex_text(caption))
    r_txt.font.size = Pt(9.5)

    cols = [index_header] + [str(c) for c in df.columns]
    table = doc.add_table(rows=1 + len(df), cols=len(cols))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(table)
    _set_repeat_header_row(table.rows[0])

    # Encabezado
    for j, col_name in enumerate(cols):
        cell = table.cell(0, j)
        _set_cell_shading(cell, NAVY_HEX)
        _set_cell_margins(cell, top=55, bottom=55, left=70, right=70)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT if j == 0 else WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(0)
        r = p.add_run(_clean_latex_text(col_name))
        r.bold = True
        r.font.size = Pt(8.5)
        r.font.color.rgb = RGBColor(255, 255, 255)

    # Filas de datos
    for i, (idx_val, row) in enumerate(df.iterrows(), start=1):
        bg = "F8FAFC" if i % 2 == 0 else "FFFFFF"
        row_cells = table.rows[i].cells
        vals = [str(idx_val)] + [
            f"{v:.{decimals}f}" if isinstance(v, (float, np.floating)) and np.isfinite(v) else str(v)
            for v in row.tolist()
        ]
        for j, val_str in enumerate(vals):
            cell = row_cells[j]
            _set_cell_shading(cell, bg)
            _set_cell_margins(cell, top=40, bottom=40, left=70, right=70)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT if j == 0 else WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_after = Pt(0)
            r = p.add_run(val_str)
            r.font.size = Pt(8.5)
            if j == 0:
                r.bold = True

    p_after = doc.add_paragraph()
    p_after.paragraph_format.space_after = Pt(4)


def _add_heatmap_table(
    doc: Document,
    df: pd.DataFrame,
    tab_num: int,
    caption: str,
    index_header: str,
    loc: Locale,
) -> None:
    """Agrega una tabla de frecuencias (%) con mapa de calor nativo en Word."""
    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p_cap.paragraph_format.space_before = Pt(8)
    p_cap.paragraph_format.space_after = Pt(3)
    p_cap.paragraph_format.keep_with_next = True
    r_lbl = p_cap.add_run(f"{_TAB_WORD.get(loc.code, 'Table')} {tab_num}. ")
    r_lbl.bold = True
    r_lbl.font.size = Pt(9.5)
    r_lbl.font.color.rgb = NAVY_RGB
    r_txt = p_cap.add_run(_clean_latex_text(caption))
    r_txt.font.size = Pt(9.5)

    # Calcula máximo solo en celdas interiores (excluye filas y columnas de totales)
    row_is_total = [str(idx).strip().upper() in _TOTAL_LABELS for idx in df.index]
    col_is_total = [str(col).strip().upper() in _TOTAL_LABELS for col in df.columns]

    interior_vals: list[float] = []
    for r_i, (_, row) in enumerate(df.iterrows()):
        if row_is_total[r_i]:
            continue
        for c_i, val in enumerate(row.tolist()):
            if col_is_total[c_i]:
                continue
            try:
                fval = float(val)
                if np.isfinite(fval):
                    interior_vals.append(fval)
            except (TypeError, ValueError):
                pass
    vmax = max(interior_vals) if interior_vals else 1.0

    n_cols = 1 + len(df.columns)
    font_pt = 6.5 if n_cols >= 12 else (7.0 if n_cols >= 9 else 7.8)

    table = doc.add_table(rows=1 + len(df), cols=n_cols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(table)
    _set_repeat_header_row(table.rows[0])

    # Encabezado
    headers = [index_header] + [str(c) for c in df.columns]
    for j, h_text in enumerate(headers):
        cell = table.cell(0, j)
        _set_cell_shading(cell, NAVY_HEX)
        _set_cell_margins(cell, top=35, bottom=35, left=30, right=30)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT if j == 0 else WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(0)
        r = p.add_run(_clean_latex_text(h_text))
        r.bold = True
        r.font.size = Pt(font_pt)
        r.font.color.rgb = RGBColor(255, 255, 255)

    # Filas de datos con sombreado por intensidad
    for r_i, (idx_val, row) in enumerate(df.iterrows()):
        is_tot_row = row_is_total[r_i]
        row_cells = table.rows[r_i + 1].cells

        # Primera columna (sector o intervalo Tp)
        c0 = row_cells[0]
        _set_cell_shading(c0, TOTAL_BG_HEX if is_tot_row else "F4F7FA")
        _set_cell_margins(c0, top=25, bottom=25, left=35, right=35)
        c0.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p0 = c0.paragraphs[0]
        p0.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p0.paragraph_format.space_after = Pt(0)
        r0 = p0.add_run(str(idx_val))
        r0.bold = True
        r0.font.size = Pt(font_pt)

        for c_i, raw_val in enumerate(row.tolist()):
            cell = row_cells[c_i + 1]
            is_tot_cell = is_tot_row or col_is_total[c_i]
            try:
                fval = float(raw_val)
            except (TypeError, ValueError):
                fval = np.nan

            if not np.isfinite(fval) or abs(fval) < 0.005:
                txt = "--"
                bg_hex, white_txt = (TOTAL_BG_HEX if is_tot_cell else "FFFFFF"), False
            else:
                txt = f"{fval:.2f}"
                if is_tot_cell:
                    bg_hex, white_txt = TOTAL_BG_HEX, False
                else:
                    bg_hex, white_txt = _heatmap_color(fval, vmax)

            _set_cell_shading(cell, bg_hex)
            _set_cell_margins(cell, top=25, bottom=25, left=25, right=25)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_after = Pt(0)
            r = p.add_run(txt)
            r.font.size = Pt(font_pt)
            if is_tot_cell:
                r.bold = True
            if white_txt:
                r.bold = True
                r.font.color.rgb = RGBColor(255, 255, 255)

    p_after = doc.add_paragraph()
    p_after.paragraph_format.space_after = Pt(4)


def _add_callout_box(doc: Document, heading: str, body: str) -> None:
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    cell.width = Cm(17.0)
    _set_cell_shading(cell, CALLOUT_BG_HEX)
    _set_cell_margins(cell, top=110, bottom=110, left=140, right=140)
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_pr.append(
        parse_xml(
            f'<w:tcBorders {nsdecls("w")}>'
            f'  <w:top w:val="single" w:sz="6" w:space="0" w:color="{NAVY_HEX}"/>'
            f'  <w:bottom w:val="single" w:sz="6" w:space="0" w:color="{NAVY_HEX}"/>'
            f'  <w:left w:val="single" w:sz="18" w:space="0" w:color="{NAVY_HEX}"/>'
            f'  <w:right w:val="single" w:sz="6" w:space="0" w:color="{NAVY_HEX}"/>'
            f"</w:tcBorders>"
        )
    )
    p = cell.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p.paragraph_format.space_after = Pt(3)
    rh = p.add_run(heading)
    rh.bold = True
    rh.font.size = Pt(9.5)
    rh.font.color.rgb = NAVY_RGB

    p2 = cell.add_paragraph()
    p2.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p2.paragraph_format.space_after = Pt(0)
    rb = p2.add_run(body)
    rb.font.size = Pt(9.2)


# ============================================================
# Narrativa trilingüe fiel a body_{es,en,fr}.tex.j2
# ============================================================

def _build_sections_body(
    doc: Document,
    summary: dict,
    site_out_dir: Path,
    loc: Locale,
) -> None:
    meta = summary["metadata"]
    site = meta["site_name"]
    coords_str = loc.format_coords(float(meta["target_lat"]), float(meta["target_lon"]), decimals=3)
    d_dir = summary["directional"]
    d_dist = summary["distributions"]
    d_pot = summary["extremes_pot_gpd"]
    d_joint = summary["wave_joint_hs_tp"]
    sl = summary["sea_level_trend"]
    figs = summary["artifacts"]["figures"]
    csv_dir = site_out_dir / "tables"

    t_rep = loc.section("report")
    t_tab = loc.section("tables")
    sec_hdr = _SECTOR_INDEX_HEADER.get(loc.code, "Sector (°)")

    w_dom = _tr_sector(d_dir["wind"]["dominant_sector_name"], loc)
    wv_dom = _tr_sector(d_dir["wave"]["dominant_sector_name"], loc)
    c_dom = _tr_sector(d_dir["current"]["dominant_sector_name"], loc)
    w_fit = loc.dist_name(d_dist["wind"]["best_fit"]["name"])
    wv_fit = loc.dist_name(d_dist["wave"]["best_fit"]["name"])
    pk_m = _tr_month(sl["peak_month_name"], loc)
    tr_m = _tr_month(sl["trough_month_name"], loc)

    def fig_file(key: str) -> Path | None:
        return _resolve_figure_for_docx(site_out_dir, figs.get(key))

    # --- SECCIÓN 1: Ubicación, fuentes y metodología ---
    _add_section_heading(doc, t_rep["sec_location"], numbered="1", page_break=False)

    if loc.code == "es":
        _add_body_paragraph(doc, [
            ("El clima marítimo de ", ""), (site, "b"),
            (" (Figura 1) se caracterizó a partir de las principales variables que controlan la dinámica costera: viento, oleaje, corrientes superficiales y nivel del mar. Para ello se emplearon productos del ", ""),
            ("Copernicus Marine Environment Monitoring Service", "i"),
            (" (CMEMS), los cuales integran observaciones satelitales, mediciones ", ""),
            ("in situ", "i"),
            (" y modelos numéricos con asimilación de datos. El punto de referencia se localizó en las coordenadas (", ""),
            (coords_str, ""),
            ("), resumidas en la Tabla 1. El periodo analizado abarcó del ", ""),
            (f"{meta['requested_start']} al {meta['requested_end']} ({_fmt(sl['duration_years'], 1)} años), capturando la variabilidad estacional e interanual de la región.", ""),
        ])
    elif loc.code == "en":
        _add_body_paragraph(doc, [
            ("The marine climate of ", ""), (site, "b"),
            (" (Figure 1) was characterized from the main variables governing coastal dynamics: wind, waves, surface currents, and sea level. Products from the ", ""),
            ("Copernicus Marine Environment Monitoring Service", "i"),
            (" (CMEMS) were used, integrating satellite observations, ", ""),
            ("in situ", "i"),
            (" measurements, and data-assimilating numerical models. The reference point was located at coordinates (", ""),
            (coords_str, ""),
            ("), summarized in Table 1. The analyzed period spanned from ", ""),
            (f"{meta['requested_start']} to {meta['requested_end']} ({_fmt(sl['duration_years'], 1)} years), capturing the seasonal and interannual variability of the region.", ""),
        ])
    else:
        _add_body_paragraph(doc, [
            ("Le climat maritime de ", ""), (site, "b"),
            (" (Figure 1) a été caractérisé à partir des principales variables régissant la dynamique côtière : vent, houle, courants de surface et niveau marin. Pour cela, des produits du ", ""),
            ("Copernicus Marine Environment Monitoring Service", "i"),
            (" (CMEMS) ont été utilisés, intégrant observations satellitaires, mesures ", ""),
            ("in situ", "i"),
            (" et modèles numériques avec assimilation de données. Le point de référence a été localisé aux coordonnées (", ""),
            (coords_str, ""),
            ("), résumées dans le Tableau 1. La période analysée s'étend du ", ""),
            (f"{meta['requested_start']} au {meta['requested_end']} ({_fmt(sl['duration_years'], 1)} ans), permettant de capter la variabilité saisonnière et interannuelle de la région.", ""),
        ])

    _add_figure(doc, fig_file("mapa_ubicacion"), 1, t_rep["fig_map_caption"], loc, width_cm=13.5)

    # Tabla 1: Coordenadas del punto
    loc_col, lat_col, lon_col = loc.t("cols.location"), loc.t("cols.latitude"), loc.t("cols.longitude")
    df_point = pd.DataFrame([{
        loc_col: site,
        lat_col: round(float(meta["target_lat"]), 2),
        lon_col: round(float(meta["target_lon"]), 2),
    }]).set_index(loc_col)
    _add_simple_table(doc, df_point, 1, t_tab["point_caption"], loc_col, loc, decimals=2)

    if loc.code == "es":
        _add_body_paragraph(doc, [
            ("Para el viento, el oleaje y las corrientes superficiales se evaluaron las series temporales, los diagramas de frecuencia direccional (rosas anuales y estacionales) y los regímenes medio y extremal. El régimen medio se analizó mediante histogramas de frecuencia, funciones de distribución acumulada y, para el viento y el oleaje, el ajuste comparativo de cuatro distribuciones teóricas (Weibull, Normal, Log-Normal y Gumbel), seleccionando aquella con el mayor coeficiente de determinación (R²).", ""),
        ])
        _add_body_paragraph(doc, [
            ("El régimen extremal escalar se estimó mediante la metodología de picos sobre umbral (", ""),
            ("Peaks Over Threshold", "i"),
            (", POT), seleccionando eventos independientes separados temporalmente por encima de un umbral alto predefinido para cada variable. Las excedencias resultantes se ajustaron a una Distribución de Pareto Generalizada (", ""),
            ("Generalized Pareto Distribution", "i"),
            (", GPD) con intervalos de confianza al 95% obtenidos mediante remuestreo ", ""),
            ("bootstrap", "i"),
            (". Finalmente, para el nivel del mar se evaluaron su ciclo estacional mensual, la descomposición de varianza y la tendencia lineal desestacionalizada.", ""),
        ])
    elif loc.code == "en":
        _add_body_paragraph(doc, [
            ("For wind, waves, and surface currents, time series, directional frequency diagrams (annual and seasonal roses), and mean and extreme regimes were evaluated. The mean regime was analyzed through frequency histograms, cumulative distribution functions, and, for wind and waves, a comparative fit of four theoretical distributions (Weibull, Normal, Log-Normal, and Gumbel), selecting the distribution yielding the highest coefficient of determination (R²).", ""),
        ])
        _add_body_paragraph(doc, [
            ("The scalar extreme regime was estimated using the ", ""),
            ("Peaks Over Threshold", "i"),
            (" (POT) methodology, selecting temporally independent events exceeding a predefined high threshold for each variable. The resulting exceedances were fitted to a ", ""),
            ("Generalized Pareto Distribution", "i"),
            (" (GPD) with 95% confidence intervals obtained via ", ""),
            ("bootstrap", "i"),
            (" resampling. Finally, for sea level, the monthly seasonal cycle, variance decomposition, and deseasonalized linear trend were evaluated.", ""),
        ])
    else:
        _add_body_paragraph(doc, [
            ("Pour le vent, la houle et les courants de surface, les séries temporelles, les diagrammes de fréquence directionnelle (roses annuelle et saisonnières) ainsi que les régimes moyen et extrême ont été évalués. Le régime moyen a été analysé au moyen d'histogrammes de fréquence, de fonctions de répartition cumulée et, pour le vent et la houle, de l'ajustement comparatif de quatre lois théoriques (Weibull, Normale, Log-Normale et Gumbel), en retenant celle présentant le meilleur coefficient de détermination (R²).", ""),
        ])
        _add_body_paragraph(doc, [
            ("Le régime extrême scalaire a été estimé selon la méthode des pics au-dessus d'un seuil (", ""),
            ("Peaks Over Threshold", "i"),
            (", POT), en sélectionnant des événements indépendants séparés dans le temps au-delà d'un seuil élevé prédéfini pour chaque variable. Les dépassements obtenus ont été ajustés à une loi de Pareto généralisée (", ""),
            ("Generalized Pareto Distribution", "i"),
            (", GPD) avec des intervalles de confiance à 95% calculés par rééchantillonnage ", ""),
            ("bootstrap", "i"),
            (". Enfin, pour le niveau marin, le cycle saisonnier mensuel, la décomposition de variance et la tendance linéaire désaisonnalisée ont été évalués.", ""),
        ])

    # --- SECCIÓN 2: Régimen de viento ---
    _add_section_heading(doc, t_rep["sec_wind"], numbered="2", page_break=True)

    if loc.code == "es":
        _add_body_paragraph(doc, [
            ("La caracterización del viento superficial se realizó con el producto ", ""),
            ("Global Ocean – Level 4 Sea Surface Wind and Stress Fields", "i"),
            (" (", ""), ("WIND_GLO_PHY_L4_MY_012_006", "code"),
            (") del CMEMS, que provee campos horarios de viento con una resolución espacial de 0.25° y 0.125°. Este conjunto combina observaciones de dispersómetros con el reanálisis ERA5 del Centro Europeo de Predicción a Medio Plazo (ECMWF) para corregir sesgos persistentes en los campos horarios de viento.", ""),
        ])
        _add_body_paragraph(doc, [
            ("La serie temporal de velocidad y dirección del viento para todo el periodo se presenta en la Figura 2. La Figura 3 muestra las rosas de viento anual y estacionales, y la Tabla 2 detalla la distribución porcentual por sectores direccionales e intervalos de velocidad. A escala anual, la dirección predominante proviene del sector ", ""),
            (w_dom, "b"),
            (f" ({_fmt(d_dir['wind']['dominant_sector_deg'], 1)}°), concentrando el {_fmt(d_dir['wind']['dominant_sector_pct'], 2)}% de las observaciones.", ""),
        ])
    elif loc.code == "en":
        _add_body_paragraph(doc, [
            ("Surface wind was characterized using the CMEMS ", ""),
            ("Global Ocean – Level 4 Sea Surface Wind and Stress Fields", "i"),
            (" product (", ""), ("WIND_GLO_PHY_L4_MY_012_006", "code"),
            ("), which provides hourly wind fields at spatial resolutions of 0.25° and 0.125°. This dataset combines scatterometer observations with the ECMWF ERA5 reanalysis to correct persistent biases in hourly surface wind fields.", ""),
        ])
        _add_body_paragraph(doc, [
            ("The time series of wind speed and direction for the full period is shown in Figure 2. Figure 3 presents the annual and seasonal wind roses, and Table 2 details the percentage distribution by directional sectors and speed classes. On an annual basis, the prevailing wind blows from the ", ""),
            (w_dom, "b"),
            (f" sector ({_fmt(d_dir['wind']['dominant_sector_deg'], 1)}°), accounting for {_fmt(d_dir['wind']['dominant_sector_pct'], 2)}% of observations.", ""),
        ])
    else:
        _add_body_paragraph(doc, [
            ("La caractérisation du vent de surface a été effectuée à l'aide du produit ", ""),
            ("Global Ocean – Level 4 Sea Surface Wind and Stress Fields", "i"),
            (" (", ""), ("WIND_GLO_PHY_L4_MY_012_006", "code"),
            (") du CMEMS, qui fournit des champs horaires de vent à une résolution spatiale de 0.25° et 0.125°. Ce jeu de données combine les observations de diffusiomètres avec la réanalyse ERA5 du Centre européen pour les prévisions météorologiques à moyen terme (CEPMMT/ECMWF) afin de corriger les biais persistants des champs horaires de vent.", ""),
        ])
        _add_body_paragraph(doc, [
            ("La série temporelle de vitesse et de direction du vent sur l'ensemble de la période est présentée à la Figure 2. La Figure 3 montre les roses des vents annuelle et saisonnières, et le Tableau 2 détaille la répartition en pourcentage par secteurs directionnels et classes de vitesse. À l'échelle annuelle, la direction dominante provient du secteur ", ""),
            (w_dom, "b"),
            (f" ({_fmt(d_dir['wind']['dominant_sector_deg'], 1)}°), concentrant {_fmt(d_dir['wind']['dominant_sector_pct'], 2)}% des observations.", ""),
        ])

    _add_figure(doc, fig_file("viento_serie"), 2, t_rep["fig_wind_series_caption"], loc, width_cm=16.5)
    _add_figure(doc, fig_file("viento_rosas"), 3, t_rep["fig_wind_roses_caption"], loc, width_cm=15.0)

    w_csv = _find_csv(csv_dir, ("dir_wind", "viento_direccional"))
    if w_csv is not None:
        _add_heatmap_table(doc, pd.read_csv(w_csv, index_col=0), 2, t_tab["wind_dir_caption"], sec_hdr, loc)

    if loc.code == "es":
        _add_body_paragraph(doc, [
            (f"En el régimen medio (Figura 4), la velocidad del viento presenta una media de {_fmt(d_dist['wind']['mean'])} m/s (desviación estándar de {_fmt(d_dist['wind']['std'])} m/s), una mediana de {_fmt(d_dist['wind']['percentiles']['50.0'])} m/s, un percentil 75% de {_fmt(d_dist['wind']['percentiles']['75.0'])} m/s y un percentil 99% de {_fmt(d_dist['wind']['percentiles']['99.0'])} m/s. Entre las distribuciones candidatas, el mejor ajuste corresponde a ", ""),
            (w_fit, "b"),
            (f" (R² = {_fmt(d_dist['wind']['best_fit']['r2_pct'])}%), representado en el papel probabilístico de la Figura 4c.", ""),
        ])
    elif loc.code == "en":
        _add_body_paragraph(doc, [
            (f"In the mean regime (Figure 4), wind speed exhibits a mean of {_fmt(d_dist['wind']['mean'])} m/s (standard deviation of {_fmt(d_dist['wind']['std'])} m/s), a median of {_fmt(d_dist['wind']['percentiles']['50.0'])} m/s, a 75th percentile of {_fmt(d_dist['wind']['percentiles']['75.0'])} m/s, and a 99th percentile of {_fmt(d_dist['wind']['percentiles']['99.0'])} m/s. Among the candidate distributions, the best fit corresponds to ", ""),
            (w_fit, "b"),
            (f" (R² = {_fmt(d_dist['wind']['best_fit']['r2_pct'])}%), shown on the probability paper in Figure 4c.", ""),
        ])
    else:
        _add_body_paragraph(doc, [
            (f"En régime moyen (Figure 4), la vitesse du vent présente une moyenne de {_fmt(d_dist['wind']['mean'])} m/s (écart-type de {_fmt(d_dist['wind']['std'])} m/s), une médiane de {_fmt(d_dist['wind']['percentiles']['50.0'])} m/s, un 75e percentile de {_fmt(d_dist['wind']['percentiles']['75.0'])} m/s et un 99e percentile de {_fmt(d_dist['wind']['percentiles']['99.0'])} m/s. Parmi les lois candidates, le meilleur ajustement correspond à la loi ", ""),
            (w_fit, "b"),
            (f" (R² = {_fmt(d_dist['wind']['best_fit']['r2_pct'])}%), représentée sur le papier probabiliste de la Figure 4c.", ""),
        ])

    _add_figure(doc, fig_file("viento_dist"), 4, loc.t("report.fig_wind_dist_caption", dist=w_fit), loc, width_cm=15.5)

    if loc.code == "es":
        _add_body_paragraph(doc, [
            (f"Para el análisis extremal POT-GPD se aplicó un umbral correspondiente al percentil 99.9% (u = {_fmt(d_pot['wind']['threshold'])} m/s), identificándose {d_pot['wind']['n_events']} eventos independientes (Figura 5). Se estiman velocidades extremas de {_fmt(d_pot['wind']['return_levels']['50']['value'])} m/s para un periodo de retorno de 50 años y de {_fmt(d_pot['wind']['return_levels']['100']['value'])} m/s para 100 años. Cabe señalar que los productos de reanálisis atmosférico tienden a subestimar las intensidades asociadas a ciclones tropicales, por lo que estos valores pueden resultar conservadores frente a huracanes intensos.", ""),
        ])
    elif loc.code == "en":
        _add_body_paragraph(doc, [
            (f"For the POT-GPD extreme value analysis, a threshold corresponding to the 99.9th percentile (u = {_fmt(d_pot['wind']['threshold'])} m/s) was applied, identifying {d_pot['wind']['n_events']} independent events (Figure 5). Extreme wind speeds are estimated at {_fmt(d_pot['wind']['return_levels']['50']['value'])} m/s for a 50-year return period and {_fmt(d_pot['wind']['return_levels']['100']['value'])} m/s for 100 years. Note that atmospheric reanalysis products tend to underestimate wind intensities associated with tropical cyclones; therefore, these values may be conservative under intense hurricane conditions.", ""),
        ])
    else:
        _add_body_paragraph(doc, [
            (f"Pour l'analyse extrême POT-GPD, un seuil correspondant au 99.9e percentile (u = {_fmt(d_pot['wind']['threshold'])} m/s) a été appliqué, identifiant {d_pot['wind']['n_events']} événements indépendants (Figure 5). Les vitesses extrêmes sont estimées à {_fmt(d_pot['wind']['return_levels']['50']['value'])} m/s pour une période de retour de 50 ans et à {_fmt(d_pot['wind']['return_levels']['100']['value'])} m/s pour 100 ans. Il convient de noter que les réanalyses atmosphériques tendent à sous-estimer les vents associés aux cyclones tropicaux, de sorte que ces estimations peuvent rester prudentes face aux ouragans intenses.", ""),
        ])

    _add_figure(doc, fig_file("viento_pot"), 5, t_rep["fig_wind_pot_caption"], loc, width_cm=13.5)

    # --- SECCIÓN 3: Régimen de oleaje ---
    _add_section_heading(doc, t_rep["sec_wave"], numbered="3", page_break=True)

    if loc.code == "es":
        _add_body_paragraph(doc, [
            ("El oleaje se caracterizó mediante el reanálisis global WAVERYS del CMEMS, que ofrece series 3-horarias de altura de ola significante (Hs), periodo pico (Tp) y dirección media (Dp) sobre una malla regular de 0.2° desde 1980 hasta la actualidad. El producto deriva del modelo espectral de tercera generación MFWAM, incorpora el efecto de las corrientes oceánicas de GLORYS12 y asimila observaciones altimétricas de Hs así como espectros direccionales de radar SAR de Sentinel-1 a partir de 2017 (Law-Chune et al., 2021).", ""),
        ])
        _add_body_paragraph(doc, [
            ("La serie temporal de Hs, Tp y Dp frente a ", ""), (site, "b"),
            (" se muestra en la Figura 6. Las rosas de oleaje anual y estacionales se presentan en la Figura 7 y sus frecuencias direccionales en la Tabla 3. En el cómputo anual, el oleaje incide predominantemente desde el sector ", ""),
            (wv_dom, "b"),
            (f" ({_fmt(d_dir['wave']['dominant_sector_deg'], 1)}°), concentrando el {_fmt(d_dir['wave']['dominant_sector_pct'], 2)}% de los registros.", ""),
        ])
    elif loc.code == "en":
        _add_body_paragraph(doc, [
            ("Waves were characterized using the CMEMS global wave reanalysis WAVERYS, which provides 3-hourly time series of significant wave height (Hs), peak period (Tp), and mean wave direction (Dp) on a regular 0.2° grid from 1980 to the present. The product is derived from the third-generation spectral model MFWAM, incorporates ocean current effects from GLORYS12, and assimilates altimetric Hs observations as well as Sentinel-1 SAR directional wave spectra since 2017 (Law-Chune et al., 2021).", ""),
        ])
        _add_body_paragraph(doc, [
            ("The time series of Hs, Tp, and Dp off ", ""), (site, "b"),
            (" is shown in Figure 6. Annual and seasonal wave roses are presented in Figure 7 and their directional frequencies in Table 3. On an annual basis, waves arrive predominantly from the ", ""),
            (wv_dom, "b"),
            (f" sector ({_fmt(d_dir['wave']['dominant_sector_deg'], 1)}°), accounting for {_fmt(d_dir['wave']['dominant_sector_pct'], 2)}% of the records.", ""),
        ])
    else:
        _add_body_paragraph(doc, [
            ("La houle a été caractérisée au moyen de la réanalyse globale WAVERYS du CMEMS, qui fournit des séries trihoraires de hauteur significative (Hs), de période de pic (Tp) et de direction moyenne (Dp) sur une grille régulière de 0.2° depuis 1980 jusqu'à aujourd'hui. Ce produit est issu du modèle spectral de troisième génération MFWAM, intègre l'effet des courants océaniques de GLORYS12 et assimile les observations altimétriques de Hs ainsi que les spectres directionnels radar SAR de Sentinel-1 à partir de 2017 (Law-Chune et al., 2021).", ""),
        ])
        _add_body_paragraph(doc, [
            ("La série temporelle de Hs, Tp et Dp au large de ", ""), (site, "b"),
            (" est présentée à la Figure 6. Les roses de houle annuelle et saisonnières figurent à la Figure 7 et leurs fréquences directionnelles dans le Tableau 3. Sur le bilan annuel, la houle provient majoritairement du secteur ", ""),
            (wv_dom, "b"),
            (f" ({_fmt(d_dir['wave']['dominant_sector_deg'], 1)}°), regroupant {_fmt(d_dir['wave']['dominant_sector_pct'], 2)}% des enregistrements.", ""),
        ])

    _add_figure(doc, fig_file("oleaje_serie"), 6, t_rep["fig_wave_series_caption"], loc, width_cm=16.5)
    _add_figure(doc, fig_file("oleaje_rosas"), 7, t_rep["fig_wave_roses_caption"], loc, width_cm=15.0)

    wv_csv = _find_csv(csv_dir, ("dir_wave", "oleaje_direccional"))
    if wv_csv is not None:
        _add_heatmap_table(doc, pd.read_csv(wv_csv, index_col=0), 3, t_tab["wave_dir_caption"], sec_hdr, loc)

    if loc.code == "es":
        _add_body_paragraph(doc, [
            (f"Respecto al régimen medio de Hs (Figura 8), el valor promedio es de {_fmt(d_dist['wave']['mean'])} m (mediana de {_fmt(d_dist['wave']['percentiles']['50.0'])} m y percentil 99% de {_fmt(d_dist['wave']['percentiles']['99.0'])} m), manteniéndose por debajo de {_fmt(d_dist['wave']['percentiles']['75.0'])} m el 75% del tiempo. La distribución teórica con mejor ajuste es ", ""),
            (wv_fit, "b"),
            (f" (R² = {_fmt(d_dist['wave']['best_fit']['r2_pct'])}%).", ""),
        ])
    elif loc.code == "en":
        _add_body_paragraph(doc, [
            (f"Regarding the mean regime of Hs (Figure 8), the average value is {_fmt(d_dist['wave']['mean'])} m (median of {_fmt(d_dist['wave']['percentiles']['50.0'])} m and 99th percentile of {_fmt(d_dist['wave']['percentiles']['99.0'])} m), remaining below {_fmt(d_dist['wave']['percentiles']['75.0'])} m 75% of the time. The theoretical distribution with the best fit is ", ""),
            (wv_fit, "b"),
            (f" (R² = {_fmt(d_dist['wave']['best_fit']['r2_pct'])}%).", ""),
        ])
    else:
        _add_body_paragraph(doc, [
            (f"Concernant le régime moyen de Hs (Figure 8), la valeur moyenne est de {_fmt(d_dist['wave']['mean'])} m (médiane de {_fmt(d_dist['wave']['percentiles']['50.0'])} m et 99e percentile de {_fmt(d_dist['wave']['percentiles']['99.0'])} m), en restant inférieure à {_fmt(d_dist['wave']['percentiles']['75.0'])} m pendant 75% du temps. La loi théorique la mieux ajustée est ", ""),
            (wv_fit, "b"),
            (f" (R² = {_fmt(d_dist['wave']['best_fit']['r2_pct'])}%).", ""),
        ])

    _add_figure(doc, fig_file("oleaje_dist"), 8, loc.t("report.fig_wave_dist_caption", dist=wv_fit), loc, width_cm=15.5)

    if loc.code == "es":
        _add_body_paragraph(doc, [
            (f"La distribución conjunta de Hs frente a Tp se presenta en la Figura 9 y se cuantifica en la Tabla 4. El estado de mar modal se ubica en torno a Hs ≈ {_fmt(d_joint['mode_hs_m'])} m y Tp ≈ {_fmt(d_joint['mode_tp_s'], 1)} s, con una frecuencia de ocurrencia del {_fmt(d_joint['mode_pct'])}%.", ""),
        ])
    elif loc.code == "en":
        _add_body_paragraph(doc, [
            (f"The joint distribution of Hs versus Tp is presented in Figure 9 and quantified in Table 4. The modal sea state occurs around Hs ≈ {_fmt(d_joint['mode_hs_m'])} m and Tp ≈ {_fmt(d_joint['mode_tp_s'], 1)} s, with a frequency of occurrence of {_fmt(d_joint['mode_pct'])}%.", ""),
        ])
    else:
        _add_body_paragraph(doc, [
            (f"La distribution conjointe de Hs en fonction de Tp est présentée à la Figure 9 et quantifiée dans le Tableau 4. L'état de mer modal se situe autour de Hs ≈ {_fmt(d_joint['mode_hs_m'])} m et Tp ≈ {_fmt(d_joint['mode_tp_s'], 1)} s, avec une fréquence d'occurrence de {_fmt(d_joint['mode_pct'])}%.", ""),
        ])

    _add_figure(doc, fig_file("oleaje_hs_tp"), 9, t_rep["fig_wave_hs_tp_caption"], loc, width_cm=12.0)

    hstp_csv = _find_csv(csv_dir, ("hs_tp", "oleaje_hs_tp"))
    if hstp_csv is not None:
        _add_heatmap_table(
            doc, pd.read_csv(hstp_csv, index_col=0), 4,
            t_tab["hs_tp_caption"], t_tab["hs_tp_index_header"], loc,
        )

    if loc.code == "es":
        _add_body_paragraph(doc, [
            (f"En el régimen extremal POT-GPD (Figura 10), utilizando el percentil 99.9% como umbral (Hs99.9 = {_fmt(d_pot['wave']['threshold'])} m, {d_pot['wave']['n_events']} eventos independientes), la altura significante alcanza {_fmt(d_pot['wave']['return_levels']['50']['value'])} m para un periodo de retorno de 50 años y {_fmt(d_pot['wave']['return_levels']['100']['value'])} m para 100 años.", ""),
        ])
    elif loc.code == "en":
        _add_body_paragraph(doc, [
            (f"In the POT-GPD extreme regime (Figure 10), using the 99.9th percentile as threshold (Hs99.9 = {_fmt(d_pot['wave']['threshold'])} m, {d_pot['wave']['n_events']} independent events), significant wave height reaches {_fmt(d_pot['wave']['return_levels']['50']['value'])} m for a 50-year return period and {_fmt(d_pot['wave']['return_levels']['100']['value'])} m for 100 years.", ""),
        ])
    else:
        _add_body_paragraph(doc, [
            (f"En régime extrême POT-GPD (Figure 10), avec le 99.9e percentile comme seuil (Hs99.9 = {_fmt(d_pot['wave']['threshold'])} m, {d_pot['wave']['n_events']} événements indépendants), la hauteur significative atteint {_fmt(d_pot['wave']['return_levels']['50']['value'])} m pour une période de retour de 50 ans et {_fmt(d_pot['wave']['return_levels']['100']['value'])} m pour 100 ans.", ""),
        ])

    _add_figure(doc, fig_file("oleaje_pot"), 10, t_rep["fig_wave_pot_caption"], loc, width_cm=13.5)

    # --- SECCIÓN 4: Corrientes superficiales ---
    _add_section_heading(doc, t_rep["sec_current"], numbered="4", page_break=True)

    if loc.code == "es":
        _add_body_paragraph(doc, [
            ("Las corrientes superficiales se obtuvieron del reanálisis oceánico global GLORYS12V1 del CMEMS, el cual cubre el periodo altimétrico desde 1993 con una resolución horizontal de 1/12° (aproximadamente 8 km), 50 niveles verticales y promedios diarios. El sistema se basa en la plataforma numérica NEMO forzada en superficie por los reanálisis atmosféricos del ECMWF y asimila observaciones altimétricas, temperatura superficial del mar satelital y perfiles ", ""),
            ("in situ", "i"),
            (" mediante un filtro de Kalman de orden reducido complementado con un esquema 3D-VAR (Lellouche et al., 2018). Para este estudio se extrajo la capa superficial del modelo.", ""),
        ])
        _add_body_paragraph(doc, [
            ("La Figura 11 muestra la serie temporal de velocidad y dirección de las corrientes superficiales. Las rosas anual y estacionales se presentan en la Figura 12 y sus frecuencias direccionales en la Tabla 5. El flujo se dirige principalmente hacia el sector ", ""),
            (c_dom, "b"),
            (f" ({_fmt(d_dir['current']['dominant_sector_deg'], 1)}°), concentrando el {_fmt(d_dir['current']['dominant_sector_pct'], 2)}% de las observaciones.", ""),
        ])
    elif loc.code == "en":
        _add_body_paragraph(doc, [
            ("Surface currents were obtained from the CMEMS global ocean reanalysis GLORYS12V1, which covers the altimetric period from 1993 onward at a horizontal resolution of 1/12° (approximately 8 km), 50 vertical levels, and daily averages. The system is based on the NEMO numerical platform forced at the surface by ECMWF atmospheric reanalyses and assimilates altimetric observations, satellite sea surface temperature, and ", ""),
            ("in situ", "i"),
            (" profiles via a reduced-order Kalman filter complemented by a 3D-VAR scheme (Lellouche et al., 2018). The surface layer of the model was extracted for this study.", ""),
        ])
        _add_body_paragraph(doc, [
            ("Figure 11 shows the time series of surface current speed and direction. Annual and seasonal roses are presented in Figure 12 and their directional frequencies in Table 5. The flow is directed predominantly toward the ", ""),
            (c_dom, "b"),
            (f" sector ({_fmt(d_dir['current']['dominant_sector_deg'], 1)}°), accounting for {_fmt(d_dir['current']['dominant_sector_pct'], 2)}% of observations.", ""),
        ])
    else:
        _add_body_paragraph(doc, [
            ("Les courants de surface ont été extraits de la réanalyse océanique globale GLORYS12V1 du CMEMS, qui couvre la période altimétrique depuis 1993 à une résolution horizontale de 1/12° (environ 8 km), sur 50 niveaux verticaux et en moyennes journalières. Le système repose sur la plateforme numérique NEMO, forcée en surface par les réanalyses atmosphériques de l'ECMWF, et assimile les observations altimétriques, la température de surface de la mer par satellite ainsi que les profils ", ""),
            ("in situ", "i"),
            (" au moyen d'un filtre de Kalman d'ordre réduit complété par un schéma 3D-VAR (Lellouche et al., 2018). La couche de surface du modèle a été extraite pour cette étude.", ""),
        ])
        _add_body_paragraph(doc, [
            ("La Figure 11 montre la série temporelle de la vitesse et de la direction des courants de surface. Les roses annuelle et saisonnières sont présentées à la Figure 12 et leurs fréquences directionnelles dans le Tableau 5. Le flux se dirige principalement vers le secteur ", ""),
            (c_dom, "b"),
            (f" ({_fmt(d_dir['current']['dominant_sector_deg'], 1)}°), concentrant {_fmt(d_dir['current']['dominant_sector_pct'], 2)}% des observations.", ""),
        ])

    _add_figure(doc, fig_file("corriente_serie"), 11, t_rep["fig_current_series_caption"], loc, width_cm=16.5)
    _add_figure(doc, fig_file("corriente_rosas"), 12, t_rep["fig_current_roses_caption"], loc, width_cm=15.0)

    c_csv = _find_csv(csv_dir, ("dir_current", "corriente_direccional"))
    if c_csv is not None:
        _add_heatmap_table(doc, pd.read_csv(c_csv, index_col=0), 5, t_tab["current_dir_caption"], sec_hdr, loc)

    if loc.code == "es":
        _add_body_paragraph(doc, [
            (f"En el régimen medio para el periodo analizado (Figura 13), las corrientes superficiales exhiben una velocidad media de {_fmt(d_dist['current']['mean'])} m/s (mediana de {_fmt(d_dist['current']['percentiles']['50.0'])} m/s y percentil 99% de {_fmt(d_dist['current']['percentiles']['99.0'])} m/s), siendo inferiores a {_fmt(d_dist['current']['percentiles']['75.0'])} m/s el 75% del tiempo.", ""),
        ])
    elif loc.code == "en":
        _add_body_paragraph(doc, [
            (f"In the mean regime for the analyzed period (Figure 13), surface currents exhibit a mean speed of {_fmt(d_dist['current']['mean'])} m/s (median of {_fmt(d_dist['current']['percentiles']['50.0'])} m/s and 99th percentile of {_fmt(d_dist['current']['percentiles']['99.0'])} m/s), remaining below {_fmt(d_dist['current']['percentiles']['75.0'])} m/s 75% of the time.", ""),
        ])
    else:
        _add_body_paragraph(doc, [
            (f"En régime moyen sur la période analysée (Figure 13), les courants de surface présentent une vitesse moyenne de {_fmt(d_dist['current']['mean'])} m/s (médiane de {_fmt(d_dist['current']['percentiles']['50.0'])} m/s et 99e percentile de {_fmt(d_dist['current']['percentiles']['99.0'])} m/s), demeurant inférieurs à {_fmt(d_dist['current']['percentiles']['75.0'])} m/s pendant 75% du temps.", ""),
        ])

    _add_figure(doc, fig_file("corriente_dist"), 13, t_rep["fig_current_dist_caption"], loc, width_cm=15.5)

    if loc.code == "es":
        _add_body_paragraph(doc, [
            (f"El régimen extremal POT-GPD se evaluó con un umbral correspondiente al percentil 99.5% (u = {_fmt(d_pot['current']['threshold'])} m/s, {d_pot['current']['n_events']} eventos independientes; Figura 14). Se estiman velocidades de {_fmt(d_pot['current']['return_levels']['1']['value'])} m/s para un periodo de retorno de 1 año y de {_fmt(d_pot['current']['return_levels']['100']['value'])} m/s para 100 años.", ""),
        ])
    elif loc.code == "en":
        _add_body_paragraph(doc, [
            (f"The POT-GPD extreme regime was evaluated using a threshold at the 99.5th percentile (u = {_fmt(d_pot['current']['threshold'])} m/s, {d_pot['current']['n_events']} independent events; Figure 14). Current speeds are estimated at {_fmt(d_pot['current']['return_levels']['1']['value'])} m/s for a 1-year return period and {_fmt(d_pot['current']['return_levels']['100']['value'])} m/s for 100 years.", ""),
        ])
    else:
        _add_body_paragraph(doc, [
            (f"Le régime extrême POT-GPD a été évalué avec un seuil correspondant au 99.5e percentile (u = {_fmt(d_pot['current']['threshold'])} m/s, {d_pot['current']['n_events']} événements indépendants ; Figure 14). Les vitesses estimées atteignent {_fmt(d_pot['current']['return_levels']['1']['value'])} m/s pour une période de retour de 1 an et {_fmt(d_pot['current']['return_levels']['100']['value'])} m/s pour 100 ans.", ""),
        ])

    _add_figure(doc, fig_file("corriente_pot"), 14, t_rep["fig_current_pot_caption"], loc, width_cm=13.5)

    # --- SECCIÓN 5: Nivel del mar y tendencia ---
    _add_section_heading(doc, t_rep["sec_sea_level"], numbered="5", page_break=True)

    sig_txt = (
        _clean_latex_text(t_rep["sig_true"])
        if sl["is_significant"]
        else _clean_latex_text(loc.t("report.sig_false", p=_fmt(sl["p_value"], 3)))
    )

    if loc.code == "es":
        _add_body_paragraph(doc, [
            ("El análisis del nivel del mar se realizó sobre las anomalías diarias de altura de superficie libre (", ""),
            ("sla", "code"),
            (f") de altimetría satelital DUACS, las cuales excluyen la marea astronómica y representan la variabilidad submareal, estacional e interanual (sin incluir marea de tormenta horaria ni sobreelevación por oleaje). En el periodo analizado ({_fmt(sl['duration_years'], 1)} años), el nivel del mar exhibe un rango robusto (P99 – P1) de {_fmt(sl['range_p99_p1_m'], 3)} m, con una anomalía máxima de {_fmt(sl['max_val_m'], 3)} m ({sl['max_date']}) y mínima de {_fmt(sl['min_val_m'], 3)} m ({sl['min_date']}).", ""),
        ])
        _add_body_paragraph(doc, [
            (f"Mediante el modelo armónico desestacionalizado con corrección de grados de libertad efectivos por autocorrelación (r1 = {_fmt(sl['r1_autocorr'], 2)}, Neff = {_fmt(sl['n_eff'], 1)} meses), se estima una tasa lineal de ", ""),
            (f"{_fmt(sl['trend_mm_yr'], 2)} ± {_fmt(sl['trend_ci95_mm_yr'], 2)} mm/año", "b"),
            (f" (IC 95%, {sig_txt}), mostrada en la Figura 15. Como verificación robusta frente a valores atípicos, el estimador no paramétrico de Theil–Sen sobre medias mensuales desestacionalizadas arroja {_fmt(sl['theil_sen_mm_yr'], 2)} mm/año (IC 95%: [{_fmt(sl['theil_sen_ci95_low_mm_yr'], 2)}, {_fmt(sl['theil_sen_ci95_high_mm_yr'], 2)}] mm/año).", ""),
        ])
    elif loc.code == "en":
        _add_body_paragraph(doc, [
            ("The sea-level analysis was performed on daily sea-level anomalies (", ""),
            ("sla", "code"),
            (f") from DUACS satellite altimetry, which exclude astronomical tides and represent subtidal, seasonal, and interannual variability (excluding hourly storm surge and wave setup). Over the analyzed period ({_fmt(sl['duration_years'], 1)} years), sea level exhibits a robust range (P99 – P1) of {_fmt(sl['range_p99_p1_m'], 3)} m, with a maximum anomaly of {_fmt(sl['max_val_m'], 3)} m ({sl['max_date']}) and a minimum of {_fmt(sl['min_val_m'], 3)} m ({sl['min_date']}).", ""),
        ])
        _add_body_paragraph(doc, [
            (f"Using the deseasonalized harmonic model with autocorrelation-adjusted effective degrees of freedom (r1 = {_fmt(sl['r1_autocorr'], 2)}, Neff = {_fmt(sl['n_eff'], 1)} months), a linear rate of ", ""),
            (f"{_fmt(sl['trend_mm_yr'], 2)} ± {_fmt(sl['trend_ci95_mm_yr'], 2)} mm/yr", "b"),
            (f" is estimated (95% CI, {sig_txt}), shown in Figure 15. As a robust check against outliers, the non-parametric Theil–Sen estimator applied to deseasonalized monthly means yields {_fmt(sl['theil_sen_mm_yr'], 2)} mm/yr (95% CI: [{_fmt(sl['theil_sen_ci95_low_mm_yr'], 2)}, {_fmt(sl['theil_sen_ci95_high_mm_yr'], 2)}] mm/yr).", ""),
        ])
    else:
        _add_body_paragraph(doc, [
            ("L'analyse du niveau marin a été réalisée sur les anomalies journalières de hauteur de surface libre (", ""),
            ("sla", "code"),
            (f") issues de l'altimétrie satellitaire DUACS, qui excluent la marée astronomique et représentent la variabilité subtidale, saisonnière et interannuelle (sans inclure la surcote horaire de tempête ni la surélévation due à la houle). Sur la période analysée ({_fmt(sl['duration_years'], 1)} ans), le niveau marin présente une amplitude robuste (P99 – P1) de {_fmt(sl['range_p99_p1_m'], 3)} m, avec une anomalie maximale de {_fmt(sl['max_val_m'], 3)} m ({sl['max_date']}) et minimale de {_fmt(sl['min_val_m'], 3)} m ({sl['min_date']}).", ""),
        ])
        _add_body_paragraph(doc, [
            (f"À l'aide du modèle harmonique désaisonnalisé avec correction des degrés de liberté effectifs pour l'autocorrélation (r1 = {_fmt(sl['r1_autocorr'], 2)}, Neff = {_fmt(sl['n_eff'], 1)} mois), on estime un taux linéaire de ", ""),
            (f"{_fmt(sl['trend_mm_yr'], 2)} ± {_fmt(sl['trend_ci95_mm_yr'], 2)} mm/an", "b"),
            (f" (IC 95%, {sig_txt}), illustré à la Figure 15. À titre de vérification robuste face aux valeurs atypiques, l'estimateur non paramétrique de Theil–Sen sur les moyennes mensuelles désaisonnalisées donne {_fmt(sl['theil_sen_mm_yr'], 2)} mm/an (IC 95% : [{_fmt(sl['theil_sen_ci95_low_mm_yr'], 2)}, {_fmt(sl['theil_sen_ci95_high_mm_yr'], 2)}] mm/an).", ""),
        ])

    if not sl["is_long_term"]:
        _add_body_paragraph(doc, [
            (f"{t_rep['short_series_note_title']} ", "i"),
            (t_rep["short_series_note_body"], ""),
        ])

    if loc.code == "es":
        _add_body_paragraph(doc, [
            (f"La descomposición de varianza indica que la tendencia lineal explica el {_fmt(sl['variance_pct']['trend'], 1)}% de la variabilidad total, el ciclo estacional el {_fmt(sl['variance_pct']['seasonal'], 1)}% y las fluctuaciones residuales de mesoescala el {_fmt(sl['variance_pct']['residual'], 1)}%. En el ciclo estacional mensual (Figura 16, amplitud media de {_fmt(sl['seasonal_amplitude_m'], 3)} m), los niveles medios más altos se presentan en ", ""),
            (pk_m, "b"), (" y los más bajos en ", ""), (tr_m, "b"), (".", ""),
        ])
    elif loc.code == "en":
        _add_body_paragraph(doc, [
            (f"Variance decomposition indicates that the linear trend explains {_fmt(sl['variance_pct']['trend'], 1)}% of total variability, the seasonal cycle {_fmt(sl['variance_pct']['seasonal'], 1)}%, and mesoscale residual fluctuations {_fmt(sl['variance_pct']['residual'], 1)}%. In the monthly seasonal cycle (Figure 16, mean amplitude of {_fmt(sl['seasonal_amplitude_m'], 3)} m), the highest mean levels occur in ", ""),
            (pk_m, "b"), (" and the lowest in ", ""), (tr_m, "b"), (".", ""),
        ])
    else:
        _add_body_paragraph(doc, [
            (f"La décomposition de variance indique que la tendance linéaire explique {_fmt(sl['variance_pct']['trend'], 1)}% de la variabilité totale, le cycle saisonnier {_fmt(sl['variance_pct']['seasonal'], 1)}% et les fluctuations résiduelles de méso-échelle {_fmt(sl['variance_pct']['residual'], 1)}%. Au cours du cycle saisonnier mensuel (Figure 16, amplitude moyenne de {_fmt(sl['seasonal_amplitude_m'], 3)} m), les niveaux moyens les plus élevés surviennent en ", ""),
            (pk_m, "b"), (" et les plus bas en ", ""), (tr_m, "b"), (".", ""),
        ])

    _add_figure(doc, fig_file("nivel_mar_serie"), 15, t_rep["fig_sl_series_caption"], loc, width_cm=16.0)
    _add_figure(doc, fig_file("nivel_mar_estacional"), 16, t_rep["fig_sl_seasonal_caption"], loc, width_cm=15.0)

    # --- SECCIÓN 6: Resumen consolidado de valores extremos ---
    _add_section_heading(doc, t_rep["sec_extremes"], numbered="6", page_break=False)

    if loc.code == "es":
        _add_body_paragraph(doc, [
            ("La Tabla 6 resume los niveles extremos estimados mediante el método POT-GPD para el viento, el oleaje y las corrientes superficiales en los distintos periodos de retorno evaluados.", ""),
        ])
    elif loc.code == "en":
        _add_body_paragraph(doc, [
            ("Table 6 summarizes the extreme return levels estimated via the POT-GPD method for wind, waves, and surface currents across the evaluated return periods.", ""),
        ])
    else:
        _add_body_paragraph(doc, [
            ("Le Tableau 6 résume les niveaux extrêmes estimés par la méthode POT-GPD pour le vent, la houle et les courants de surface aux différentes périodes de retour évaluées.", ""),
        ])

    pr_csv = _find_csv(csv_dir, ("return_periods", "periodos_retorno"))
    if pr_csv is not None:
        _add_simple_table(
            doc, pd.read_csv(pr_csv, index_col=0), 6,
            t_tab["return_periods_caption"],
            _RP_INDEX_HEADER.get(loc.code, "RP (years)"),
            loc, decimals=2,
        )


def _add_attribution_and_references(doc: Document, loc: Locale) -> None:
    t_rep = loc.section("report")

    # Atribución y descargo de responsabilidad
    _add_section_heading(doc, t_rep["sec_attribution"], numbered=None, page_break=True)
    _add_body_paragraph(doc, [(t_rep["cmems_attribution_block"], "")])

    p_hdr = doc.add_paragraph()
    p_hdr.paragraph_format.space_after = Pt(3)
    p_hdr.add_run(t_rep["cmems_products_heading"]).bold = True

    products = [
        ("Global Ocean Hourly Reprocessed Sea Surface Wind and Stress (L4)", "WIND_GLO_PHY_L4_MY_012_006", "https://doi.org/10.48670/moi-00185"),
        ("Global Ocean Waves Reanalysis (WAVERYS)", "GLOBAL_MULTIYEAR_WAV_001_032", "https://doi.org/10.48670/moi-00022"),
        ("Global Ocean Physics Reanalysis (GLORYS12V1)", "GLOBAL_MULTIYEAR_PHY_001_030", "https://doi.org/10.48670/moi-00021"),
        ("Global Ocean Gridded L4 Sea Surface Heights (DUACS)", "SEALEVEL_GLO_PHY_L4_MY_008_047", "https://doi.org/10.48670/moi-00148"),
    ]
    for title, pid, doi in products:
        pb = doc.add_paragraph(style="List Bullet")
        pb.paragraph_format.space_after = Pt(2)
        r_t = pb.add_run(title)
        r_t.italic = True
        r_t.font.size = Pt(9.5)
        pb.add_run(" (").font.size = Pt(9.5)
        r_id = pb.add_run(pid)
        r_id.font.name = "Consolas"
        r_id.font.size = Pt(9.0)
        pb.add_run(f") — {doi}").font.size = Pt(9.5)

    p_lic = doc.add_paragraph()
    p_lic.paragraph_format.space_before = Pt(4)
    p_lic.paragraph_format.space_after = Pt(8)
    rl = p_lic.add_run(f"{t_rep['licence_label']} ")
    rl.bold = True
    rl.font.size = Pt(9.5)
    p_lic.add_run("https://marine.copernicus.eu/user-corner/service-commitments-and-licence").font.size = Pt(9.5)

    _add_callout_box(doc, t_rep["disclaimer_heading"], t_rep["disclaimer_scope"])

    # Referencias
    _add_section_heading(doc, t_rep["sec_references"], numbered=None, page_break=False)

    references = [
        ("Coles, S. (2001). ", "An Introduction to Statistical Modeling of Extreme Values", ". Springer Series in Statistics, Springer-Verlag London. https://doi.org/10.1007/978-1-4471-3675-0"),
        ("E.U. Copernicus Marine Service Information (CMEMS). ", "Global Ocean Hourly Reprocessed Sea Surface Wind and Stress from Scatterometer and Model", " (WIND_GLO_PHY_L4_MY_012_006). Marine Data Store (MDS). https://doi.org/10.48670/moi-00185"),
        ("E.U. Copernicus Marine Service Information (CMEMS). ", "Global Ocean Gridded L4 Sea Surface Heights and Derived Variables Reprocessed 1993 Ongoing", " (SEALEVEL_GLO_PHY_L4_MY_008_047). Marine Data Store (MDS). https://doi.org/10.48670/moi-00148"),
        ("Hersbach, H., Bell, B., Berrisford, P., Hirahara, S., Horányi, A., Muñoz-Sabater, J., Nicolas, J., Peubey, C., Radu, R., Schepers, D., Simmons, A., Soci, C., Abdalla, S., Abellan, X., Balsamo, G., Bechtold, P., Biavati, G., Bidlot, J., Bonavita, M., De Chiara, G., Dahlgren, P., Dee, D., Diamantakis, M., Dragani, R., Flemming, J., Forbes, R., Fuentes, M., Geer, A., Haimberger, L., Healy, S., Hogan, R. J., Hólm, E., Janisková, M., Keeley, S., Laloyaux, P., Lopez, P., Lupu, C., Radnoti, G., de Rosnay, P., Rozum, I., Vamborg, F., Villaume, S., and Thépaut, J.-N. (2020). The ERA5 global reanalysis. ", "Quarterly Journal of the Royal Meteorological Society", ", 146(730):1999–2049. https://doi.org/10.1002/qj.3803"),
        ("Law-Chune, S., Aouf, L., Dalphinet, A., Levier, B., Drillet, Y., and Drevillon, M. (2021). WAVERYS: a CMEMS global wave reanalysis during the altimetry period. ", "Ocean Dynamics", ", 71(3):357–378. https://doi.org/10.1007/s10236-020-01433-w (CMEMS GLOBAL_MULTIYEAR_WAV_001_032, https://doi.org/10.48670/moi-00022)."),
        ("Lellouche, J.-M., Le Galloudec, O., Greiner, E., Garric, G., Regnier, C., Drevillon, M., Bourdalle-Badie, R., Bricaud, C., Drillet, Y., and Le Traon, P.-Y. (2018). The Copernicus Marine Environment Monitoring Service global ocean 1/12° physical reanalysis GLORYS12V1: description and quality assessment. ", "American Geophysical Union, Ocean Sciences Meeting", ", 2046, OM14B–2046 (CMEMS GLOBAL_MULTIYEAR_PHY_001_030, https://doi.org/10.48670/moi-00021)."),
        ("Taburet, G., Sanchez-Roman, A., Ballarotta, M., Pujol, M.-I., Legeais, J.-F., Fournier, F., Faugere, Y., and Dibarboure, G. (2019). DUACS DT2018: 25 years of reprocessed sea level altimetry products. ", "Ocean Science", ", 15(5):1207–1224. https://doi.org/10.5194/os-15-1207-2019"),
    ]
    for pre, ital, post in references:
        pr = doc.add_paragraph()
        pr.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        pr.paragraph_format.left_indent = Cm(0.8)
        pr.paragraph_format.first_line_indent = Cm(-0.8)
        pr.paragraph_format.space_after = Pt(4)
        for txt, is_i in ((pre, False), (ital, True), (post, False)):
            r = pr.add_run(txt)
            r.italic = is_i
            r.font.size = Pt(9.0)


# ============================================================
# Punto de entrada público
# ============================================================

def build_docx_report(
    summary_path: str | Path,
    templates_dir: str | Path = "templates",
    lang: str | None = None,
    config_dir: str | Path = "config",
    register_db: bool = True,
) -> Path:
    """Construye el informe editable en Word (.docx) a partir de summary.json."""
    summary_path = Path(summary_path)
    site_out_dir = summary_path.parent
    report_dir = site_out_dir / "report"
    report_dir.mkdir(parents=True, exist_ok=True)

    with summary_path.open("r", encoding="utf-8") as f:
        summary = json.load(f)

    meta = summary.get("metadata", {})
    lang_code = (lang or meta.get("language", "es")).strip().lower()
    loc = load_locale(lang_code, config_dir=config_dir)

    report_id = meta.get("report_id") or generate_report_id(
        site_name=meta.get("site_name", "site"),
        target_lat=float(meta.get("target_lat", 0.0)),
        target_lon=float(meta.get("target_lon", 0.0)),
        start_date=str(meta.get("requested_start", "")),
        end_date=str(meta.get("requested_end", "")),
        lang=loc.code,
    )
    engine_version = meta.get("engine_version") or get_engine_version()

    doc = Document()
    _configure_document(doc)
    _configure_headers_footers(
        doc=doc,
        site_name=meta["site_name"],
        report_title=loc.t("report.title"),
        cmems_credit=loc.t("plots.cmems_credit"),
        report_id=report_id,
        page_label=loc.t("report.page_label"),
    )

    logo_file = Path(templates_dir) / "assets" / "climareport_logo.png"
    _add_title_page(doc, summary, loc, report_id, engine_version, logo_file if logo_file.exists() else None)
    _build_sections_body(doc, summary, site_out_dir, loc)
    _add_attribution_and_references(doc, loc)

    site_slug = slugify_site(meta["site_name"])
    prefix = _REPORT_PREFIX.get(loc.code, "report")
    docx_path = report_dir / f"{prefix}_{site_slug}_{loc.code}.docx"
    doc.save(str(docx_path))
    logger.info("Documento Word (%s) generado correctamente: %s", loc.code, docx_path.resolve())

    if register_db:
        upsert_report_record(
            report_id=report_id,
            site_name=meta.get("site_name", site_slug),
            site_slug=site_out_dir.parent.name,
            lang=loc.code,
            target_lat=float(meta.get("target_lat", 0.0)),
            target_lon=float(meta.get("target_lon", 0.0)),
            start_date=str(meta.get("requested_start", "")),
            end_date=str(meta.get("requested_end", "")),
            engine_version=engine_version,
            summary_path=summary_path,
            docx_path=docx_path,
        )

    return docx_path