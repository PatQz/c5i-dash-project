# Dashboard de llamadas al 911 de Sonora (C5i)

Más de 800,000 llamadas reales del 911 de Sonora (primer semestre de 2026), procesadas con un pipeline completo: ETL, API en FastAPI, dashboard en Dash y tres modelos de ML versionados en MLflow. Todo corre en Docker con unos cuantos `make`.

Los datos son abiertos (portal de datos del estado) e incluyen procedentes e improcedentes. Prototipo académico, no un sistema en operación.

---

## 1. De qué va esto

El C5i (Centro de Control, Comando, Comunicación, Cómputo, Coordinación e Inteligencia) centraliza todas las emergencias de Sonora. El proyecto procesa y analiza ese volumen para ver patrones: cuándo llegan más llamadas, de qué tipo, de dónde, y cuántas son mal uso (spoiler: en el trimestre con datos completos fue **más de la mitad**).

**¿Y para qué los modelos?** Porque un dashboard te dice qué pasó, pero tres preguntas más útiles necesitan ML:

- *¿Cuántas llamadas van a llegar mañana?* → para planear turnos de operadores
- *¿De qué tipo será la llamada entrante?* → para enrutarla al operador correcto
- *¿Esta llamada que acaba de entrar es probablemente una broma?* → el ~55% de mal uso en Q2 lo amerita

El detalle de cada modelo está en [docs/mlops.md](docs/mlops.md).

---

## 2. Arquitectura

Todo está containerizado con **Docker Compose**. Son 5 contenedores:

| Contenedor | Tecnología | Qué hace |
|---|---|---|
| `postgres_db` | PostgreSQL 15 | Guarda las llamadas en un volumen persistente (`pgdata`). |
| `container_api_ubuntu` | FastAPI | Consultas analíticas + endpoints de predicción (`/api/predict/*`). |
| `container_python_dash` | Dash & Plotly | El dashboard web; consume la API por HTTP. |
| `container_mlflow` | MLflow | Tracking de experimentos y registro de modelos (UI en :5001). |
| `c5i_trainer` | scikit-learn | Entrena los 3 modelos bajo demanda (`make train`). |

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

**El flujo, en corto:**
1. `descargar_datos.py` baja los Excel del portal de Sonora y el GeoJSON a `data/` (solo lo que falte).
2. `carga_datos.py` limpia y carga todo a PostgreSQL (`pipeline.py` corre los dos pasos: `make etl`).
3. `make train` levanta el `trainer`, entrena los 3 modelos, los registra en MLflow y deja los artefactos en `models/`.
4. La API consulta PostgreSQL, lee el GeoJSON de `./data` y sirve predicciones desde `./models`.
5. El dashboard consume la API por HTTP; se abre en `http://localhost:8050` y tiene el panel **PREDICCIÓN (ML)**.
6. `make monitor` genera el reporte de *data drift* con Evidently en `reports/drift_report.html`.

---

## 3. De dónde salen los datos

* **Llamadas Procedentes 911:** [Portal de Datos Abiertos de Sonora](https://datos.sonora.gob.mx/dataset/Llamadas%20Procedentes%20911)
* **Llamadas Improcedentes 911:** [Portal de Datos Abiertos de Sonora](https://datos.sonora.gob.mx/dataset/Llamadas%20Improcedentes%20911)
* **Geometría de Municipios:** [PhantomInsights México GeoJSON (Sonora)](https://github.com/PhantomInsights/mexico-geojson/blob/main/2023/states/Sonora.json)

> **Ojo:** por ahora solo están las **improcedentes del segundo trimestre de 2026**. El archivo del primer trimestre publicado en el portal era en realidad una copia del de procedentes; se integrará cuando la fuente lo corrija.

---

## 4. Inicio rápido

**Necesitas:** Docker, Python 3.10+ y GNU Make (ya viene en WSL y casi cualquier Linux).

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

Si algo truena, la [guía de instalación](docs/instalacion.md) tiene el detalle paso a paso, todos los comandos `make` y los errores comunes.

---

## 5. Documentación

| Documento | Contenido |
|---|---|
| [Instalación y ejecución](docs/instalacion.md) | Pasos detallados, comandos `make` y solución de problemas. |
| [Endpoints de la API](docs/api.md) | Lista de endpoints y parámetros de filtrado. |
| [Dashboard](docs/dashboard.md) | Filtros y descripción de cada visualización. |
| [Base de datos](docs/base-de-datos.md) | Esquema de las tablas y reglas de normalización. |
| [Pipeline MLOps](docs/mlops.md) | Modelos, etapas MLOps, evaluación y monitoreo. |
| [Evidencia de despliegue](docs/evidencia-despliegue.md) | Respuestas reales de los endpoints y capturas del modelo funcionando. |
| [Plan del proyecto](docs/plan-mlops.md) | Diseño y decisiones del pipeline de ML. |
| [Artículo en Medium](docs/medium-article.md) | Borrador del artículo técnico (misma historia, contada más suelto). |

---

## 6. Estructura del proyecto

Va más o menos como **Cookiecutter Data Science v2**:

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
