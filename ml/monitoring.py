"""
monitoring.py — Monitoreo de data drift con Evidently (etapa de monitoreo MLOps).

Compara la distribución de las features entre el periodo de entrenamiento
(enero–mayo 2026) y el periodo más reciente (junio 2026). Si el mundo real
se aleja de lo que el modelo vio en entrenamiento, sus predicciones se
degradan — este reporte es la evidencia de monitoreo del proyecto.

Salida: reports/drift_report.html (interactivo, abrible en navegador).

Uso:  python -m ml.monitoring   (o `make monitor`, que lo corre en Docker)
"""
import pandas as pd
from sqlalchemy import create_engine

from ml.config import DATABASE_URL, REPORTS_DIR
from ml.features import preparar_features_improcedente

# Evidently cambió su API entre versiones; se soportan ambas rutas de import.
try:
    from evidently import Report
    from evidently.presets import DataDriftPreset
except ImportError:  # API < 0.6
    from evidently.report import Report
    from evidently.metric_preset import DataDriftPreset

CORTE = "2026-06-01"


def main() -> None:
    engine = create_engine(DATABASE_URL)

    print("=== Leyendo datos para monitoreo ===")
    df = pd.read_sql(
        "SELECT fecha, hora FROM llamadas_c5i_procedentes", engine
    )
    df = preparar_features_improcedente(df)
    df["fecha"] = pd.to_datetime(df["fecha"])

    referencia = df[df["fecha"] < CORTE][["hora", "dia_semana", "mes"]]
    actual = df[df["fecha"] >= CORTE][["hora", "dia_semana", "mes"]]
    print(f"   referencia (ene–may): {len(referencia):,} | actual (jun): {len(actual):,}")

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    ruta = REPORTS_DIR / "drift_report.html"

    reporte = Report(metrics=[DataDriftPreset()])
    resultado = reporte.run(reference_data=referencia, current_data=actual)
    resultado.save_html(str(ruta))
    print(f"✔ Reporte de drift guardado en {ruta}")


if __name__ == "__main__":
    main()
