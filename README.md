# 📊 Dashboard de Llamadas de Emergencia (C5i Sonora)

Prototipo analítico y arquitectura basada en microservicios contenerizados para el procesamiento, almacenamiento masivo y visualización interactiva de más de 500,000 registros unificados de llamadas de emergencia (tanto **procedentes** como **improcedentes**) del 9-1-1 correspondientes al primer semestre de 2026.

---

## 1. Problemática o Necesidad del Proyecto
El C5i (Centro de Control, Comando, Comunicación, Cómputo, Coordinación e Inteligencia) de Sonora centraliza un volumen masivo de llamadas operativas. El proyecto busca procesar, almacenar y analizar más de **500,000 registros** del primer semestre de 2026 (incluyendo llamadas procedentes y de mal uso o improcedentes) para identificar tendencias de incidentes, evaluar el nivel de saturación de las líneas y facilitar la toma de decisiones estratégicas y de concientización ciudadana.

**¿Por qué Machine Learning?** El dashboard responde "qué pasó"; los tres modelos del pipeline responden preguntas accionables: *¿cuántas llamadas llegarán mañana?* (planeación de turnos de operadores), *¿de qué tipo será la llamada entrante?* (enrutamiento al operador correcto) y *¿es probable que esta llamada sea mal uso?* (relevante porque el **38%** del volumen del 911 es improcedente). Los modelos se entrenan, versionan, sirven y monitorean bajo un ciclo MLOps completo (ver [docs/mlops.md](docs/mlops.md)).

---

## 2. Arquitectura
El proyecto está completamente containerizado con **Docker Compose** y se compone de 5 contenedores:

| Contenedor | Tecnología | Función |
|---|---|---|
| `postgres_db` | PostgreSQL 15 | Almacena los registros de llamadas en un volumen persistente (`pgdata`). |
| `container_api_ubuntu` | FastAPI | API RESTful: consultas analíticas **y endpoints de predicción** (`/api/predict/*`). |
| `container_python_dash` | Dash & Plotly | Dashboard web interactivo que consume la API por HTTP. |
| `container_mlflow` | MLflow | Tracking de experimentos y registro de modelos (UI en :5001). |
| `c5i_trainer` | scikit-learn | Entrenamiento bajo demanda de los 3 modelos (`make train`). |

```mermaid
flowchart LR
    subgraph Fuentes["Fuentes externas"]
        PORTAL["Portal de Datos Abiertos<br/>de Sonora (Excel)"]
        GEO["PhantomInsights<br/>GeoJSON de municipios"]
    end

    subgraph ETL["ETL local: make etl"]
        DESC["descargar_datos.py<br/>Extracción"]
        DATOS[("data/<br/>caché local")]
        CARGA["carga_datos.py<br/>Transformación y carga"]
    end

    subgraph Docker["Docker Compose"]
        DB[("PostgreSQL 15<br/>postgres_db :5432")]
        API["API FastAPI<br/>container_api_ubuntu :8000"]
        DASH["Dashboard Dash / Plotly<br/>container_python_dash :8050"]
        MLF["MLflow<br/>container_mlflow :5001"]
        TRAIN["ml/ trainer<br/>c5i_trainer (make train)"]
    end

    MOD["models/<br/>*.joblib + metrics.json"]
    REP["reports/<br/>drift_report.html"]
    USER(["Usuario<br/>navegador web"])

    PORTAL --> DESC
    GEO --> DESC
    DESC --> DATOS
    DATOS --> CARGA
    CARGA -->|"SQL - localhost:5432"| DB
    DB -->|"Consultas SQL"| API
    DATOS -.->|"Volumen ./data<br/>GeoJSON"| API
    API -->|"JSON vía HTTP"| DASH
    DB --> TRAIN
    TRAIN --> MLF
    TRAIN --> MOD
    TRAIN --> REP
    MOD --> API
    USER -->|"localhost:8050"| DASH
```

**Flujo general:**
1. **Extracción:** `descargar_datos.py` descarga los archivos Excel del portal de Sonora y el GeoJSON de municipios hacia `data/` (solo los que falten).
2. **Transformación y carga:** `carga_datos.py` limpia los datos y los carga en PostgreSQL. `pipeline.py` ejecuta ambos pasos en orden (`make etl`).
3. **Entrenamiento (ML):** `make train` corre el contenedor `trainer`, que entrena 3 modelos (forecast de volumen, clasificación de incidentes, detector de llamadas improcedentes), registra los experimentos en **MLflow** y exporta los artefactos a `models/`.
4. **Servicio:** La API (FastAPI) consulta PostgreSQL, lee el GeoJSON desde `./data` y sirve predicciones desde `./models`.
5. **Visualización:** El dashboard (Dash) consume la API por HTTP e incluye el panel **PREDICCIÓN (ML)**; el usuario lo abre en `http://localhost:8050`.
6. **Monitoreo:** `make monitor` genera un reporte de *data drift* con Evidently en `reports/drift_report.html`.

---

## 3. Fuentes de Datos
* **Llamadas Procedentes 911:** [Portal de Datos Abiertos de Sonora](https://datos.sonora.gob.mx/dataset/Llamadas%20Procedentes%20911)
* **Llamadas Improcedentes 911:** [Portal de Datos Abiertos de Sonora](https://datos.sonora.gob.mx/dataset/Llamadas%20Improcedentes%20911)
* **Geometría de Municipios:** [PhantomInsights México GeoJSON (Sonora)](https://github.com/PhantomInsights/mexico-geojson/blob/main/2023/states/Sonora.json)

> **Nota:** Actualmente solo se incluyen las **llamadas improcedentes del segundo trimestre de 2026**, ya que los registros del primer trimestre presentaron inconsistencias en su estructura. Los trimestres restantes se integrarán conforme se valide su integridad.

---

## 4. Inicio Rápido
**Requisitos:** Docker, Python 3.10+ y GNU Make (incluido en WSL y la mayoría de distribuciones Linux).

```bash
cp .env.example .env   # define las credenciales de PostgreSQL
make install           # instala las dependencias del ETL
make db                # levanta PostgreSQL
make etl               # descarga los datos y los carga en PostgreSQL
make up                # levanta la API, el dashboard y MLflow
make train             # entrena los 3 modelos de ML → models/ + MLflow
make monitor           # reporte de data drift → reports/drift_report.html
```

* **Dashboard:** [http://localhost:8050](http://localhost:8050)
* **API (Swagger):** [http://localhost:8000/docs](http://localhost:8000/docs)
* **MLflow:** [http://localhost:5001](http://localhost:5001)

Consulta la [guía de instalación](docs/instalacion.md) para el detalle de cada paso, todos los comandos `make` y la solución de problemas comunes.

---

## 5. Documentación
| Documento | Contenido |
|---|---|
| [Instalación y ejecución](docs/instalacion.md) | Pasos detallados, comandos `make` y solución de problemas. |
| [Endpoints de la API](docs/api.md) | Lista de endpoints y parámetros de filtrado. |
| [Dashboard](docs/dashboard.md) | Filtros y descripción de cada visualización. |
| [Base de datos](docs/base-de-datos.md) | Esquema de las tablas y reglas de normalización. |
| [Pipeline MLOps](docs/mlops.md) | Modelos, etapas MLOps, evaluación y monitoreo. |
| [Plan del proyecto](docs/plan-mlops.md) | Diseño y decisiones del pipeline de ML. |
| [Artículo en Medium](docs/medium-article.md) | Borrador del artículo técnico publicado. |

---

## 6. Estructura del Proyecto
Estructura inspirada en **Cookiecutter Data Science v2**:

```text
proyecto-c5i/
├── data/                   # Generado por `make etl` (excluido de git)
│   ├── raw/                # Excel originales del portal de Sonora
│   ├── external/           # GeoJSON de municipios
│   └── processed/
├── api/                    # API FastAPI (Dockerfile, main.py + endpoints /api/predict/*)
├── dashboard/              # Dashboard Dash (Dockerfile, app.py + panel ML)
├── docs/                   # Documentación detallada
├── etl/
│   ├── descargar_datos.py  # Extracción
│   ├── carga_datos.py      # Transformación y carga
│   └── pipeline.py         # Orquesta ambos pasos
├── ml/                     # Paquete de modelado
│   ├── config.py           # Rutas y constantes (única fuente)
│   ├── features.py         # Feature engineering compartido train↔API
│   ├── modeling/           # train_*.py, predict.py, train_all.py
│   └── monitoring.py       # Reporte de drift con Evidently
├── models/                 # Artefactos exportados por `make train`
├── reports/                # Reportes de monitoreo (excluido de git)
├── mlruns/                 # Artefactos de MLflow (excluido de git)
├── tests/                  # Tests unitarios (pytest)
├── .env.example
├── Makefile
├── requirements.txt
└── docker-compose.yml
```
