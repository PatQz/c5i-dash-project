# Pipeline MLOps

[← Volver al README](../README.md)

Este documento describe cómo el proyecto aplica cada etapa del ciclo de vida de MLOps sobre el caso de las llamadas de emergencia 911 del C5i de Sonora.

## Marco del proyecto

Se trata de una **experimentación aplicada** (prototipo académico) sobre datos abiertos reales del [portal de datos de Sonora](https://datos.sonora.gob.mx), no es un sistema en operación del C5i. El objetivo es demostrar un ciclo MLOps completo y reproducible: de datos crudos a modelos versionados, desplegados y monitoreados.

## Estructura (Cookiecutter Data Science v2, adaptada)

```
ml/                       # Paquete de modelado
├── config.py             # Rutas (data/, models/, reports/), conexión DB, constantes
├── features.py           # Ingeniería de características: ÚNICA fuente de verdad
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
| **Improcedente** | ¿Qué tasa de mal uso tiene cada franja horaria? → concientización | `hora`, `dia_semana`, `mes` (únicas columnas comunes a ambas tablas) | `es_improcedente` | `HistGradientBoostingClassifier`, entrenado solo con el periodo común a ambas tablas (Q2) |

**Por qué Gradient Boosting (sklearn):** captura relaciones no lineales e interacciones (p.ej. "sábado de noche" ≠ "martes de mañana"), no requiere escalado de features y rinde bien en datasets tabulares chicos/medianos.

**Por qué esas variables:** se eligieron por (a) señal de dominio, el patrón horario/semanal del 911 es fuerte y el municipio cambia la mezcla de incidentes; y (b) disponibilidad en el momento de la predicción. El modelo 3 ilustra la restricción: las improcedentes solo traen `fecha`, `hora`, `motivo`, así que solo se puede predecir con lo que ambas clases comparten.

## Etapas MLOps → implementación

| Etapa | Implementación | Evidencia |
|---|---|---|
| **Definición del problema** | README + hipótesis por modelo (arriba) | `README.md` |
| **Ingesta de datos** | `etl/` descarga Excel del portal + GeoJSON → PostgreSQL | `make etl`, `data/raw/` |
| **Feature engineering** | `ml/features.py`: única fuente para train y serving (evita *training-serving skew*) | `ml/features.py` |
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
- **Baselines:** cada modelo reporta su baseline; si no lo supera, el modelo no aporta:
  - forecast vs. media móvil 7d
  - clasificación vs. clase mayoritaria (accuracy ingenuo ~56%)
  - improcedente vs. azar (ROC-AUC = 0.5)

## Nota: el desbalance de clases era un artefacto de cobertura

El KPI del dashboard dice "38.1% improcedentes", pero esa cifra compara 6 meses de procedentes contra solo 3 meses de improcedentes: la tabla de improcedentes **solo cubre Q2 (abr–jun)**. En el periodo donde ambas tablas existen, la tasa real de mal uso es **~54.7%** (327,633 improcedentes vs. 271,417 procedentes en Q2); durante ese trimestre la mayoría de las llamadas al 911 fue mal uso.

Esto tenía dos consecuencias en el modelo 3:

1. **El AUC quedaba inflado.** Entrenado con los 6 meses, el modelo aprendía el atajo "mes ≤ 3 → procedente seguro": un tercio del test era clasificable gratis con meses donde las improcedentes ni siquiera existen. El AUC reportado era 0.77; dentro de Q2, donde el modelo realmente opera, es **~0.55**.
2. **Las probabilidades salían descalibradas.** Con `sample_weight balanceado` sobre el prior distorsionado (~38%), el modelo sobreestimaba la tasa de mal uso ~11 puntos (media predicha 0.65 vs. 0.54 observada en junio).

**La corrección:** `train_improcedente.py` filtra las procedentes al rango de fechas cubierto por las improcedentes y no usa pesos. Resultado: media predicha 0.538 vs. 0.538 observada (sesgo ≈ 0), correlación celda-a-celda 0.96. El modelo queda calibrado por construcción porque su prior de entrenamiento ES la tasa real del periodo.

Consecuencia honesta aceptada: el AUC ~0.55 significa que el modelo **no discrimina llamadas individuales** (con hora y día no hay cómo separar una broma de una emergencia). Su valor es como **estimador de la tasa de mal uso por franja horaria** — que es exactamente como lo usa el dashboard (heatmap y velocímetro muestran riesgo de la franja, no veredicto por llamada).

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

**Ejemplo concreto (las 3:00 AM):** la celda de "concentración" es fría porque llegan pocas llamadas improcedentes (hay pocas llamadas en general). Pero la celda de "tasa observada" puede ser caliente: de las pocas llamadas que entran a esa hora, gran parte son bromas o colgadas. Uno es "dónde hay más cantidad", el otro "dónde hay más riesgo proporcional".

El par predicho-vs-observado del panel ML es la validación visual del serving: que ambos mapas coincidan demuestra que el modelo reprodujo el patrón real.

## Limitaciones (declaradas)

- Solo ~6 meses de datos → no hay estacionalidad anual ni features externas (feriados, clima).
- El modelo de improcedentes usa solo 3 features por el esquema disjunto de las tablas → discrimina poco a nivel llamada (AUC ~0.55); su uso real es estimar tasas por franja (ver nota de cobertura arriba).
- El ETL recrea las tablas en cada corrida → el monitoreo compara periodos históricos, no streaming en tiempo real.
- El portal de Sonora puede tener errores de publicación (el archivo de improcedentes de Q1 era una copia del de procedentes; fue excluido).
