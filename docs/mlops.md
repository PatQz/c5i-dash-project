# Pipeline MLOps

[← Volver al README](../README.md)

Este documento describe cómo el proyecto aplica cada etapa del ciclo de vida de MLOps sobre el caso de las llamadas de emergencia 911 del C5i de Sonora.

## Marco del proyecto

Se trata de una **experimentación aplicada** (prototipo académico) sobre datos abiertos reales del [portal de datos de Sonora](https://datos.sonora.gob.mx) — no es un sistema en operación del C5i. El objetivo es demostrar un ciclo MLOps completo y reproducible: de datos crudos a modelos versionados, desplegados y monitoreados.

## Estructura (Cookiecutter Data Science v2, adaptada)

```
ml/                       # Paquete de modelado
├── config.py             # Rutas (data/, models/, reports/), conexión DB, constantes
├── features.py           # Ingeniería de características — ÚNICA fuente de verdad
├── modeling/
│   ├── train_forecast.py       # Modelo 1: pronóstico de volumen diario
│   ├── train_clasificacion.py  # Modelo 2: tipo de incidente (multiclase)
│   ├── train_improcedente.py   # Modelo 3: llamada improcedente (binario)
│   ├── predict.py              # Inferencia compartida trainer ↔ API
│   └── train_all.py            # Orquesta: entrena, loguea a MLflow, exporta
├── monitoring.py         # Reporte de data drift (Evidently)
├── Dockerfile            # Imagen del trainer
└── Dockerfile.mlflow     # Imagen del tracking server
```

## Los 3 modelos y la justificación de sus variables

| Modelo | Pregunta de negocio | Features (X) | Target (y) | Algoritmo |
|---|---|---|---|---|
| **Forecast** | ¿Cuántas llamadas llegarán cada día? → turnos de operadores | `dia_semana`, `mes`, `dia_del_ano`, `lag_1`, `lag_7`, `media_movil_7d` | `total_llamadas` | `HistGradientBoostingRegressor` |
| **Clasificación** | ¿Qué tipo de incidente es? → enrutamiento | `municipio`, `hora`, `dia_semana`, `sexo_reportante` | `clasificacion` | `HistGradientBoostingClassifier` + `OrdinalEncoder` en Pipeline |
| **Improcedente** | ¿Probabilidad de mal uso del 911? → concientización | `hora`, `dia_semana`, `mes` (únicas columnas comunes a ambas tablas) | `es_improcedente` | `HistGradientBoostingClassifier` + sample_weight balanceado |

**Por qué Gradient Boosting (sklearn):** captura relaciones no lineales e interacciones (p.ej. "sábado de noche" ≠ "martes de mañana"), no requiere escalado de features y rinde bien en datasets tabulares chicos/medianos.

**Por qué esas variables:** se eligieron por (a) señal de dominio — el patrón horario/semanal del 911 es fuerte y el municipio cambia la mezcla de incidentes; y (b) disponibilidad en el momento de la predicción. El modelo 3 ilustra la restricción: las improcedentes solo traen `fecha`, `hora`, `motivo`, así que solo se puede predecir con lo que ambas clases comparten.

## Etapas MLOps → implementación

| Etapa | Implementación | Evidencia |
|---|---|---|
| **Definición del problema** | README + hipótesis por modelo (arriba) | `README.md` |
| **Ingesta de datos** | `etl/` descarga Excel del portal + GeoJSON → PostgreSQL | `make etl`, `data/raw/` |
| **Feature engineering** | `ml/features.py` — única fuente para train y serving (evita *training-serving skew*) | `ml/features.py` |
| **Entrenamiento** | `ml/modeling/train_*.py` orquestados por `train_all.py` | `make train` |
| **Evaluación** | Métricas vs **baseline explícito** (media móvil / clase mayoritaria / azar) | `models/metrics.json`, MLflow UI |
| **Tracking** | MLflow: params, métricas y artefactos por run; experimento `c5i-sonora-911` | http://localhost:5001 |
| **Registro/versionado** | `registered_model_name="c5i-<modelo>"` en MLflow + `MODEL_VERSION` en `ml/config.py` | MLflow Model Registry |
| **Despliegue** | Artefactos `models/*.joblib` servidos por FastAPI + panel en dashboard | `/api/predict/*`, dashboard |
| **Monitoreo** | Evidently `DataDriftPreset` comparando periodo de entrenamiento vs. reciente | `reports/drift_report.html` (`make monitor`) |
| **Reproducibilidad** | Docker Compose + Makefile + CI (GitHub Actions) + tests | `make up`, `make test` |

## Evaluación: diseño de los splits

- **Forecast → split temporal** (`CORTE_TEST = 2026-06-01`): entrena ene–may, evalúa junio. En series de tiempo el split aleatorio produce *leakage*: el modelo vería datos de "después" para predecir "antes".
- **Clasificación e improcedente → split aleatorio estratificado 80/20**: cada fila es una llamada independiente; `stratify` preserva la proporción de clases.
- **Baselines:** cada modelo reporta su baseline — si no lo supera, el modelo no aporta:
  - forecast vs. media móvil 7d
  - clasificación vs. clase mayoritaria (accuracy ingenuo ~56%)
  - improcedente vs. azar (ROC-AUC = 0.5)

## Comandos

```bash
make train      # docker compose --profile ml run --rm trainer
                #   → entrena los 3 modelos, loguea a MLflow, exporta models/*.joblib + metrics.json
make monitor    #   → reports/drift_report.html (Evidently)
make mlflow     # muestra http://localhost:5001
make test       # pytest tests/
```

## Endpoints de serving

| Endpoint | Método | Descripción |
|---|---|---|
| `/api/modelo/info` | GET | Versiones, métricas y baselines registrados |
| `/api/predict/forecast?dias=7` | GET | Historial reciente + pronóstico recursivo |
| `/api/predict/improcedente` | POST | `{hora, dia_semana, mes}` → probabilidad |
| `/api/predict/clasificacion` | POST | `{municipio, hora, dia_semana, sexo}` → top-3 clases |

## Nota: los tres heatmaps de improcedentes NO son lo mismo

El dashboard tiene tres heatmaps día × hora que se parecen pero miden cosas distintas:

| Heatmap | Qué cuenta | Pregunta que responde |
|---|---|---|
| **Concentración Horaria** (vista IMPROCEDENTE) | Número de llamadas improcedentes | ¿En qué momentos *llegan más* llamadas de mal uso? (volumen) |
| **Tasa observada** (panel ML, derecha) | `improcedentes ÷ total` | ¿Qué *fracción* de las llamadas de ese momento son mal uso? |
| **Predicha por el modelo** (panel ML, izquierda) | Probabilidad del modelo | ¿Qué aprendió el modelo? Debe verse igual que la observada. |

**Ejemplo concreto — las 3:00 AM:** la celda de "concentración" es fría porque llegan pocas llamadas improcedentes (hay pocas llamadas en general). Pero la celda de "tasa observada" puede ser caliente: de las pocas llamadas que entran a esa hora, gran parte son bromas o colgadas. Uno es "dónde hay más cantidad", el otro "dónde hay más riesgo proporcional".

El par predicho-vs-observado del panel ML es la validación visual del serving: que ambos mapas coincidan demuestra que el modelo reprodujo el patrón real.

## Limitaciones (declaradas)

- Solo ~6 meses de datos → no hay estacionalidad anual ni features externas (feriados, clima).
- El modelo de improcedentes usa solo 3 features por el esquema disjunto de las tablas → rendimiento modesto esperado; se reporta como hallazgo.
- El ETL recrea las tablas en cada corrida → el monitoreo compara periodos históricos, no streaming en tiempo real.
- El portal de Sonora puede tener sesgos de captura (el Q1 de improcedentes fue excluido por inconsistencias de estructura).
