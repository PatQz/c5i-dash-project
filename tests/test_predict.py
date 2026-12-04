"""Tests de ml/modeling/predict.py — contrato de inferencia usado por la API."""
import numpy as np
import pandas as pd
from sklearn.dummy import DummyClassifier, DummyRegressor

from ml.modeling.predict import (
    forecast_proximos,
    predecir_clasificacion,
    predecir_improcedente,
)


def _artefacto_binario():
    X = pd.DataFrame({"hora": range(24), "dia_semana": [0] * 24, "mes": [6] * 24})
    y = (X["hora"] > 18).astype(int)
    clf = DummyClassifier(strategy="prior").fit(X, y)
    return {"pipeline": clf, "version": "test"}


def test_predecir_improcedente_devuelve_probabilidad():
    out = predecir_improcedente(_artefacto_binario(), hora=20, dia_semana=5, mes=6)
    assert 0.0 <= out["probabilidad_improcedente"] <= 1.0
    assert isinstance(out["es_improcedente"], bool)


def test_predecir_clasificacion_topk():
    X = pd.DataFrame({
        "municipio": ["HERMOSILLO"] * 10,
        "hora": range(10),
        "dia_semana": [1] * 10,
        "sexo_reportante": ["Masculino"] * 10,
    })
    y = ["Seguridad"] * 7 + ["Médicos"] * 3
    clf = DummyClassifier(strategy="prior").fit(X, y)
    out = predecir_clasificacion({"pipeline": clf}, "hermosillo", 12, 1, "masculino")
    assert len(out["predicciones"]) >= 1
    assert out["predicciones"][0]["clasificacion"] == "Seguridad"


def test_forecast_proximos_recursivo():
    # El dummy predice siempre 100; verifica la mecánica recursiva de fechas
    reg = DummyRegressor(strategy="constant", constant=100.0)
    reg.fit(pd.DataFrame([[0] * 6] * 5), [100] * 5)
    art = {"pipeline": reg}
    preds = forecast_proximos(art, [90, 91, 92, 93, 94, 95, 96],
                              pd.Timestamp("2026-06-30"), dias=3)
    assert len(preds) == 3
    assert preds[0]["fecha"] == "2026-07-01"
    assert all(p["prediccion"] >= 0 for p in preds)
