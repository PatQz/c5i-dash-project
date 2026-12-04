# C5i Dashboard → Proyecto MLOps (3 modelos + MLflow + Evidently, estructura CCDS v2)

Extender el dashboard C5i existente con un pipeline MLOps completo bajo estructura Cookiecutter Data Science v2 adaptada: 3 modelos (forecast, clasificación de incidentes, detector de improcedentes), MLflow + Evidently, endpoints de predicción, panel ML en dashboard, Makefile como orquestador, y borrador del artículo de Medium con marco de experimentación y limitaciones.

## Contexto

El proyecto actual (`api/`, `dashboard/`, `etl/`, PostgreSQL + compose) ya cubre arquitectura, contenerización y documentación, pero **no tiene ningún modelo de ML** — el núcleo de la rúbrica. Verificado en vivo: el stack corre con 531,495 llamadas procedentes y 327,633 improcedentes.

**Hallazgo importante:** el portal datos.sonora.gob.mx bloquea el User-Agent por defecto de `requests` (un Excel falló con 500/403; con UA de navegador descarga bien). Fix obligatorio en `etl/descargar_datos.py` o el docente no podrá reproducir el ETL.

## Decisiones confirmadas

- **3 modelos:** forecast de volumen diario, clasificador multiclase de incidente, clasificador binario de improcedente.
- **Stack MLOps:** MLflow (tracking + registry) + Evidently (data drift).
- **Despliegue:** endpoints `/api/predict/*` + panel "PREDICCIÓN" en el dashboard.
- **Orquestador:** Makefile (uv descartado: no corre tareas docker; Makefile ya existe, funciona y no exige instalar nada extra al docente).
- **Estructura:** Cookiecutter Data Science v2 adaptada al monorepo de microservicios existente.
- **Marco explícito:** prototipo/experimentación aplicada con hipótesis y limitaciones documentadas.
- **Extras:** copia documentada del plan en `docs/plan-mlops.md`; borrador del artículo en `docs/medium-article.md`.

## Estructura Cookiecutter Data Science v2 (adaptada)

CCDS v2 canónico: `data/{raw,external,interim,processed}`, `models/`, `reports/figures`, `docs/`, paquete `modeling/`, `config.py`, `Makefile`. Adaptación al proyecto (microservicios ya existentes se respetan):

```
c5i-dash-project/
├── api/                  # FastAPI (serving) — existente + endpoints /api/predict/*
├── dashboard/            # Dash — existente + panel "PREDICCIÓN"
├── etl/                  # dataset.py de CCDS: descargar_datos + carga_datos + pipeline
├── ml/                   # paquete de modelado CCDS
│   ├── config.py         # rutas (PROJ_ROOT, DATA_DIR, MODELS_DIR), constantes, semillas
│   ├── features.py       # features.py de CCDS — única fuente (evita training-serving skew)
│   ├── modeling/         # modeling/ de CCDS
│   │   ├── train_forecast.py
│   │   ├── train_clasificacion.py
│   │   ├── train_improcedente.py
│   │   ├── predict.py    # lógica de inferencia compartida trainer↔API
│   │   └── train_all.py  # orquesta + MLflow + export a models/
│   ├── monitoring.py     # Evidently drift report
│   ├── Dockerfile
│   └── requirements.txt
├── data/
│   ├── raw/              # Excel del portal (= datos/ migrado)
│   ├── external/         # sonora_municipios.geojson
│   └── processed/        # datasets intermedios si se generan
├── models/               # *.joblib + metrics.json (gitignore excepto metrics.json)
├── reports/
│   ├── drift_report.html # Evidently
│   └── figures/          # gráficas para el artículo
├── mlruns/               # artifacts MLflow (gitignored)
├── docs/                 # existente + plan-mlops.md + mlops.md + medium-article.md
├── tests/                # pytest: features + contrato de endpoints
├── .github/workflows/ci.yml
├── Makefile              # orquestador único (install, etl, db, up, train, monitor, down)
├── docker-compose.yml    # db + api + dashboard + mlflow + trainer (profile)
├── requirements.txt      # deps ETL locales
└── .env.example
```

**Migración `datos/` → `data/`:** actualizar `DATOS_DIR` en `descargar_datos.py` (`data/raw`), geojson → `data/external`, rutas en `carga_datos.py`, volumen del api en compose (`./data:/app/data`) y `geojson_path` en `api/main.py`. Se mueven los archivos ya descargados para no re-descargar.

## Diseño de los 3 modelos (justificación de variables)

### Modelo 1 — Forecast de volumen diario (`ml/modeling/train_forecast.py`)
- **Pregunta:** ¿cuántas llamadas procedentes llegarán cada día? → planeación de turnos.
- **Dataset:** una fila por día con `total_llamadas` (~181 puntos, ene–jun 2026).
- **Features:** `dia_semana` (patrón semanal dominante), `mes`/`dia_del_año` (tendencia), `lag_1`/`lag_7` (autocorrelación), `media_movil_7d` (nivel suavizado).
- **Target:** `total_llamadas`. Modelo: `HistGradientBoostingRegressor`.
- **Evaluación:** split temporal (train ene–may / test jun — barajar = leakage). Baseline: media móvil 7d. Métricas: MAE, RMSE, MAPE.
- **Serving:** forecast recursivo (predicción del día N alimenta lags de N+1).

### Modelo 2 — Clasificación del tipo de incidente (`ml/modeling/train_clasificacion.py`)
- **Pregunta:** ¿qué `clasificacion` tendrá la llamada? → enrutamiento al operador.
- **Features:** `municipio` (perfil urbano/rural), `hora` (mezcla cambia por franja), `dia_semana`, `sexo_reportante` (evidencia previa en `/api/perfil-demografico`).
- **Target:** `clasificacion`; clases raras → "Otros". Modelo: `HistGradientBoostingClassifier` con encoding.
- **Evaluación:** split aleatorio 80/20. Métricas: accuracy + **F1-macro** (desbalance: Seguridad ≈56%) + matriz de confusión. Baseline: clase mayoritaria.

### Modelo 3 — Detector de llamada improcedente (`ml/modeling/train_improcedente.py`)
- **Pregunta:** probabilidad de mal uso del 911 al entrar la llamada → campañas en horas pico (~38% del total son improcedentes).
- **Restricción de diseño:** solo features comunes a ambas tablas y disponibles al entrar la llamada → `hora`, `dia_semana`, `mes`.
- **Dataset:** improcedentes = 1, procedentes = 0; sample weight para balanceo.
- **Modelo:** `HistGradientBoostingClassifier`. Métricas: ROC-AUC, F1/recall. Baseline: tasa global. Expectativa honesta AUC ~0.6–0.7 (se discute como limitación/hallazgo).

## Arquitectura objetivo

```
data/ (Excel + GeoJSON)
   │
   ▼
etl/ ──► PostgreSQL ──► api (FastAPI) ──► dashboard (Dash)
              │              ▲
              │              │ carga joblib de ./models
              ▼              │
       ml/ trainer (compose, bajo demanda)
              │
              ├──► MLflow server (contenedor, backend Postgres, artifacts ./mlruns :5000)
              ├──► models/*.joblib + metrics.json
              └──► reports/drift_report.html  (Evidently)
```

Servicios nuevos en `docker-compose.yml`:
- `mlflow` — `python:3.10-slim` + mlflow + psycopg; `mlflow server --backend-store-uri postgresql://...@db:5432/c5i_db --default-artifact-root /mlruns`, puerto 5000, volumen `./mlruns`.
- `trainer` — build de `ml/Dockerfile`, corre `python -m ml.modeling.train_all` bajo demanda (`make train` → `docker compose run --rm trainer`). Env: `MLFLOW_TRACKING_URI=http://mlflow:5000`, credenciales DB.
- `api` — volumen `./models:/app/models` y `./data:/app/data` (reemplaza `./datos`).

## Cambios por archivo

- `etl/descargar_datos.py` — **fix reproducibilidad:** `User-Agent` de navegador en `requests.get`; ruta `data/raw`; geojson a `data/external`.
- `etl/carga_datos.py` — rutas a `data/raw`.
- `api/main.py` — `geojson_path` → `data/external`; cargar `models/*.joblib` + `metrics.json` al inicio; endpoints: `GET /api/modelo/info`, `GET /api/predict/forecast?dias=7`, `POST /api/predict/clasificacion`, `POST /api/predict/improcedente`.
- `dashboard/app.py` — opción "PREDICCIÓN" en `dropdown-tipo` → `contenedor-ml`: gráfica histórico+forecast, tarjetas de métricas de los 3 modelos, mini-formulario del clasificador de improcedentes.
- `docker-compose.yml` — + `mlflow`, + `trainer`, volúmenes `./models` y `./data` en api.
- `Makefile` — + `train`, `monitor`, `mlflow`, `test`; actualizar rutas `data/`.
- `.env.example` — + `DB_HOST=localhost`.
- `.gitignore` — `data/`, `mlruns/`, `reports/`, `models/*.joblib` (conservar `models/metrics.json` como evidencia).
- `.github/workflows/ci.yml` — build de imágenes + pytest.
- `tests/` — tests de `ml/features.py` y contrato de endpoints.
- `README.md` + `docs/mlops.md` — marco de experimentación, hipótesis, limitaciones, estructura CCDS, pipeline ML, mapeo a etapas MLOps, enlace a Medium.
- `docs/plan-mlops.md` — copia documentada de este plan.
- `docs/medium-article.md` — borrador del artículo en español: marco, problema, datos, arquitectura, cada etapa MLOps con evidencia, hipótesis→resultados→limitaciones, reproducción.

## Etapas MLOps → evidencia

| Etapa | Implementación |
|---|---|
| Definición del problema | README + marco de experimentación + artículo |
| Ingesta/validación de datos | `etl/` con fix de UA + chequeos de integridad |
| Feature engineering | `ml/features.py` (única fuente, evita skew) |
| Entrenamiento + experimentación | `ml/modeling/train_*` con MLflow tracking + baselines |
| Evaluación | métricas logueadas + `metrics.json` + `/api/modelo/info` |
| Registro/versionado | MLflow Model Registry + artefactos |
| Despliegue | endpoints `/api/predict/*` + panel dashboard |
| Monitoreo | Evidently drift report |
| Reproducibilidad | Docker compose + Makefile + CI + CCDS |

## Verificación

- [ ] `docker compose up -d` levanta db + api + dashboard + mlflow
- [ ] `make train` entrena los 3 modelos, visibles en MLflow (localhost:5001), genera `models/*.joblib` + `metrics.json`
- [ ] `curl /api/predict/*` devuelve predicciones válidas
- [ ] Dashboard muestra panel ML (verificar con Playwright)
- [ ] `make monitor` genera `reports/drift_report.html`
- [ ] `make test` / CI en verde
- [ ] Build limpio desde cero reproducible

## Riesgos

- Portal de Sonora inestable → fix de UA + caché local en `data/raw`.
- Alcance ambicioso (3 modelos + MLflow + Evidently): prioridad improcedente/clasificación primero, forecast después.
- MLflow comparte `c5i_db` (crea sus propias tablas); fallback: sqlite si causa fricción.
