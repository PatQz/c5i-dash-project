"""
features.py — Ingeniería de características (estilo CCDS v2).

ÚNICA fuente de verdad para la transformación de datos crudos a features.
El entrenamiento (ml/modeling/train_*.py) y el serving (api/main.py) usan
estas mismas funciones para evitar "training-serving skew" (que el modelo
reciba features distintas en producción de las que vio en entrenamiento).
"""
import pandas as pd

# ----------------------------------------------------------------------------
# Listas canónicas de features por modelo. El orden importa: el pipeline de
# sklearn espera las columnas exactamente así.
# ----------------------------------------------------------------------------

# Forecast: serie diaria de volumen. Features de calendario + lags.
FEATURES_FORECAST = ["dia_semana", "mes", "dia_del_ano", "lag_1", "lag_7", "media_movil_7d"]
TARGET_FORECAST = "total_llamadas"

# Clasificación de incidente: qué tipo de emergencia es la llamada.
FEATURES_CLASIFICACION = ["municipio", "hora", "dia_semana", "sexo_reportante"]
TARGET_CLASIFICACION = "clasificacion"
CAT_COLS_CLASIFICACION = ["municipio", "sexo_reportante"]

# Improcedente: solo features disponibles al entrar la llamada y presentes
# en AMBAS tablas (procedentes e improcedentes tienen esquemas distintos).
FEATURES_IMPROCEDENTE = ["hora", "dia_semana", "mes"]
TARGET_IMPROCEDENTE = "es_improcedente"


def agregar_features_calendario(df: pd.DataFrame, col_fecha: str = "fecha") -> pd.DataFrame:
    """Deriva dia_semana (0=lunes), mes y dia_del_ano a partir de una fecha."""
    df = df.copy()
    fechas = pd.to_datetime(df[col_fecha])
    df["dia_semana"] = fechas.dt.dayofweek
    df["mes"] = fechas.dt.month
    df["dia_del_ano"] = fechas.dt.dayofyear
    return df


def serie_diaria(df_llamadas: pd.DataFrame, col_fecha: str = "fecha") -> pd.DataFrame:
    """Agrega llamadas a nivel día: una fila por fecha con total_llamadas."""
    serie = (
        df_llamadas.assign(fecha=pd.to_datetime(df_llamadas[col_fecha]).dt.normalize())
        .groupby("fecha")
        .size()
        .reset_index(name=TARGET_FORECAST)
        .sort_values("fecha")
        .reset_index(drop=True)
    )
    return serie


def construir_features_forecast(serie: pd.DataFrame) -> pd.DataFrame:
    """
    Añade features de calendario y rezagos (lags) a la serie diaria.

    - lag_1: llamadas de ayer (autocorrelación inmediata).
    - lag_7: llamadas del mismo día la semana pasada (estacionalidad semanal).
    - media_movil_7d: promedio de los 7 días anteriores (nivel reciente).

    Los primeros 7 días quedan sin lags y se eliminan (dropna).
    IMPORTANTE: los lags usan .shift() — solo información del pasado, sin leakage.
    """
    df = agregar_features_calendario(serie, "fecha")
    df["lag_1"] = df[TARGET_FORECAST].shift(1)
    df["lag_7"] = df[TARGET_FORECAST].shift(7)
    # shift(1) adentro del rolling para no incluir el día actual (sería leakage)
    df["media_movil_7d"] = df[TARGET_FORECAST].shift(1).rolling(7).mean()
    return df.dropna().reset_index(drop=True)


def features_forecast_proximos(historial: list, fecha_prediccion: pd.Timestamp) -> dict:
    """
    Construye UNA fila de features para pronosticar `fecha_prediccion` dado el
    historial reciente de totales diarios (lista ordenada, último = más reciente).

    Se usa en serving (forecast recursivo) y debe producir exactamente las
    mismas columnas que construir_features_forecast.
    """
    return {
        "dia_semana": fecha_prediccion.dayofweek,
        "mes": fecha_prediccion.month,
        "dia_del_ano": fecha_prediccion.dayofyear,
        "lag_1": historial[-1] if len(historial) >= 1 else None,
        "lag_7": historial[-7] if len(historial) >= 7 else None,
        "media_movil_7d": sum(historial[-7:]) / min(len(historial), 7) if historial else None,
    }


def preparar_features_improcedente(df: pd.DataFrame, col_fecha: str = "fecha") -> pd.DataFrame:
    """Extrae hora, dia_semana y mes — las únicas features comunes a ambas tablas."""
    df = df.copy()
    fechas = pd.to_datetime(df[col_fecha])
    df["dia_semana"] = fechas.dt.dayofweek
    df["mes"] = fechas.dt.month
    return df
