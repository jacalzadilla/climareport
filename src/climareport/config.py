"""Carga y validación de archivos de configuración YAML."""

from pathlib import Path
import yaml


def load_yaml(path: str | Path) -> dict:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"No se encontró el archivo de configuración: {path.resolve()}")
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_datasets_config(config_dir: str | Path = "config") -> dict:
    return load_yaml(Path(config_dir) / "datasets.yaml")


def load_settings_config(config_dir: str | Path = "config") -> dict:
    return load_yaml(Path(config_dir) / "settings.yaml")