"""
predict.py — Lógica de inferencia compartida (estilo CCDS v2).

La API (api/main.py) monta este paquete y usa estas funciones para servir
predicciones. Mantiene el código de inferencia en UN solo lugar: las mismas
transformaciones que validó el entrenamiento son las que corre la API.

Un "artefacto" es el dict exportado por train_all.py:
    {"pipeline": <sklearn Pipeline/estimator>, "features": [...],
     "version": str, "trained_at": str}
serializado con joblib en models/<nombre>.joblib.
"""
import json
import os

import joblib
import pandas as pd

from ml.features import FEATURES_FORECAST, features_forecast_proximos


def cargar_modelos(models_dir: str) -> dict:
    """Carga todos los artefactos .joblib disponibles en models/."""
    modelos = {}
    if not os.path.isdir(models_dir):
        return modelos
    for nombre in ("forecast", "clasificacion", "improcedente"):
        ruta = os.path.join(models_dir, f"{nombre}.joblib")
        if os.path.exists(ruta):
            modelos[nombre] = joblib.load(ruta)
    return modelos


def cargar_metrics(models_dir: str) -> dict:
    ruta = os.path.join(models_dir, "metrics.json")
    if not os.path.exists(ruta):
        return {}
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def predecir_improcedente(artefacto: dict, hora: int, dia_semana: int, mes: int) -> dict:
    """Probabilidad de que una llamada sea improcedente (0-1)."""
    X = pd.DataFrame(
        [{"hora": hora, "dia_semana": dia_semana, "mes": mes}]
    )
    prob = float(artefacto["pipeline"].predict_proba(X)[0, 1])
    return {
        "probabilidad_improcedente": round(prob, 4),
        "es_improcedente": bool(prob >= 0.5),
    }


def matriz_improcedente(artefacto: dict, mes: int) -> dict:
    """Matriz dia_semana (7) x hora (24) con la probabilidad de improcedente."""
    X = pd.DataFrame(
        [{"hora": h, "dia_semana": d, "mes": int(mes)} for d in range(7) for h in range(24)]
    )
    probs = artefacto["pipeline"].predict_proba(X)[:, 1]
    return {"matriz": [[round(float(p), 4) for p in fila] for fila in probs.reshape(7, 24)]}


def predecir_clasificacion(
    artefacto: dict, municipio: str, hora: int, dia_semana: int, sexo: str, top_k: int = 3
) -> dict:
    """Top-k clasificaciones más probables para la llamada."""
    X = pd.DataFrame(
        [
            {
                "municipio": str(municipio).strip().upper(),
                "hora": hora,
                "dia_semana": dia_semana,
                "sexo_reportante": str(sexo).strip().title(),
            }
        ]
    )
    probs = artefacto["pipeline"].predict_proba(X)[0]
    clases = artefacto["pipeline"].classes_
    top = sorted(zip(clases, probs), key=lambda t: t[1], reverse=True)[:top_k]
    return {
        "predicciones": [
            {"clasificacion": str(c), "probabilidad": round(float(p), 4)} for c, p in top
        ]
    }


def forecast_proximos(artefacto: dict, historial: list, ultima_fecha: pd.Timestamp, dias: int = 7) -> list:
    """
    Forecast recursivo: predice día a día; la predicción de cada día se
    incorpora al historial para calcular los lags del siguiente.

    historial: lista de totales diarios ordenados (último = más reciente).
    ultima_fecha: fecha del último total conocido.
    """
    historial = list(historial)
    salida = []
    for i in range(1, dias + 1):
        fecha = ultima_fecha + pd.Timedelta(days=i)
        fila = features_forecast_proximos(historial, fecha)
        X = pd.DataFrame([{k: fila[k] for k in FEATURES_FORECAST}])
        pred = float(artefacto["pipeline"].predict(X)[0])
        pred = max(pred, 0.0)  # el volumen no puede ser negativo
        salida.append({"fecha": str(fecha.date()), "prediccion": round(pred, 1)})
        historial.append(pred)
    return salida
