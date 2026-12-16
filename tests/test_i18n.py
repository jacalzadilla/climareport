"""Pruebas unitarias para la capa de internacionalización (es, en, fr)."""

from pathlib import Path
import pytest

from climareport.i18n import SUPPORTED_LANGS, load_locale, resolve_languages


def _flatten_keys(mapping: dict, prefix: str = "") -> set[str]:
    keys: set[str] = set()
    for key, value in mapping.items():
        full_key = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, dict):
            keys |= _flatten_keys(value, full_key)
        else:
            keys.add(full_key)
    return keys


def test_all_locales_have_identical_keys():
    locales = {lang: load_locale(lang, config_dir=Path("config")) for lang in SUPPORTED_LANGS}
    base_keys = _flatten_keys(locales["es"].data)

    for lang in ("en", "fr"):
        other_keys = _flatten_keys(locales[lang].data)
        assert other_keys == base_keys, (
            f"Diferencia de claves entre 'es' y '{lang}': "
            f"faltan={base_keys - other_keys}, sobran={other_keys - base_keys}"
        )


@pytest.mark.parametrize("lang", SUPPORTED_LANGS)
def test_locale_structural_constraints(lang: str):
    loc = load_locale(lang, config_dir=Path("config"))

    assert loc.code == lang
    assert len(loc.compass_16) == 16
    assert len(loc.months_full) == 12
    assert len(loc.months_abbr) == 12
    assert len(loc.months_initial) == 12
    assert len(loc.seasons) == 4

    # Excel (openpyxl) exige nombres de pestaña <= 31 caracteres
    for sheet_key, sheet_name in loc.section("sheets").items():
        assert len(sheet_name) <= 31, f"Pestaña '{sheet_key}' excede 31 chars en {lang}: {sheet_name}"


def test_locale_helpers_and_formatting():
    es = load_locale("es", config_dir=Path("config"))
    en = load_locale("en", config_dir=Path("config"))
    fr = load_locale("fr", config_dir=Path("config"))

    assert es.format_coords(21.29, -89.66, decimals=2) == "21.29° N, 89.66° O"
    assert en.format_coords(21.29, -89.66, decimals=2) == "21.29° N, 89.66° W"
    assert fr.format_coords(21.29, -89.66, decimals=2) == "21.29° N, 89.66° O"

    assert es.month_name(10) == "octubre"
    assert en.month_name(10) == "October"
    assert fr.month_name(10) == "octobre"
    assert fr.dist_name("Log-Normal") == "Log-Normale"


def test_resolve_languages():
    assert resolve_languages("all") == ["es", "en", "fr"]
    assert resolve_languages("es,fr,es") == ["es", "fr"]
    assert resolve_languages("EN") == ["en"]
    with pytest.raises(ValueError):
        resolve_languages("de")
