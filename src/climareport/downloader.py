"""Descarga de subconjuntos NetCDF desde CMEMS con caché local."""
"""Descarga de subconjuntos NetCDF desde CMEMS con caché local."""

from datetime import datetime
import logging
from pathlib import Path
import re

import copernicusmarine
from dotenv import load_dotenv

logger = logging.getLogger(__name__)


def slugify_site(site_name: str) -> str:
    """Convierte 'Puerto Progreso' -> 'puerto_progreso'."""
    clean = re.sub(r"[^\w\s-]", "", site_name.strip().lower())
    return re.sub(r"[-\s]+", "_", clean)


def build_bbox(lat: float, lon: float, margin_deg: float) -> dict[str, float]:
    """Calcula el recorte espacial alrededor de (lat, lon) validando límites geográficos."""
    if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        raise ValueError(f"Coordenadas fuera de rango: lat={lat}, lon={lon}")
    return {
        "minimum_longitude": max(-180.0, lon - margin_deg),
        "maximum_longitude": min(180.0, lon + margin_deg),
        "minimum_latitude": max(-90.0, lat - margin_deg),
        "maximum_latitude": min(90.0, lat + margin_deg),
    }


def clip_date_range(
    req_start: str,
    req_end: str,
    seg_start: str | None,
    seg_end: str | None,
) -> tuple[str, str] | None:
    """Interseca el rango pedido por el usuario con los límites del segmento."""
    s = datetime.fromisoformat(req_start)
    e = datetime.fromisoformat(req_end)
    if seg_start:
        s = max(s, datetime.fromisoformat(seg_start))
    if seg_end:
        e = min(e, datetime.fromisoformat(seg_end))
    if s > e:
        return None
    return s.isoformat(timespec="seconds"), e.isoformat(timespec="seconds")


def build_subset_kwargs(
    category: str,
    segment: dict,
    defaults: dict,
    bbox: dict[str, float],
    start_dt: str,
    end_dt: str,
    out_dir: Path,
) -> tuple[Path, dict]:
    """Arma el diccionario de argumentos listo para copernicusmarine.subset(**kwargs)."""
    start_tag = start_dt[:10].replace("-", "")
    end_tag = end_dt[:10].replace("-", "")
    filename = f"{category}_{segment['name']}_{start_tag}_{end_tag}.nc"
    target_path = out_dir / filename

    # Copia defaults excluyendo bbox_margin_deg (no es argumento de copernicusmarine)
    kwargs = {k: v for k, v in defaults.items() if k != "bbox_margin_deg"}

    kwargs.update(
        {
            "dataset_id": segment["dataset_id"],
            "variables": segment["variables"],
            "start_datetime": start_dt,
            "end_datetime": end_dt,
            "output_filename": filename,
            "output_directory": str(out_dir),
            **bbox,
        }
    )

    if segment.get("dataset_version"):
        kwargs["dataset_version"] = str(segment["dataset_version"])

    # Inyecta parámetros específicos del dataset (ej. minimum_depth / maximum_depth)
    if segment.get("extra_params"):
        kwargs.update(segment["extra_params"])

    return target_path, kwargs


def download_site_datasets(
    site_name: str,
    lat: float,
    lon: float,
    start_date: str,
    end_date: str,
    datasets_cfg: dict,
    raw_root: str | Path = "data/raw",
    overwrite: bool = False,
    categories: list[str] | None = None,
    dry_run: bool = False,
) -> dict[str, list[Path]]:
    """Descarga todos los datasets configurados para un sitio y devuelve sus rutas."""
    load_dotenv()

    defaults = datasets_cfg["subset_defaults"]
    bbox = build_bbox(lat, lon, defaults["bbox_margin_deg"])
    site_dir = Path(raw_root) / slugify_site(site_name)
    site_dir.mkdir(parents=True, exist_ok=True)

    # Normaliza fechas si vienen solo como YYYY-MM-DD
    req_start = f"{start_date}T00:00:00" if len(start_date) == 10 else start_date
    req_end = f"{end_date}T23:59:59" if len(end_date) == 10 else end_date

    selected = categories or list(datasets_cfg["datasets"].keys())
    downloaded: dict[str, list[Path]] = {}

    for cat in selected:
        cat_files: list[Path] = []
        for seg in datasets_cfg["datasets"][cat]["segments"]:
            clipped = clip_date_range(
                req_start, req_end, seg.get("start_limit"), seg.get("end_limit")
            )
            if clipped is None:
                logger.info("Saltando %s/%s (fuera del rango solicitado)", cat, seg["name"])
                continue

            eff_start, eff_end = clipped
            target_path, kwargs = build_subset_kwargs(
                category=cat,
                segment=seg,
                defaults=defaults,
                bbox=bbox,
                start_dt=eff_start,
                end_dt=eff_end,
                out_dir=site_dir,
            )

            if dry_run:
                logger.info("[DRY RUN] %s -> %s", target_path.name, kwargs)
                cat_files.append(target_path)
                continue

            if target_path.exists() and not overwrite:
                logger.info("Usando caché local: %s", target_path.name)
                cat_files.append(target_path)
                continue

            logger.info("Descargando %s (%s -> %s)...", seg["dataset_id"], eff_start, eff_end)
            copernicusmarine.subset(**kwargs)
            cat_files.append(target_path)

        downloaded[cat] = cat_files

    return downloaded