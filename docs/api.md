# Endpoints de la API

[← Volver al README](../README.md)

La API está construida con **FastAPI** y se ejecuta en el contenedor `container_api_ubuntu`.

* **Documentación Interactiva (Swagger):** [http://localhost:8000/docs](http://localhost:8000/docs)

## Parámetros de Filtrado
La mayoría de los endpoints aceptan los siguientes parámetros opcionales (query string):

| Parámetro | Formato | Descripción |
|---|---|---|
| `municipio` | Texto | Filtra por municipio. El valor `TODOS` (o no enviarlo) incluye todos. |
| `fecha_inicio` | `YYYY-MM-DD` | Fecha inicial del rango (inclusive). |
| `fecha_fin` | `YYYY-MM-DD` | Fecha final del rango (inclusive). |

Ejemplo: `GET /api/analisis-horario?municipio=HERMOSILLO&fecha_inicio=2026-01-01&fecha_fin=2026-03-31`

## Endpoints

| Endpoint | Filtros | Descripción |
|---|---|---|
| `GET /` | *(sin parámetros)* | Estado de salud de la API. |
| `GET /api/clasificaciones` | municipio | Catálogo de clasificaciones de incidentes procedentes ordenadas alfabéticamente (filtrable por municipio). |
| `GET /api/municipios` | *(sin parámetros)* | Catálogo geográfico de municipios disponibles. |
| `GET /api/resumen-diario` | municipio, fechas | Endpoint analítico de llamadas procedentes agrupadas por fecha, municipio y clasificación. |
| `GET /api/analisis-horario` | municipio, fechas, clasificaciones | Concentrado de llamadas procedentes por hora del día y día de la semana (`EXTRACT(DOW)`, 0 = Domingo). |
| `GET /api/top-clasificaciones` | municipio, fechas | Top 10 de motivos de emergencia procedentes más frecuentes. |
| `GET /api/analisis-sexo` | municipio, fechas, clasificaciones | Distribución demográfica por sexo del reportante (con normalización automática de valores nulos o variantes a "Sin Especificar"). |
| `GET /api/analisis-colonias-mal-uso` | municipio, fechas, clasificaciones | Top 10 de colonias con mayor incidencia, excluyendo valores nulos o genéricos. |
| `GET /api/estacionalidad-semanal` | municipio, fechas, clasificaciones | Distribución de volumen de llamadas procedentes agrupadas por día de la semana. |
| `GET /api/perfil-demografico` | municipio, fechas | Relación cruzada entre el sexo del reportante y la clasificación de los incidentes (Top 15). |
| `GET /api/mapa-municipios` | fechas, clasificaciones | Volumen agrupado por municipio junto con el GeoJSON de Sonora para el mapa coroplético. |
| `GET /api/improcedentes` | fechas | Registros de la tabla `llamadas_c5i_improcedentes` con soporte de filtrado temporal por rango de fechas. |

El filtro `clasificaciones` acepta valores repetidos (`?clasificaciones=A&clasificaciones=B`) y se traduce a `clasificacion = ANY(...)` en SQL.

## Endpoints de Machine Learning

Estos endpoints sirven los modelos entrenados con `make train`. Si el artefacto correspondiente no existe en `models/` devuelven `503`.

| Endpoint | Entrada | Descripción |
|---|---|---|
| `GET /api/modelo/info` | *(sin parámetros)* | Versiones de los modelos cargados y métricas de evaluación (de `models/metrics.json`). |
| `GET /api/predict/forecast` | `dias` (default 7), `historico_dias` (default 60) | Pronóstico recursivo de llamadas diarias + historial reciente + métricas del modelo. |
| `POST /api/predict/improcedente` | `{hora, dia_semana, mes}` | Probabilidad de que la llamada sea improcedente (`dia_semana`: 0 = lunes). |
| `GET /api/predict/improcedente-matriz` | `mes` (default 6) | Matriz 7×24 (día × hora) con la probabilidad de improcedente; alimenta el heatmap del dashboard. |
| `GET /api/improcedente-tasa-matriz` | `mes` (default 6) | Matriz 7×24 con la tasa OBSERVADA real (improcedentes ÷ total); comparación contra la matriz predicha. |
| `GET /api/improcedente-tasa` | `hora`, `dia_semana`, `mes` | Tasa observada para una sola combinación día×hora×mes (validación punto a punto del widget). |
| `GET /api/improcedente-meses` | *(sin parámetros)* | Meses que tienen datos de improcedentes (la tabla no cubre todo el año). |
| `POST /api/predict/clasificacion` | `{municipio, hora, dia_semana, sexo}` | Top-3 clasificaciones más probables. |

## Notas
* El GeoJSON de municipios se lee desde `data/external/sonora_municipios.geojson` (volumen compartido con el host) y se mantiene en memoria; se recarga automáticamente si el archivo cambia. Si no existe al iniciar, la API intenta descargarlo.
* Los modelos de ML se cargan desde `models/*.joblib` (volumen compartido). Se re-escanean bajo demanda, por lo que no hace falta reiniciar la API después de `make train`.
* Las credenciales de la base de datos se reciben por variables de entorno (`DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`) definidas en `docker-compose.yml` a partir del archivo `.env`.
