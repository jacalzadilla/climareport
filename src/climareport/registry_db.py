"""Registro persistente en SQLite para folios, idiomas y rutas de reportes generados."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any

DEFAULT_REGISTRY_DB = Path("data/reports_registry.sqlite")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS generated_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id TEXT NOT NULL UNIQUE,
    site_name TEXT NOT NULL,
    site_slug TEXT NOT NULL,
    lang TEXT NOT NULL,
    target_lat REAL NOT NULL,
    target_lon REAL NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    summary_path TEXT,
    tex_path TEXT,
    pdf_path TEXT,
    docx_path TEXT,
    excel_path TEXT,
    created_at_utc TEXT NOT NULL,
    updated_at_utc TEXT NOT NULL,
    extra_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_reports_site_lang ON generated_reports (site_slug, lang);
CREATE INDEX IF NOT EXISTS idx_reports_created ON generated_reports (created_at_utc);
"""


def _connect(db_path: str | Path = DEFAULT_REGISTRY_DB) -> sqlite3.Connection:
    p = Path(db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_registry_db(db_path: str | Path = DEFAULT_REGISTRY_DB) -> Path:
    """Crea la base de datos SQLite y aplica migraciones no destructivas si es necesario."""
    p = Path(db_path)
    with _connect(p) as conn:
        conn.executescript(SCHEMA_SQL)
        existing_cols = {
            row["name"] for row in conn.execute("PRAGMA table_info(generated_reports);").fetchall()
        }
        if "docx_path" not in existing_cols:
            conn.execute("ALTER TABLE generated_reports ADD COLUMN docx_path TEXT;")
        conn.commit()
    return p


def _norm_path(val: str | Path | None) -> str | None:
    if val is None:
        return None
    return Path(val).as_posix()


def upsert_report_record(
    *,
    report_id: str,
    site_name: str,
    site_slug: str,
    lang: str,
    target_lat: float,
    target_lon: float,
    start_date: str,
    end_date: str,
    engine_version: str = "0.1.0",
    summary_path: str | Path | None = None,
    tex_path: str | Path | None = None,
    pdf_path: str | Path | None = None,
    docx_path: str | Path | None = None,
    excel_path: str | Path | None = None,
    extra: dict[str, Any] | None = None,
    db_path: str | Path = DEFAULT_REGISTRY_DB,
) -> int:
    """Inserta o actualiza un registro de reporte identificado por su folio único (report_id)."""
    init_registry_db(db_path)
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    extra_str = json.dumps(extra, ensure_ascii=False) if extra is not None else None

    sql = """
    INSERT INTO generated_reports (
        report_id, site_name, site_slug, lang,
        target_lat, target_lon, start_date, end_date,
        engine_version, summary_path, tex_path, pdf_path, docx_path, excel_path,
        created_at_utc, updated_at_utc, extra_json
    )
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(report_id) DO UPDATE SET
        site_name = excluded.site_name,
        site_slug = excluded.site_slug,
        lang = excluded.lang,
        target_lat = excluded.target_lat,
        target_lon = excluded.target_lon,
        start_date = excluded.start_date,
        end_date = excluded.end_date,
        engine_version = excluded.engine_version,
        summary_path = COALESCE(excluded.summary_path, generated_reports.summary_path),
        tex_path = COALESCE(excluded.tex_path, generated_reports.tex_path),
        pdf_path = COALESCE(excluded.pdf_path, generated_reports.pdf_path),
        docx_path = COALESCE(excluded.docx_path, generated_reports.docx_path),
        excel_path = COALESCE(excluded.excel_path, generated_reports.excel_path),
        updated_at_utc = excluded.updated_at_utc,
        extra_json = COALESCE(excluded.extra_json, generated_reports.extra_json);
    """

    params = (
        report_id,
        site_name,
        site_slug,
        lang.lower(),
        float(target_lat),
        float(target_lon),
        str(start_date),
        str(end_date),
        str(engine_version),
        _norm_path(summary_path),
        _norm_path(tex_path),
        _norm_path(pdf_path),
        _norm_path(docx_path),
        _norm_path(excel_path),
        now_iso,
        now_iso,
        extra_str,
    )

    with _connect(db_path) as conn:
        conn.execute(sql, params)
        conn.commit()
        cur = conn.execute(
            "SELECT id FROM generated_reports WHERE report_id = ?;",
            (report_id,),
        )
        row = cur.fetchone()
        return int(row["id"]) if row else -1


def get_report_by_id(
    report_id: str,
    db_path: str | Path = DEFAULT_REGISTRY_DB,
) -> dict[str, Any] | None:
    """Busca un reporte por su folio exacto."""
    init_registry_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute(
            "SELECT * FROM generated_reports WHERE report_id = ?;",
            (report_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def list_reports(
    *,
    site_slug: str | None = None,
    lang: str | None = None,
    limit: int = 100,
    db_path: str | Path = DEFAULT_REGISTRY_DB,
) -> list[dict[str, Any]]:
    """Lista reportes registrados filtrando opcionalmente por sitio o idioma."""
    init_registry_db(db_path)
    clauses: list[str] = []
    params: list[Any] = []

    if site_slug:
        clauses.append("site_slug = ?")
        params.append(site_slug)
    if lang:
        clauses.append("lang = ?")
        params.append(lang.lower())

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
    SELECT * FROM generated_reports
    {where_sql}
    ORDER BY id DESC
    LIMIT ?;
    """
    params.append(int(limit))

    with _connect(db_path) as conn:
        cur = conn.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]