"""
train_improcedente.py — Modelo 3: detector de llamada improcedente.

Pregunta de negocio: al entrar una llamada, ¿qué probabilidad hay de que sea
mal uso del 911 (bromas, llamadas improcedentes)? Utilidad: orientar
campañas de concientización hacia las franjas/horas de mayor mal uso.

RESTRICCIÓN DE DISEÑO (lección clave de MLOps): las tablas de procedentes e
improcedentes tienen ESQUEMAS DISTINTOS — las improcedentes solo traen
fecha, hora y motivo. El modelo solo puede usar features presentes en ambas
clases y disponibles en el momento de la predicción: hora, dia_semana, mes.

Con solo 3 features el rendimiento esperado es modesto (AUC ~0.6-0.7):
eso es un hallazgo documentado, no un defecto del pipeline.

Se usa sample_weight balanceado para que la clase mayoritaria no domine
el aprendizaje, aunque el desbalance es moderado (~38% positivos).
"""
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.utils.class_weight import compute_sample_weight

from ml.config import RANDOM_STATE
from ml.features import FEATURES_IMPROCEDENTE, preparar_features_improcedente

PARAMS = {"max_iter": 300, "learning_rate": 0.1, "max_depth": 6, "random_state": RANDOM_STATE}


def train(df_procedentes: pd.DataFrame, df_improcedentes: pd.DataFrame) -> dict:
    """Entrena el clasificador binario procedente (0) vs improcedente (1)."""
    df_p = preparar_features_improcedente(df_procedentes)[FEATURES_IMPROCEDENTE]
    df_p["y"] = 0
    df_i = preparar_features_improcedente(df_improcedentes)[FEATURES_IMPROCEDENTE]
    df_i["y"] = 1

    df = pd.concat([df_p, df_i], ignore_index=True).dropna()
    df["hora"] = df["hora"].astype(int)

    X, y = df[FEATURES_IMPROCEDENTE], df["y"]
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=RANDOM_STATE, stratify=y
    )

    pesos = compute_sample_weight("balanced", y_train)

    pipe = Pipeline([("clf", HistGradientBoostingClassifier(**PARAMS))])
    pipe.fit(X_train, y_train, clf__sample_weight=pesos)

    prob = pipe.predict_proba(X_test)[:, 1]
    pred = (prob >= 0.5).astype(int)

    return {
        "artifact_name": "improcedente",
        "model": pipe,
        "params": {**PARAMS, "balanceo": "sample_weight_balanced"},
        "metrics": {
            "roc_auc": float(roc_auc_score(y_test, prob)),
            "f1": float(f1_score(y_test, pred)),
            "precision": float(precision_score(y_test, pred)),
            "recall": float(recall_score(y_test, pred)),
        },
        "baseline": {
            # Baseline ingenuo: asignar a todo la tasa global de improcedencia
            "tasa_global_improcedente": float(df["y"].mean()),
            "roc_auc_azar": 0.5,
        },
        "extra": {
            "n_ejemplos": len(df),
            "n_procedentes": int((df["y"] == 0).sum()),
            "n_improcedentes": int((df["y"] == 1).sum()),
        },
    }
