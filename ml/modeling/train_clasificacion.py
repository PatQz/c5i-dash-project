"""
train_clasificacion.py — Modelo 2: clasificación del tipo de incidente.

Pregunta de negocio: dada una llamada entrante, ¿qué `clasificacion` tendrá?
Utilidad: anticipar el tipo de emergencia para enrutar al operador correcto.

Features (justificación):
- municipio: la mezcla de incidentes difiere entre zona urbana (Hermosillo,
  más seguridad) y municipios rurales (más asistencia/servicios).
- hora: la distribución cambia por franja (madrugada = seguridad/alteraciones,
  día = médicos y servicios públicos).
- dia_semana: patrón semanal de la demanda.
- sexo_reportante: el perfil demográfico se correlaciona con la clasificación
  (el endpoint /api/perfil-demografico ya cruza sexo × clasificación).

Las categóricas van por un OrdinalEncoder dentro del Pipeline: así el
preprocesamiento viaja junto al modelo en el .joblib y el serving no puede
divergir del entrenamiento. handle_unknown=-1 tolera valores nuevos.

Desbalance: "Seguridad" ~56% del total → accuracy sola engaña. Se reporta
F1-macro (cada clase pesa igual) y el baseline de clase mayoritaria.
"""
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OrdinalEncoder

from ml.config import RANDOM_STATE
from ml.features import (
    CAT_COLS_CLASIFICACION,
    FEATURES_CLASIFICACION,
    TARGET_CLASIFICACION,
)

# Clases con menos de este umbral de ejemplos se agrupan como "Otros":
# un modelo no puede aprender una categoría con un puñado de ejemplos.
UMBRAL_CLASE_RARA = 2000

PARAMS = {"max_iter": 300, "learning_rate": 0.1, "max_depth": 8, "random_state": RANDOM_STATE}


def _construir_pipeline() -> Pipeline:
    pre = ColumnTransformer(
        [
            (
                "cat",
                OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1),
                CAT_COLS_CLASIFICACION,
            )
        ],
        remainder="passthrough",
    )
    return Pipeline(
        [("prep", pre), ("clf", HistGradientBoostingClassifier(**PARAMS))]
    )


def train(df_llamadas: pd.DataFrame) -> dict:
    """Entrena el clasificador multiclase desde llamadas procedentes crudas."""
    df = df_llamadas.copy()
    fechas = pd.to_datetime(df["fecha"])
    df["dia_semana"] = fechas.dt.dayofweek
    df["hora"] = pd.to_numeric(df["hora"], errors="coerce")
    df["municipio"] = df["municipio"].astype(str).str.strip().str.upper()
    df["sexo_reportante"] = df["sexo_reportante"].astype(str).str.strip().str.title()
    df[TARGET_CLASIFICACION] = df[TARGET_CLASIFICACION].astype(str).str.strip().str.title()

    df = df.dropna(subset=FEATURES_CLASIFICACION + [TARGET_CLASIFICACION])

    # Agrupar clases raras como "Otros"
    conteos = df[TARGET_CLASIFICACION].value_counts()
    clases_raras = conteos[conteos < UMBRAL_CLASE_RARA].index
    df.loc[df[TARGET_CLASIFICACION].isin(clases_raras), TARGET_CLASIFICACION] = "Otros"

    X, y = df[FEATURES_CLASIFICACION], df[TARGET_CLASIFICACION]
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=RANDOM_STATE, stratify=y
    )

    pipe = _construir_pipeline()
    pipe.fit(X_train, y_train)
    pred = pipe.predict(X_test)

    # Baseline: predecir siempre la clase mayoritaria
    baseline_acc = float(y_test.value_counts(normalize=True).iloc[0])

    return {
        "artifact_name": "clasificacion",
        "model": pipe,
        "params": {**PARAMS, "umbral_clase_rara": UMBRAL_CLASE_RARA},
        "metrics": {
            "accuracy": float(accuracy_score(y_test, pred)),
            "f1_macro": float(f1_score(y_test, pred, average="macro")),
        },
        "baseline": {"accuracy_clase_mayoritaria": baseline_acc},
        "extra": {
            "n_ejemplos": len(df),
            "n_clases": int(y.nunique()),
            "clases": sorted(y.unique().tolist()),
        },
    }
