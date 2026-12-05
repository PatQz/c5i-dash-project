# Evidencia del modelo desplegado

[← Volver al README](../README.md)

Este documento reúne evidencias del funcionamiento de los tres modelos desplegados detrás de la API (`api-ubuntu`, `localhost:8000`). Las respuestas JSON mostradas son salidas reales capturadas el 5 de diciembre de 2026, con los modelos en la versión `1.0.0` registrada en `models/metrics.json`.

Para reproducirlas:

```bash
make up          # levanta db + api + dashboard + mlflow
make train       # si models/*.joblib no existen aún
```

## 1. Versiones y métricas del despliegue

```bash
curl http://localhost:8000/api/modelo/info
```

Devuelve los tres artefactos cargados (`forecast`, `clasificacion`, `improcedente`) con sus métricas de evaluación, params y baselines — el mismo contenido de `models/metrics.json` versionado en el repo.

## 2. Forecast de volumen (regresión)

```bash
curl "http://localhost:8000/api/predict/forecast?dias=7&historico_dias=3"
```

```json
{
  "historico": [
    {"fecha": "2026-06-28", "llamadas": 3842},
    {"fecha": "2026-06-29", "llamadas": 2754},
    {"fecha": "2026-06-30", "llamadas": 2620}
  ],
  "predicciones": [
    {"fecha": "2026-07-01", "prediccion": 2471.3},
    {"fecha": "2026-07-02", "prediccion": 2417.9},
    {"fecha": "2026-07-03", "prediccion": 2586.3},
    {"fecha": "2026-07-04", "prediccion": 2927.4},
    {"fecha": "2026-07-05", "prediccion": 3908.7},
    {"fecha": "2026-07-06", "prediccion": 3052.3},
    {"fecha": "2026-07-07", "prediccion": 2793.6}
  ],
  "metricas": {"mae": 173.76, "rmse": 207.67, "mape_pct": 5.66}
}
```

El pronóstico es recursivo: la predicción del día N alimenta los lags del día N+1. Captura visual en `img/dash-forecast.png` (histórico gris + pronóstico amarillo).

## 3. Estimador de tasa de mal uso (clasificación binaria)

```bash
curl -X POST http://localhost:8000/api/predict/improcedente \
  -H "Content-Type: application/json" \
  -d '{"hora": 20, "dia_semana": 5, "mes": 6}'
```

```json
{"probabilidad_improcedente": 0.5271, "es_improcedente": true}
```

**Validación contra la tasa observada** — la misma franja (sábado 20h, junio) consultada sobre los datos reales:

```bash
curl "http://localhost:8000/api/improcedente-tasa?hora=20&dia_semana=5&mes=6"
```

```json
{"procedentes": 738, "improcedentes": 876, "tasa": 0.5428}
```

El modelo estima 52.7% donde los datos observan 54.3% de mal uso — la calibración por periodo común (Q2) funciona. A nivel matriz completa: media predicha 0.538 vs. media observada 0.538, correlación celda a celda 0.96. Capturas en `img/dash-widgets.png` (velocímetro) e `img/dash-heatmaps.png` (predicho vs. observado).

## 4. Clasificador de tipo de incidente (multiclase)

```bash
curl -X POST http://localhost:8000/api/predict/clasificacion \
  -H "Content-Type: application/json" \
  -d '{"municipio": "HERMOSILLO", "hora": 20, "dia_semana": 5, "sexo": "Masculino"}'
```

```json
{
  "predicciones": [
    {"clasificacion": "Seguridad", "probabilidad": 0.4254},
    {"clasificacion": "Servicios Y Asistencia Pública", "probabilidad": 0.2417},
    {"clasificacion": "Médicos", "probabilidad": 0.2172}
  ]
}
```

## 5. Evidencia visual complementaria

| Captura | Qué evidencia |
|---|---|
| `img/swagger.png` | Los 4 endpoints documentados en Swagger UI (`/docs`) |
| `img/dash-forecast.png` | Forecast servido en el dashboard |
| `img/dash-widgets.png` | Velocímetro de mal uso + clasificador top-3 respondiendo en vivo |
| `img/dash-heatmaps.png` | Matriz predicha vs. tasa observada (calibración visual) |
| `img/mlflow.png` | Experimento `c5i-sonora-911` con los runs versionados |
| `img/drift.png` | Reporte Evidently de monitoreo (`make monitor`) |
