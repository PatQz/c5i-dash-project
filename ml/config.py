"""
config.py — Configuración central del pipeline de ML (estilo CCDS v2).

Única fuente de verdad para rutas, conexión a la base de datos y constantes
del experimento. Tanto el entrenamiento (trainer) como el serving (api)
importan estas rutas para no divergir.
"""
import os
from pathlib import Path

# --- Rutas del proyecto (estructura Cookiecutter Data Science v2) ------------
PROJ_ROOT = Path(__file__).resolve().parents[1]

DATA_DIR = PROJ_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"           # Excel originales del portal de Sonora
EXTERNAL_DIR = DATA_DIR / "external" # GeoJSON de municipios
PROCESSED_DIR = DATA_DIR / "processed"

MODELS_DIR = PROJ_ROOT / "models"    # Artefactos exportados para serving (*.joblib)
REPORTS_DIR = PROJ_ROOT / "reports"  # Reportes de monitoreo (Evidently)
FIGURES_DIR = REPORTS_DIR / "figures"

# --- Base de datos ------------------------------------------------------------
# En el entrenamiento dentro de compose, DB_HOST=db; en local, localhost.
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_USER = os.getenv("DB_USER", os.getenv("POSTGRES_USER", "admin"))
DB_PASSWORD = os.getenv("DB_PASSWORD", os.getenv("POSTGRES_PASSWORD", "password123"))
DB_NAME = os.getenv("DB_NAME", os.getenv("POSTGRES_DB", "c5i_db"))

DATABASE_URL = f"postgresql+psycopg://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:5432/{DB_NAME}"

# --- MLflow -------------------------------------------------------------------
MLFLOW_TRACKING_URI = os.getenv("MLFLOW_TRACKING_URI", "http://localhost:5001")
EXPERIMENT_NAME = "c5i-sonora-911"

# --- Experimento --------------------------------------------------------------
RANDOM_STATE = 42
MODEL_VERSION = "1.0.0"
