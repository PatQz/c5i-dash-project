"""Tests de ml/features.py — la única fuente de verdad del feature engineering."""
import pandas as pd
import pytest

from ml.features import (
    FEATURES_FORECAST,
    FEATURES_IMPROCEDENTE,
    construir_features_forecast,
    features_forecast_proximos,
    preparar_features_improcedente,
    serie_diaria,
)


def _llamadas(fechas):
    return pd.DataFrame({"fecha": fechas})


def test_serie_diaria_agrega_por_dia():
    df = _llamadas(["2026-01-01", "2026-01-01", "2026-01-02"])
    serie = serie_diaria(df)
    assert len(serie) == 2
    assert serie.loc[serie["fecha"] == "2026-01-01", "total_llamadas"].iloc[0] == 2
    assert serie.loc[serie["fecha"] == "2026-01-02", "total_llamadas"].iloc[0] == 1


def test_features_forecast_lags_sin_leakage():
    # 10 días consecutivos, 100 llamadas/día
    fechas = pd.date_range("2026-01-01", periods=10).tolist()
    serie = serie_diaria(_llamadas(fechas))
    serie["total_llamadas"] = range(100, 110)

    df = construir_features_forecast(serie)
    # Los primeros 7 días no tienen lag_7 → se descartan
    assert len(df) == 3
    fila = df.iloc[-1]  # día 2026-01-10 (total=109)
    assert fila["lag_1"] == 108          # total de ayer
    assert fila["lag_7"] == 102          # total hace 7 días
    # media de los 7 días previos (102..108) — sin incluir el día actual
    assert fila["media_movil_7d"] == pytest.approx(105.0)
    assert list(df[FEATURES_FORECAST].columns) == FEATURES_FORECAST


def test_features_forecast_proximos_iguala_entrenamiento():
    # La fila de serving debe tener exactamente las mismas columnas que en training
    fila = features_forecast_proximos([100, 101, 102, 103, 104, 105, 106],
                                      pd.Timestamp("2026-06-08"))
    assert list(fila.keys()) == FEATURES_FORECAST
    assert fila["lag_1"] == 106
    assert fila["lag_7"] == 100
    assert fila["media_movil_7d"] == pytest.approx(103.0)
    assert fila["dia_semana"] == 0  # 2026-06-08 es lunes


def test_preparar_features_improcedente():
    df = preparar_features_improcedente(
        pd.DataFrame({"fecha": ["2026-06-08"], "hora": [20]})
    )
    assert list(df.columns) == ["fecha", "hora", "dia_semana", "mes"]
    assert df.iloc[0]["dia_semana"] == 0
    assert df.iloc[0]["mes"] == 6
