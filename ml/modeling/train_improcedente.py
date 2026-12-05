"""
train_improcedente.py — Modelo 3: estimador de tasa de mal uso del 911.

Pregunta de negocio: para una franja horaria dada, ¿qué fracción de las
llamadas entrantes suele ser mal uso del 911 (bromas, improcedentes)?
Utilidad: orientar campañas de concientización y turnos hacia las
franjas/horas de mayor mal uso. NO es un filtro por llamada: con las
features compartidas entre tablas las llamadas individuales son casi
indistinguibles (AUC ~0.55 dentro del periodo común) — el valor del modelo
está en estimar la TASA de mal uso por franja (correlación ~0.97 contra las
tasas observadas).

RESTRICCIÓN DE DISEÑO (lección clave de MLOps): las tablas de procedentes e
improcedentes tienen ESQUEMAS Y COBERTURA DISTINTOS — las improcedentes
solo traen fecha, hora y motivo, y solo cubren Q2 (abr-jun) del periodo.

Al entrenar con los 6 meses de procedentes el modelo aprende el atajo
"mes <= 3 -> procedente seguro", que infla el AUC de evaluación (~0.77)
con meses donde las improcedentes ni siquiera existen, y su prior queda
desfasado de la tasa real de mal uso. Por eso las procedentes se filtran al
rango de fechas cubierto por las improcedentes: así la proporción de clases
del entrenamiento refleja la tasa real del periodo (~55% mal uso en Q2) y
las probabilidades salen calibradas sin necesidad de sample weights.
"""
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline

from ml.config import RANDOM_STATE
from ml.features import FEATURES_IMPROCEDENTE, preparar_features_improcedente

PARAMS = {"max_iter": 300, "learning_rate": 0.1, "max_depth": 6, "random_state": RANDOM_STATE}


def train(df_procedentes: pd.DataFrame, df_improcedentes: pd.DataFrame) -> dict:
    """Entrena el clasificador binario procedente (0) vs improcedente (1)."""
    # Las improcedentes solo cubren parte del periodo; restringir las
    # procedentes al mismo rango para que el prior del entrenamiento sea la
    # tasa real de mal uso del periodo y la evaluación sea honesta.
    fechas_imp = pd.to_datetime(df_improcedentes["fecha"])
    f_ini, f_fin = fechas_imp.min(), fechas_imp.max()
    mask = pd.to_datetime(df_procedentes["fecha"]).between(f_ini, f_fin)
    df_procedentes = df_procedentes[mask]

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

    pipe = Pipeline([("clf", HistGradientBoostingClassifier(**PARAMS))])
    pipe.fit(X_train, y_train)

    prob = pipe.predict_proba(X_test)[:, 1]
    pred = (prob >= 0.5).astype(int)

    return {
        "artifact_name": "improcedente",
        "model": pipe,
        "params": {
            **PARAMS,
            "periodo": f"{f_ini.date()} a {f_fin.date()} (cobertura improcedentes)",
            "balanceo": "ninguno: el prior de Q2 (~55% mal uso) ya es la tasa real",
        },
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
