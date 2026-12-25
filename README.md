# climareport

**`climareport`** es un paquete modular en Python para automatizar la caracterización climatológica (marina y atmosférica) de cualquier punto costero a partir de productos globales del **Copernicus Marine Environment Monitoring Service (CMEMS)**, generando informes técnicos en PDF (LaTeX), libros de Excel localizados, tablas CSV y un registro persistente de folios en SQLite.

---

## Características principales

- **Ingesta automatizada con caché local:** descarga y recorta series de cuatro productos CMEMS (*Viento L4*, *Oleaje WAVERYS*, *Corrientes GLORYS12V1* y *Nivel del mar DUACS*), evitando descargas duplicadas mediante caché en `data/raw/`.
- **Resolución inteligente de nodos costeros:** detecta automáticamente el nodo oceánico válido más cercano mediante distancia geodésica (Haversine) cuando la coordenada solicitada cae en tierra (`NaN`).
- **Motor estadístico completo:**
  - Análisis direccional en 16 sectores y distribución conjunta $H_s\text{--}T_p$ con selección automática de curva por criterio BIC (5 modelos candidatos).
  - Ajuste comparativo de distribuciones (Weibull, Normal, Log-Normal y Gumbel) con papel probabilístico linealizado.
  - Régimen extremal escalar mediante **POT-GPD** con *declustering* e intervalos de confianza al 95 % por *bootstrap*.
  - Análisis de nivel del mar con modelo armónico desestacionalizado, ciclo estacional mensual, descomposición de varianza y verificación no paramétrica (Theil–Sen).
- **Soporte multilingüe (`es`, `en`, `fr`):** ejecución en uno o varios idiomas (`--lang es|en|fr|all`) realizando el cálculo numérico una sola vez y localizando figuras, tablas, Excel y PDF.
- **Mapas costeros con licencia comercial:** soporte para fondos vectoriales (`gshhs`, `natural_earth`) y teselas (`osm`, `maptiler_satellite`, `mapbox_satellite`, `sentinel2`) con atribución legal automática.
- **Entregables listos para consultoría:**
  - Informe técnico en **PDF** con portada editorial, 16 figuras localizadas, tablas con mapa de calor, atribución oficial de CMEMS, descargo de responsabilidad, referencias bibliográficas con DOI y folio único (`report_id`).
  - Libro de **Excel** localizado (`tablas_climatologia_<lang>.xlsx`) con 13 pestañas (*Léame*, *Resumen Estadístico*, *Fuentes*, climatología mensual, tablas direccionales, $H_s\text{--}T_p$, operatividad por umbrales de $H_s$ y periodos de retorno) + archivos CSV individuales y `summary.json`.
- **Trazabilidad en SQLite:** registro automático e idempotente de cada documento generado en `data/reports_registry.sqlite`.

---

## Productos CMEMS utilizados

| Categoría | Producto CMEMS | Variables | Resolución / Frecuencia |
| :--- | :--- | :--- | :--- |
| **Viento** | `WIND_GLO_PHY_L4_MY_012_006` | `eastward_wind`, `northward_wind` | 0.25° / 0.125°, horario |
| **Oleaje** | `GLOBAL_MULTIYEAR_WAV_001_032` (WAVERYS) | `VHM0`, `VTPK`, `VMDR` | 0.2°, trihorario |
| **Corrientes** | `GLOBAL_MULTIYEAR_PHY_001_030` (GLORYS12V1) | `uo`, `vo` (superficie) | 1/12° (~8 km), diario |
| **Nivel del mar** | `SEALEVEL_GLO_PHY_L4_MY_008_047` (DUACS) | `sla` | 0.125°, diario |

---

## Estructura del proyecto

```text
climareport/
├── config/
│   ├── datasets.yaml          # IDs, versiones y límites de productos CMEMS
│   ├── settings.yaml          # Percentiles, clases, POT-GPD, operatividad y mapas
│   └── locales/               # Diccionarios sincronizados (es.yaml, en.yaml, fr.yaml)
├── src/climareport/
│   ├── analysis/              # directional, distributions, extremes, trends, summary_tables
│   ├── plotting/              # style, timeseries, roses, statistical, maps
│   ├── reporting/             # latex_tables, builder
│   ├── config.py              # Carga de archivos YAML
│   ├── downloader.py          # Descarga y caché CMEMS
│   ├── loaders.py             # Lectura NetCDF y estandarización
│   ├── exporter.py            # CSV, Excel, summary.json y folios
│   ├── i18n.py                # Motor de internacionalización
│   ├── registry_db.py         # Registro persistente en SQLite
│   └── main.py                # Orquestador CLI
├── templates/
│   ├── report_template.tex.j2 # Marco LaTeX común (portada, fancyhdr, atribución, referencias)
│   ├── assets/                # Logotipo institucional
│   └── locales/               # Cuerpos narrativos (body_es/en/fr.tex.j2)
├── tests/                     # Pruebas unitarias (pytest)
├── environment.yml            # Entorno Conda
└── pyproject.toml             # Configuración del paquete
```

---

## Instalación y configuración

1. **Crear y activar el entorno Conda:**
   ```bash
   conda env create -f environment.yml
   conda activate climareport
   ```

2. **Instalar el paquete en modo editable:**
   ```bash
   python -m pip install -e .
   ```

3. **Configurar credenciales:**
   - Inicia sesión una sola vez en Copernicus Marine:
     ```bash
     copernicusmarine login
     ```
   - *(Opcional)* Crea un archivo `.env` en la raíz a partir de `.env.example` si deseas usar teselas satelitales comerciales (`MAPTILER_KEY` o `MAPBOX_TOKEN`).

4. **Compilador LaTeX (para generar PDF):**
   - Instala **MiKTeX** o **TeX Live** y asegúrate de que `pdflatex` esté disponible en el `PATH`.

---

## Uso rápido (CLI)

```bash
python -m climareport.main \
  --site "Puerto Progreso" \
  --lat 21.29 \
  --lon -89.66 \
  --start 1995-01-01 \
  --end 2024-12-31 \
  --lang all \
  --map osm
```

### Parámetros disponibles

| Parámetro | Por defecto | Descripción |
| :--- | :--- | :--- |
| `--site` | `"Caribe 6Y"` | Nombre del sitio de estudio. |
| `--lat` | `20.2528` | Latitud objetivo en grados decimales. |
| `--lon` | `-86.5206` | Longitud objetivo en grados decimales. |
| `--start` | `"2017-01-01"` | Fecha inicial (`YYYY-MM-DD`). |
| `--end` | `"2022-12-31"` | Fecha final (`YYYY-MM-DD`). |
| `--lang` | `"es"` | Idioma(s): `es`, `en`, `fr`, lista (`es,en`) o `all`. |
| `--map` | *(settings.yaml)* | Mapa base: `gshhs`, `natural_earth`, `osm`, `maptiler_satellite`, `mapbox_satellite`, `sentinel2`. |
| `--overwrite` | `False` | Fuerza re-descarga desde CMEMS ignorando el caché local. |
| `--no-pdf` | `False` | Genera artefactos y `.tex` sin invocar `pdflatex`. |
| `--docx` | `False` | Genera artefactos y `.docx` . |

### Recompilación rápida del PDF (sin recalcular)

Si editas las plantillas LaTeX, puedes recompilar directamente desde `summary.json`:

```bash
python -c "from climareport.reporting.builder import build_latex_report; build_latex_report('outputs/puerto_progreso/es/summary.json', compile_pdf=True, lang='es')"
```

### Consultar folios registrados en SQLite

```bash
python -c "from climareport.registry_db import list_reports; [print(r['report_id'], '|', r['site_name'], '|', r['lang'], '|', r['pdf_path']) for r in list_reports(limit=20)]"
```

---

## Pruebas automatizadas

```bash
pytest -v
```

---

## Atribución de datos y descargo de responsabilidad

Los informes y tablas generados por `climareport` utilizan información del **E.U. Copernicus Marine Service (CMEMS)**. Ni la Comisión Europea ni Mercator Ocean International asumen responsabilidad alguna por el uso que pueda hacerse de los datos. Los resultados corresponden al nodo oceánico más cercano en productos globales de reanálisis y altimetría y tienen carácter de caracterización base; no sustituyen campañas de medición *in situ* ni estudios locales de propagación o ingeniería de detalle.