"""Soporte de internacionalización (es, en, fr) para climareport."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

SUPPORTED_LANGS: tuple[str, ...] = ("es", "en", "fr")


@dataclass(frozen=True)
class Locale:
    """Contenedor inmutable de traducciones y convenciones por idioma."""

    code: str
    data: dict[str, Any]

    def t(self, dotted_key: str, **kwargs: Any) -> str:
        """Resuelve una clave jerárquica separada por puntos (ej. 'plots.date')."""
        node: Any = self.data
        for part in dotted_key.split("."):
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                raise KeyError(
                    f"Clave de localización faltante '{dotted_key}' para idioma '{self.code}'."
                )
        text = str(node)
        return text.format(**kwargs) if kwargs else text

    def section(self, dotted_key: str) -> dict[str, Any]:
        """Devuelve un subdiccionario completo de traducciones (útil para Jinja2)."""
        node: Any = self.data
        for part in dotted_key.split("."):
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                raise KeyError(
                    f"Sección de localización faltante '{dotted_key}' para idioma '{self.code}'."
                )
        if not isinstance(node, dict):
            raise TypeError(f"La clave '{dotted_key}' no corresponde a una sección tipo dict.")
        return node

    @property
    def babel_options(self) -> str:
        return self.t("latex.babel_options")

    @property
    def compass_16(self) -> list[str]:
        return list(self.data["compass_16"])

    @property
    def months_full(self) -> list[str]:
        return list(self.data["months_full"])

    @property
    def months_abbr(self) -> list[str]:
        return list(self.data["months_abbr"])

    @property
    def months_initial(self) -> list[str]:
        return list(self.data["months_initial"])

    @property
    def seasons(self) -> list[str]:
        return list(self.data["seasons"])

    def month_name(self, month_number: int) -> str:
        """Devuelve el nombre completo del mes (1=enero .. 12=diciembre)."""
        if not 1 <= month_number <= 12:
            raise ValueError(f"Número de mes inválido: {month_number}")
        return self.months_full[month_number - 1]

    def dist_name(self, canonical_name: str) -> str:
        """Traduce el nombre canónico de una distribución ('Weibull', 'Log-Normal', etc.)."""
        dists = self.data.get("distributions", {})
        return str(dists.get(canonical_name, canonical_name))

    def format_coords(self, lat: float, lon: float, decimals: int = 3) -> str:
        """Formatea latitud/longitud con hemisferio localizado (ej. '21.290° N, 89.660° O')."""
        ns = self.t("latex.hemisphere_n") if lat >= 0 else self.t("latex.hemisphere_s")
        ew = self.t("latex.hemisphere_e") if lon >= 0 else self.t("latex.hemisphere_w")
        return f"{abs(lat):.{decimals}f}° {ns}, {abs(lon):.{decimals}f}° {ew}"


def resolve_languages(lang_arg: str) -> list[str]:
    """Convierte 'es', 'all' o listas separadas por coma ('es,en') en códigos válidos."""
    raw = lang_arg.strip().lower()
    if raw == "all":
        return list(SUPPORTED_LANGS)

    langs = [item.strip() for item in raw.split(",") if item.strip()]
    invalid = [code for code in langs if code not in SUPPORTED_LANGS]
    if not langs or invalid:
        raise ValueError(
            f"Idioma(s) no soportado(s): {invalid or raw}. "
            f"Opciones válidas: {', '.join(SUPPORTED_LANGS)} o 'all'."
        )
    # Conserva orden eliminando duplicados
    return list(dict.fromkeys(langs))


def load_locale(lang: str = "es", config_dir: str | Path = "config") -> Locale:
    """Carga config/locales/<lang>.yaml y devuelve un objeto Locale."""
    lang_code = lang.strip().lower()
    if lang_code not in SUPPORTED_LANGS:
        raise ValueError(
            f"Idioma no soportado: '{lang}'. Opciones válidas: {', '.join(SUPPORTED_LANGS)}."
        )

    locale_path = Path(config_dir) / "locales" / f"{lang_code}.yaml"
    if not locale_path.is_file():
        raise FileNotFoundError(f"No se encontró el archivo de idioma: {locale_path}")

    with locale_path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)

    if not isinstance(data, dict):
        raise ValueError(f"El archivo {locale_path} no contiene un mapeo YAML válido.")

    return Locale(code=lang_code, data=data)
