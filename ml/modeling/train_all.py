"""
train_all.py — Orquestador del entrenamiento de los 3 modelos.

Para cada modelo:
  1. Lee los datos desde PostgreSQL (tablas cargadas por el ETL).
  2. Entrena y evalúa contra un baseline explícito.
  3. Registra el experimento en MLflow (params, métricas, modelo) si el
     tracking server está disponible — el pipeline NO depende de MLflow
     para funcionar, lo que lo hace reproducible incluso sin el server.
  4. Exporta el artefacto a models/<nombre>.joblib para serving y
     actualiza models/metrics.json (evidencia de evaluación versionable).

Uso:  python -m ml.modeling.train_all   (o `make train`, que lo corre en Docker)
"""
import json
from datetime import datetime, timezone

import joblib
import pandas as pd
from sqlalchemy import create_engine

from ml.config import (
    DATABASE_URL,
    EXPERIMENT_NAME,
    MLFLOW_TRACKING_URI,
    MODEL_VERSION,
    MODELS_DIR,
)
from ml.modeling import train_clasificacion, train_forecast, train_improcedente


def _mlflow_log(resultado: dict, run_name: str) -> None:
    """Loguea params, métricas, baseline y el modelo a MLflow (best-effort)."""
    try:
        import mlflow
        import mlflow.sklearn

        mlflow.set_tracking_uri(MLFLOW_TRACKING_URI)
        mlflow.set_experiment(EXPERIMENT_NAME)
        with mlflow.start_run(run_name=run_name):
            mlflow.log_params(resultado["params"])
            mlflow.log_metrics(
                {f"test_{k}": v for k, v in resultado["metrics"].items()}
            )
            mlflow.log_metrics(
                {f"baseline_{k}": v for k, v in resultado["baseline"].items()}
            )
            mlflow.log_dict(resultado["extra"], "extra.json")
            # MLflow 3.x serializa sklearn con skops por defecto y marca
            # TreePredictor de HistGradientBoosting como "untrusted";
            # cloudpickle evita esa validación (el modelo es de fuente propia).
            mlflow.sklearn.log_model(
                resultado["model"],
                name="model",
                serialization_format="cloudpickle",
                registered_model_name=f"c5i-{resultado['artifact_name']}",
            )
        print(f"   ✔ Run registrado en MLflow: {run_name}")
    except Exception as e:
        # El tracking es infraestructura de apoyo: si MLflow no responde,
        # el entrenamiento y la exportación de artefactos continúan igual.
        print(f"   ⚠ MLflow no disponible ({e}); se continúa sin tracking.")


def _exportar(resultado: dict, metrics: dict) -> None:
    """Guarda el artefacto .joblib y acumula sus métricas para metrics.json."""
    nombre = resultado["artifact_name"]
    artefacto = {
        "pipeline": resultado["model"],
        "version": MODEL_VERSION,
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }
    joblib.dump(artefacto, MODELS_DIR / f"{nombre}.joblib")
    metrics["modelos"][nombre] = {
        "archivo": f"{nombre}.joblib",
        "version": MODEL_VERSION,
        "params": resultado["params"],
        "metricas": resultado["metrics"],
        "baseline": resultado["baseline"],
        "extra": resultado["extra"],
    }
    print(f"   ✔ Artefacto exportado: models/{nombre}.joblib")


def main() -> None:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    engine = create_engine(DATABASE_URL)

    print("=== Leyendo datos desde PostgreSQL ===")
    df_proc = pd.read_sql("SELECT fecha, hora, municipio, sexo_reportante, clasificacion "
                          "FROM llamadas_c5i_procedentes", engine)
    df_improc = pd.read_sql("SELECT fecha, hora FROM llamadas_c5i_improcedentes", engine)
    print(f"   procedentes: {len(df_proc):,} | improcedentes: {len(df_improc):,}")

    metrics = {
        "version": MODEL_VERSION,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "modelos": {},
    }

    entrenamientos = [
        ("forecast", lambda: train_forecast.train(df_proc)),
        ("clasificacion", lambda: train_clasificacion.train(df_proc)),
        ("improcedente", lambda: train_improcedente.train(df_proc, df_improc)),
    ]

    for nombre, fn in entrenamientos:
        print(f"\n=== Entrenando modelo: {nombre} ===")
        resultado = fn()
        print(f"   métricas: {resultado['metrics']}")
        print(f"   baseline: {resultado['baseline']}")
        _mlflow_log(resultado, run_name=f"{nombre}-v{MODEL_VERSION}")
        _exportar(resultado, metrics)

    with open(MODELS_DIR / "metrics.json", "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2, ensure_ascii=False)
    print(f"\n✔ Entrenamiento completo. Métricas en models/metrics.json")


if __name__ == "__main__":
    main()
