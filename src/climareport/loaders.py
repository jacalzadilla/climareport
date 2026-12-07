"""Lectura de NetCDF, búsqueda de nodo marino válido y batimetría."""
"""Lectura de archivos NetCDF, búsqueda de nodo marino válido y estandarización."""

from dataclasses import dataclass
import logging
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

logger = logging.getLogger(__name__)


@dataclass
class LoadedDataset:
    """Contenedor estándar que entrega loaders.py al módulo de análisis."""

    category: str
    df: pd.DataFrame
    target_lat: float
    target_lon: float
    extracted_lat: float
    extracted_lon: float
    distance_km: float
    source_files: list[str]


def haversine_km(lat1: float, lon1: float, lat2: np.ndarray, lon2: np.ndarray) -> np.ndarray:
    """Calcula la distancia geodésica (km) entre un punto y un arreglo de coordenadas."""
    earth_radius_km = 6371.0
    lat1_r, lon1_r = np.radians(lat1), np.radians(lon1)
    lat2_r, lon2_r = np.radians(lat2), np.radians(lon2)

    dlat = lat2_r - lat1_r
    dlon = lon2_r - lon1_r
    a = np.sin(dlat / 2.0) ** 2 + np.cos(lat1_r) * np.cos(lat2_r) * np.sin(dlon / 2.0) ** 2
    return 2.0 * earth_radius_km * np.arcsin(np.sqrt(a))


def _detect_lat_lon_names(ds: xr.Dataset) -> tuple[str, str]:
    """Identifica si el NetCDF usa 'latitude'/'longitude' o 'lat'/'lon'."""
    lat_name = "latitude" if "latitude" in ds.coords else "lat"
    lon_name = "longitude" if "longitude" in ds.coords else "lon"
    if lat_name not in ds.coords or lon_name not in ds.coords:
        raise KeyError(f"No se encontraron coordenadas de lat/lon en {list(ds.coords)}")
    return lat_name, lon_name


def extract_nearest_valid_series(
    nc_path: Path,
    check_var: str,
    target_lat: float,
    target_lon: float,
) -> tuple[pd.DataFrame, float, float, float]:
    """Abre un NetCDF y extrae la serie del nodo oceánico válido (no NaN) más cercano."""
    with xr.open_dataset(nc_path) as ds:
        # Si existe dimensión vertical (ej. GLORYS), selecciona la capa superficial
        if "depth" in ds.dims:
            ds = ds.isel(depth=0, drop=True)

        lat_name, lon_name = _detect_lat_lon_names(ds)

        # Máscara 2D de celdas con al menos un registro válido en el tiempo
        valid_mask = (
            ds[check_var]
            .notnull()
            .any(dim="time")
            .transpose(lat_name, lon_name)
            .values
        )

        if not np.any(valid_mask):
            raise ValueError(
                f"Todos los nodos están en tierra (NaN) para '{check_var}' en {nc_path.name}. "
                "Aumenta bbox_margin_deg en config/datasets.yaml."
            )

        lats = ds[lat_name].values
        lons = ds[lon_name].values
        lon_grid, lat_grid = np.meshgrid(lons, lats)

        valid_lats = lat_grid[valid_mask]
        valid_lons = lon_grid[valid_mask]

        dists = haversine_km(target_lat, target_lon, valid_lats, valid_lons)
        best_idx = int(np.argmin(dists))

        best_lat = float(valid_lats[best_idx])
        best_lon = float(valid_lons[best_idx])
        best_dist = float(dists[best_idx])

        df = (
            ds.sel({lat_name: best_lat, lon_name: best_lon}, method="nearest")
            .to_dataframe()
            .reset_index()
        )

    df["time"] = pd.to_datetime(df["time"])
    return df, best_lat, best_lon, best_dist


def _merge_segments(
    nc_paths: list[Path],
    check_var: str,
    target_lat: float,
    target_lon: float,
) -> tuple[pd.DataFrame, float, float, float]:
    """Extrae y concatena uno o varios segmentos temporales ordenados y sin duplicados."""
    if not nc_paths:
        raise ValueError("La lista de archivos NetCDF está vacía.")

    dfs = []
    last_coords = (0.0, 0.0, 0.0)
    for path in nc_paths:
        df_seg, ex_lat, ex_lon, dist_km = extract_nearest_valid_series(
            nc_path=Path(path),
            check_var=check_var,
            target_lat=target_lat,
            target_lon=target_lon,
        )
        dfs.append(df_seg)
        # Conserva la coordenada del segmento más reciente (ej. viento 0.125°)
        last_coords = (ex_lat, ex_lon, dist_km)

    df = pd.concat(dfs, ignore_index=True)
    df = df.sort_values("time").drop_duplicates(subset="time", keep="last").reset_index(drop=True)
    return df, *last_coords


def load_wave(nc_paths: list[Path], target_lat: float, target_lon: float) -> LoadedDataset:
    df, ex_lat, ex_lon, dist_km = _merge_segments(nc_paths, "VHM0", target_lat, target_lon)
    df = (
        df[["time", "VHM0", "VTPK", "VMDR"]]
        .rename(columns={"VHM0": "hs", "VTPK": "tp", "VMDR": "dp"})
        .dropna()
        .reset_index(drop=True)
    )
    return LoadedDataset(
        category="wave",
        df=df,
        target_lat=target_lat,
        target_lon=target_lon,
        extracted_lat=ex_lat,
        extracted_lon=ex_lon,
        distance_km=dist_km,
        source_files=[Path(p).name for p in nc_paths],
    )


def load_wind(nc_paths: list[Path], target_lat: float, target_lon: float) -> LoadedDataset:
    df, ex_lat, ex_lon, dist_km = _merge_segments(nc_paths, "eastward_wind", target_lat, target_lon)
    df = df.dropna(subset=["eastward_wind", "northward_wind"]).reset_index(drop=True)

    u = df["eastward_wind"].values
    v = df["northward_wind"].values
    out_df = pd.DataFrame(
        {
            "time": df["time"],
            "speed": np.hypot(u, v),
            # Convención meteorológica: dirección DESDE DONDE sopla el viento
            "direction": (np.degrees(np.arctan2(-u, -v))) % 360.0,
        }
    )
    return LoadedDataset(
        category="wind",
        df=out_df,
        target_lat=target_lat,
        target_lon=target_lon,
        extracted_lat=ex_lat,
        extracted_lon=ex_lon,
        distance_km=dist_km,
        source_files=[Path(p).name for p in nc_paths],
    )


def load_current(nc_paths: list[Path], target_lat: float, target_lon: float) -> LoadedDataset:
    df, ex_lat, ex_lon, dist_km = _merge_segments(nc_paths, "uo", target_lat, target_lon)
    df = df.dropna(subset=["uo", "vo"]).reset_index(drop=True)

    u = df["uo"].values
    v = df["vo"].values
    out_df = pd.DataFrame(
        {
            "time": df["time"],
            "speed": np.hypot(u, v),
            # Convención oceanográfica: dirección HACIA DONDE fluye la corriente
            "direction": (np.degrees(np.arctan2(u, v))) % 360.0,
        }
    )
    return LoadedDataset(
        category="current",
        df=out_df,
        target_lat=target_lat,
        target_lon=target_lon,
        extracted_lat=ex_lat,
        extracted_lon=ex_lon,
        distance_km=dist_km,
        source_files=[Path(p).name for p in nc_paths],
    )


def load_sea_level(nc_paths: list[Path], target_lat: float, target_lon: float) -> LoadedDataset:
    # Detecta automáticamente si el archivo usa altimetría ('sla') o modelo ('zos')
    with xr.open_dataset(nc_paths[0]) as ds_probe:
        var_name = "sla" if "sla" in ds_probe.data_vars else "zos"

    df, ex_lat, ex_lon, dist_km = _merge_segments(nc_paths, var_name, target_lat, target_lon)
    df = (
        df[["time", var_name]]
        .rename(columns={var_name: "swl"})
        .dropna()
        .reset_index(drop=True)
    )
    return LoadedDataset(
        category="sea_level",
        df=df,
        target_lat=target_lat,
        target_lon=target_lon,
        extracted_lat=ex_lat,
        extracted_lon=ex_lon,
        distance_km=dist_km,
        source_files=[Path(p).name for p in nc_paths],
    )


def load_site_datasets(
    downloaded_files: dict[str, list[Path]],
    target_lat: float,
    target_lon: float,
) -> dict[str, LoadedDataset]:
    """Carga todas las categorías descargadas y devuelve un diccionario de LoadedDataset."""
    dispatch = {
        "wave": load_wave,
        "wind": load_wind,
        "current": load_current,
        "sea_level": load_sea_level,
    }
    loaded: dict[str, LoadedDataset] = {}
    for cat, paths in downloaded_files.items():
        if not paths or cat not in dispatch:
            continue
        logger.info("Cargando '%s' (%d archivo(s))...", cat, len(paths))
        loaded[cat] = dispatch[cat](paths, target_lat, target_lon)
    return loaded