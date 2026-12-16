# climareport

climareport es una herramienta automatizada en Python diseñada para generar caracterizaciones completas de clima marítimo a partir de coordenadas geográficas y un rango de fechas. El paquete integra y procesa cuatro productos globales del Copernicus Marine Environment Monitoring Service (CMEMS):

Viento superficial horario: WIND_GLO_PHY_L4_MY_012_006
Oleaje trihorario WAVERYS: GLOBAL_MULTIYEAR_WAV_001_032
Corrientes superficiales diarias GLORYS12V1: GLOBAL_MULTIYEAR_PHY_001_030
Anomalía diaria del nivel del mar DUACS: SEALEVEL_GLO_PHY_L4_MY_008_047

A partir de una única descarga y análisis numérico, climareport produce entregables localizados en español (es), inglés (en) y francés (fr), los cuales incluyen:

Informe técnico en PDF: compilado con LaTeX, dotado de portada, folio único de trazabilidad, figuras de alta resolución, tablas direccionales y de valores extremos, atribución oficial de CMEMS, descargo de responsabilidad y referencias bibliográficas.
Libro de Excel localizado (tablas_climatologia_<lang>.xlsx): compuesto por 13 pestañas estructuradas (Léame/ReadMe/Lisez-moi, Resumen Estadístico (describe), Fuentes, climatología mensual de viento, oleaje, corrientes y nivel del mar, tablas direccionales, tabla conjunta $H_s - T_p$, operatividad mensual por umbrales de $H_s$ y periodos de retorno).
Datos tabulares y estructurados: tablas individuales en formato CSV y un archivo maestro summary.json con todos los resultados numéricos.
2. Requisitos y configuración inicial
Antes de ejecutar el flujo de análisis, asegúrate de cumplir con los siguientes pasos de preparación del entorno:

Activar el entorno Conda del proyecto:

conda activate climareport

Configurar credenciales: crea un archivo .env en la raíz del proyecto (o configura tu perfil local de copernicusmarine) con los siguientes parámetros:
Credenciales de Copernicus Marine Services: usuario y contraseña necesarios para la descarga automatizada de archivos NetCDF.
Tokens de mapas satelitales (opcional): MAPTILER_KEY (si empleas maptiler_satellite) o MAPBOX_TOKEN (si empleas mapbox_satellite).
Instalación de LaTeX: verifica que cuentas con una distribución de LaTeX instalada (MiKTeX o TeX Live) y que el ejecutable pdflatex esté accesible en el PATH del sistema para permitir la compilación automática del documento PDF.
3. Ejecución desde la línea de comandos (CLI)
El flujo completo de descarga, análisis estadístico, generación de gráficas y compilación del informe se ejecuta invocando el módulo principal desde la terminal:

python -m climareport.main --site "Nombre del Sitio" --lat 21.29 --lon -89.66 --start 1995-01-01 --end 2024-12-31 --lang es
Parámetros disponibles
Parámetro
Valor por defecto
Descripción
--site
"Caribe 6Y"
Nombre del sitio de estudio (se utiliza en los títulos del informe y para nombrar la carpeta de salida).
--lat
20.2528
Latitud objetivo en grados decimales (valores positivos al Norte, negativos al Sur).
--lon
-86.5206
Longitud objetivo en grados decimales (valores negativos al Oeste, positivos al Este).
--start
"2017-01-01"
Fecha inicial del periodo de análisis en formato YYYY-MM-DD.
--end
"2022-12-31"
Fecha final del periodo de análisis en formato YYYY-MM-DD.
--lang
"es"
Idioma(s) de salida: es, en, fr, una lista separada por comas (ej. es,en) o all para generar los tres idiomas en una sola corrida.
--map
(según settings.yaml)
Sobrescribe el mapa base de ubicación: gshhs, natural_earth, osm, maptiler_satellite, mapbox_satellite o sentinel2.
--overwrite
False
Fuerza la re-descarga de los archivos NetCDF desde CMEMS ignorando el caché local almacenado en data/raw/.
--no-pdf
False
Genera las figuras, tablas CSV, libro Excel y archivo fuente .tex sin ejecutar la compilación con pdflatex.

Ejemplos prácticos de uso
Generar el reporte únicamente en español utilizando OpenStreetMap como mapa base:

python -m climareport.main --site "Puerto Progreso" --lat 21.29 --lon -89.66 --start 1995-01-01 --end 2024-12-31 --lang es --map osm

Generar los tres idiomas (español, inglés y francés) reutilizando el mismo cálculo numérico:

python -m climareport.main --site "Puerto Progreso" --lat 21.29 --lon -89.66 --start 1995-01-01 --end 2024-12-31 --lang all

Generar solo los archivos fuente sin compilar el PDF (útil para revisar o editar el código .tex previamente):

python -m climareport.main --site "Puerto Progreso" --lat 21.29 --lon -89.66 --start 1995-01-01 --end 2024-12-31 --lang en --no-pdf
4. Estructura de archivos generados
Al concluir la ejecución, todos los productos quedan organizados jerárquicamente por sitio e idioma dentro del directorio outputs/<slug_sitio>/<lang>/:

Ruta / Archivo
Contenido generado
figures/
16 figuras localizadas: mapa de ubicación, series temporales, rosas anuales y estacionales, histogramas, funciones de distribución acumulada (CDF), papel probabilístico, densidad conjunta $H_s - T_p$, ajustes de extremos POT-GPD y ciclo estacional del nivel del mar.
tables/
Archivos CSV individuales correspondientes a todas las tablas estadísticas, direccionales y operativas.
tablas_climatologia_<lang>.xlsx
Libro de Excel consolidado que agrupa las 13 pestañas localizadas con formato listo para entrega.
summary.json
Resumen numérico integral, metadatos del análisis, folio único (report_id) y rutas a los artefactos generados.
report/
Archivo fuente .tex, tablas LaTeX estilizadas con mapa de calor y el documento PDF compilado (informe_<sitio>_es.pdf, report_<sitio>_en.pdf o rapport_<sitio>_fr.pdf).


Nota sobre el caché de datos: Los archivos NetCDF crudos descargados desde CMEMS se almacenan automáticamente en data/raw/<slug_sitio>/. Esto evita descargas redundantes si vuelves a ejecutar el análisis para el mismo sitio o si decides generar informes en idiomas adicionales.
5. Configuración personalizada (carpeta config/)
El comportamiento estadístico, gráfico y textual del paquete se controla mediante archivos YAML ubicados en el directorio config/:

config/settings.yaml: centraliza los parámetros técnicos del análisis, incluyendo percentiles estadísticos, intervalos de clases direccionales, configuración del análisis de extremos POT-GPD (percentil umbral, ventana en horas de declustering, periodos de retorno e iteraciones bootstrap), umbrales de operatividad de oleaje (workability.hs_thresholds_m), formato de exportación de figuras (png o pdf) y preferencias cartográficas (map_basemap, map_half_span_deg, gshhs_scale, satellite_zoom).
config/datasets.yaml: define los identificadores exactos, variables y metadatos técnicos de los cuatro productos de CMEMS utilizados.
config/locales/es.yaml, en.yaml y fr.yaml: contienen los diccionarios de traducción para nombres de variables, encabezados de columnas, pestañas de Excel, etiquetas de gráficas y cláusulas legales.
6. Recompilación rápida del PDF (sin recalcular ni descargar)
Si realizas modificaciones menores en las plantillas LaTeX (templates/report_template.tex.j2 o templates/locales/body_*.tex.j2), no es necesario volver a ejecutar el flujo completo de descarga y cálculo. Puedes recompilar el documento directamente a partir del archivo summary.json existente:

python -c "from climareport.reporting.builder import build_latex_report; build_latex_report('outputs/puerto_progreso/es/summary.json', compile_pdf=True, lang='es')"

Para recompilar los informes en los tres idiomas simultáneamente:

python -c "from climareport.reporting.builder import build_latex_report; [build_latex_report(f'outputs/puerto_progreso/{l}/summary.json', compile_pdf=True, lang=l) for l in ('es','en','fr')]"
7. Pruebas automatizadas y buenas prácticas
Para garantizar la calidad técnica y la validez científica de los resultados generados, ten en cuenta las siguientes recomendaciones:

Ejecución de pruebas unitarias: corre la batería de pruebas automatizadas antes de integrar cambios en el código o iniciar campañas de cálculo de largo plazo:

pytest -v

Validación espacial del nodo: inspecciona siempre el mapa de ubicación generado para confirmar que el punto de estudio se encuentra correctamente posicionado respecto a la línea de costa, y verifica la distancia real al nodo oceánico extraído en la pestaña Fuentes del libro de Excel.
Longitud de las series temporales: para estudios climáticos que evalúen tendencias de nivel del mar o periodos de retorno extremos (de 50 a 100 años), emplea ventanas temporales de al menos 20 a 30 años de datos continuos.
Propiedad intelectual y trazabilidad: conserva íntegras la atribución oficial a CMEMS y las cláusulas de descargo de responsabilidad al distribuir informes PDF o tablas de resultados a terceros.

