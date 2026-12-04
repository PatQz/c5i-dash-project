"""
train_forecast.py — Modelo 1: pronóstico del volumen diario de llamadas.

Pregunta de negocio: ¿cuántas llamadas procedentes llegarán cada día?
Utilidad: planeación de turnos y dimensionamiento de operadores del C5i.

Enfoque: la serie diaria se convierte en un problema de regresión tabular
con features de calendario + rezagos. Se evalúa con SPLIT TEMPORAL
(entrenar con enero–mayo, probar con junio): barajar una serie de tiempo
introduciría leakage (predecir el pasado con información del futuro).

Baseline de referencia: media móvil de 7 días. Si el modelo no supera al
baseline, no aporta valor — comparación explícita en las métricas.
"""
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error

from ml.config import RANDOM_STATE
from ml.features import (
    FEATURES_FORECAST,
    TARGET_FORECAST,
    construir_features_forecast,
    serie_diaria,
)

# Día de corte del split temporal: todo lo >= a esta fecha es el "futuro" de prueba
CORTE_TEST = "2026-06-01"

PARAMS = {"max_iter": 300, "learning_rate": 0.08, "max_depth": 6, "random_state": RANDOM_STATE}


def _mape(y_true, y_pred) -> float:
    y_true = np.asarray(y_true, dtype=float)
    mask = y_true != 0
    return float(np.mean(np.abs((y_true[mask] - np.asarray(y_pred)[mask]) / y_true[mask])) * 100)


def _metricas(y_true, y_pred) -> dict:
    return {
        "mae": float(mean_absolute_error(y_true, y_pred)),
        "rmse": float(np.sqrt(mean_squared_error(y_true, y_pred))),
        "mape_pct": _mape(y_true, y_pred),
    }


def train(df_llamadas: pd.DataFrame) -> dict:
    """
    Entrena el modelo de forecast a partir de llamadas procedentes crudas
    (columnas: fecha, ...). Devuelve modelo + métricas + params.
    """
    serie = serie_diaria(df_llamadas)
    df = construir_features_forecast(serie)

    # --- Split temporal: NO aleatorio. El test es el "futuro" (junio 2026). ---
    train_df = df[df["fecha"] < CORTE_TEST]
    test_df = df[df["fecha"] >= CORTE_TEST]

    X_train, y_train = train_df[FEATURES_FORECAST], train_df[TARGET_FORECAST]
    X_test, y_test = test_df[FEATURES_FORECAST], test_df[TARGET_FORECAST]

    modelo = HistGradientBoostingRegressor(**PARAMS)
    modelo.fit(X_train, y_train)

    # --- Baseline: media móvil de 7 días (predicción ingenua) ---------------
    pred_modelo = modelo.predict(X_test)
    pred_baseline = test_df["media_movil_7d"].to_numpy()

    return {
        "artifact_name": "forecast",
        "model": modelo,
        "params": PARAMS,
        "metrics": _metricas(y_test, pred_modelo),
        "baseline": _metricas(y_test, pred_baseline),
        "extra": {
            "train_dias": len(train_df),
            "test_dias": len(test_df),
            "corte_test": CORTE_TEST,
            "rango_serie": [str(serie["fecha"].min().date()), str(serie["fecha"].max().date())],
        },
    }
