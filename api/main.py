from fastapi import FastAPI, HTTPException, Query
import os
import pandas as pd
from sqlalchemy import create_engine, text
import json
import requests
from pydantic import BaseModel
from dotenv import load_dotenv

# Lógica de inferencia compartida con el entrenamiento (ml/modeling/predict.py).
# El paquete ml/ llega a este contenedor por el volumen ./ml:/app/ml y PYTHONPATH=/app.
from ml.modeling.predict import (
    cargar_metrics,
    cargar_modelos,
    forecast_proximos,
    matriz_improcedente,
    predecir_clasificacion,
    predecir_improcedente,
)

# Carga las variables del archivo .env si se ejecuta localmente
load_dotenv()

app = FastAPI(title="API C5i Sonora", description="API unificada de llamadas C5i")

# Leer variables estrictamente del entorno sin credenciales quemadas por seguridad
DB_HOST = os.getenv("DB_HOST")
DB_USER = os.getenv("DB_USER")
DB_PASSWORD = os.getenv("DB_PASSWORD")
DB_NAME = os.getenv("DB_NAME")

# Validación opcional pero recomendada para asegurar que existan las variables
if not all([DB_HOST, DB_USER, DB_PASSWORD, DB_NAME]):
    faltantes = [k for k, v in {"DB_HOST": DB_HOST, "DB_USER": DB_USER, "DB_PASSWORD": DB_PASSWORD, "DB_NAME": DB_NAME}.items() if not v]
    raise ValueError(f"Faltan variables de entorno para la conexión a la base de datos: {', '.join(faltantes)}")

DATABASE_URL = f"postgresql+psycopg://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:5432/{DB_NAME}"
engine = create_engine(DATABASE_URL)

os.makedirs("data/external", exist_ok=True)
geojson_path = "data/external/sonora_municipios.geojson"
if not os.path.exists(geojson_path):
    url = "https://raw.githubusercontent.com/PhantomInsights/mexico-geojson/refs/heads/main/2023/states/Sonora.json"

    try:
        res = requests.get(url, timeout=15)
        if res.status_code == 200:
            with open(geojson_path, "w", encoding="utf-8") as f:
                f.write(res.text)
        else:
            print(f"No se pudo descargar el GeoJSON. Código HTTP: {res.status_code}")
    except requests.RequestException as e:
        print(f"No se pudo descargar el GeoJSON: {e}")

# Caché del GeoJSON en memoria; se recarga solo si el archivo cambia en disco
_geojson_cache = {"mtime": None, "data": None}

# --- Modelos de ML (artefactos exportados por `make train` en models/) --------
MODELS_DIR = os.getenv("MODELS_DIR", "models")
MODELOS = cargar_modelos(MODELS_DIR)


def _modelo_o_503(nombre: str) -> dict:
    """Devuelve el artefacto o 503 si aún no se entrena (make train).

    Carga perezosa: si el modelo no estaba al arrancar, re-escanea models/
    para poder servirlo sin reiniciar el contenedor tras `make train`.
    """
    if nombre not in MODELOS:
        MODELOS.update(cargar_modelos(MODELS_DIR))
    if nombre not in MODELOS:
        raise HTTPException(
            status_code=503,
            detail=f"Modelo '{nombre}' no disponible. Ejecuta `make train` para entrenarlo.",
        )
    return MODELOS[nombre]

def cargar_geojson():
    mtime = os.path.getmtime(geojson_path)
    if _geojson_cache["mtime"] != mtime:
        with open(geojson_path, "r", encoding="utf-8") as f:
            _geojson_cache["data"] = json.load(f)
        _geojson_cache["mtime"] = mtime
    return _geojson_cache["data"]

@app.get("/")
def home():
    return {"message": "API C5i Sonora Unificada en línea"}

@app.get("/api/clasificaciones")
def get_clasificaciones(municipio: str = None):
    try:
        query = "SELECT DISTINCT clasificacion FROM llamadas_c5i_procedentes WHERE clasificacion IS NOT NULL"
        params = {}

        if municipio and municipio != "TODOS":
            query += " AND municipio = :municipio"
            params["municipio"] = municipio

        query += " ORDER BY clasificacion ASC;"
        
        with engine.connect() as conn:
            result = conn.execute(text(query), params)
            clasificaciones = [row[0] for row in result if row[0]]
        return {"clasificaciones": clasificaciones}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/municipios")
def get_municipios():
    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT DISTINCT municipio FROM llamadas_c5i_procedentes WHERE municipio IS NOT NULL ORDER BY municipio ASC;"))
            municipios = [row[0] for row in result if row[0]]
        return {"municipios": municipios}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/resumen-diario")
def get_resumen_diario(municipio: str = None, fecha_inicio: str = None, fecha_fin: str = None):
    try:
        query = """
            SELECT CAST(fecha AS VARCHAR) as fecha, municipio, clasificacion, COUNT(*) as cantidad
            FROM llamadas_c5i_procedentes
            WHERE 1=1
        """
        params = {}

        if municipio and municipio != "TODOS":
            query += " AND municipio = :municipio"
            params["municipio"] = municipio
            
        if fecha_inicio:
            query += " AND fecha >= :fecha_inicio"
            params["fecha_inicio"] = fecha_inicio
            
        if fecha_fin:
            query += " AND fecha <= :fecha_fin"
            params["fecha_fin"] = fecha_fin
            
        # Agrupamos por todos los campos seleccionados para que coincida con el SELECT
        query += " GROUP BY fecha, municipio, clasificacion ORDER BY fecha ASC;"
        
        with engine.connect() as conn:
            df = pd.read_sql(text(query), conn, params=params)
        return {"total_registros": len(df), "data": df.to_dict(orient='records')}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# NUEVOS ENDPOINTS ANALÍTICOS

@app.get("/api/analisis-horario")
def get_analisis_horario(municipio: str = None, fecha_inicio: str = None, fecha_fin: str = None,
                         clasificaciones: list[str] | None = Query(None)):
    try:
        query = """
            SELECT hora, EXTRACT(DOW FROM fecha) as dia_semana, COUNT(*) as cantidad
            FROM llamadas_c5i_procedentes
            WHERE hora IS NOT NULL
        """
        params = {}

        if municipio and municipio != "TODOS":
            query += " AND municipio = :municipio"
            params["municipio"] = municipio

        if clasificaciones:
            query += " AND clasificacion = ANY(:clasificaciones)"
            params["clasificaciones"] = clasificaciones

        if fecha_inicio:
            query += " AND fecha >= :fecha_inicio"
            params["fecha_inicio"] = fecha_inicio
            
        if fecha_fin:
            query += " AND fecha <= :fecha_fin"
            params["fecha_fin"] = fecha_fin
            
        query += " GROUP BY hora, dia_semana ORDER BY dia_semana, hora;"
        with engine.connect() as conn:
            df = pd.read_sql(text(query), conn, params=params)
        return {"data": df.to_dict(orient='records')}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/top-clasificaciones")
def get_top_clasificaciones(municipio: str = None, fecha_inicio: str = None, fecha_fin: str = None):
    try:
        query = """
            SELECT clasificacion, COUNT(*) as cantidad
            FROM llamadas_c5i_procedentes
            WHERE clasificacion IS NOT NULL
        """
        params = {}

        if municipio and municipio != "TODOS":
            query += " AND municipio = :municipio"
            params["municipio"] = municipio
        
        if fecha_inicio:
            query += " AND fecha >= :fecha_inicio"
            params["fecha_inicio"] = fecha_inicio
            
        if fecha_fin:
            query += " AND fecha <= :fecha_fin"
            params["fecha_fin"] = fecha_fin
            
        query += " GROUP BY clasificacion ORDER BY cantidad DESC LIMIT 10;"
        with engine.connect() as conn:
            df = pd.read_sql(text(query), conn, params=params)
        return {"data": df.to_dict(orient='records')}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/analisis-sexo")
def get_analisis_sexo(municipio: str = None, fecha_inicio: str = None, fecha_fin: str = None,
                      clasificaciones: list[str] | None = Query(None)):
    try:
        query = """
            SELECT COALESCE(NULLIF(TRIM(sexo_reportante), ''), 'Sin Especificar') as sexo_reportante, COUNT(*) as cantidad
            FROM llamadas_c5i_procedentes
            WHERE 1=1
        """
        params = {}

        if municipio and municipio != "TODOS":
            query += " AND municipio = :municipio"
            params["municipio"] = municipio

        if clasificaciones:
            query += " AND clasificacion = ANY(:clasificaciones)"
            params["clasificaciones"] = clasificaciones

        if fecha_inicio:
            query += " AND fecha >= :fecha_inicio"
            params["fecha_inicio"] = fecha_inicio
            
        if fecha_fin:
            query += " AND fecha <= :fecha_fin"
            params["fecha_fin"] = fecha_fin
            
        query += " GROUP BY 1 ORDER BY cantidad DESC;"
        
        with engine.connect() as conn:
            df = pd.read_sql(text(query), conn, params=params)
            
        if not df.empty and 'sexo_reportante' in df.columns:
            # 1. Limpieza estándar de texto (eliminar espacios y estandarizar mayúsculas/minúsculas)
            df['sexo_reportante'] = df['sexo_reportante'].astype(str).str.strip().str.title()
            
            # 2. Mapeo para unificar todas las variantes indeseadas en una sola
            mapeo_sexo = {
                '': 'Sin Especificar',
                'Nan': 'Sin Especificar',
                'Sin Registros': 'Sin Especificar',
                'Sin Especificar': 'Sin Especificar'
            }
            df['sexo_reportante'] = df['sexo_reportante'].replace(mapeo_sexo)
            
            # 3. Re-agrupar por si existían registros separados con el mismo nombre normalizado y sumar sus cantidades
            df = df.groupby('sexo_reportante', as_index=False)['cantidad'].sum()
            
            # 4. Volver a ordenar de mayor a menor por cantidad
            df = df.sort_values(by='cantidad', ascending=False)

        return {"data": df.to_dict(orient='records')}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    
@app.get("/api/analisis-colonias-mal-uso")
def get_analisis_colonias_mal_uso(municipio: str = None, fecha_inicio: str = None, fecha_fin: str = None,
                                  clasificaciones: list[str] | None = Query(None)):
    try:
        query = """
            SELECT 
                INITCAP(TRIM(colonia)) as colonia, 
                SUM(1) as cantidad
            FROM llamadas_c5i_procedentes
            WHERE colonia IS NOT NULL 
              AND TRIM(colonia) != '' 
              AND UPPER(TRIM(colonia)) NOT IN ('SIN COLONIA', 'S/C', 'NA', 'N/A')
        """
        params = {}

        # Filtro dinámico de municipio
        if municipio and municipio != "TODOS":
            query += " AND municipio = :municipio"
            params["municipio"] = municipio

        if clasificaciones:
            query += " AND clasificacion = ANY(:clasificaciones)"
            params["clasificaciones"] = clasificaciones

        if fecha_inicio:
            query += " AND fecha >= :fecha_inicio"
            params["fecha_inicio"] = fecha_inicio

        if fecha_fin:
            query += " AND fecha <= :fecha_fin"
            params["fecha_fin"] = fecha_fin

        # Nota: quitamos 'tipo_llamada' del GROUP BY a menos que lo selecciones en el SELECT
        query += " GROUP BY INITCAP(TRIM(colonia)) ORDER BY cantidad DESC LIMIT 10;"
        
        with engine.connect() as conn:
            df = pd.read_sql(text(query), conn, params=params)
            
        return {"data": df.to_dict(orient='records')}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/estacionalidad-semanal")
def get_estacionalidad_semanal(municipio: str = None, fecha_inicio: str = None, fecha_fin: str = None,
                               clasificaciones: list[str] | None = Query(None)):
    try:
        query = """
            SELECT 
                CASE EXTRACT(DOW FROM fecha)
                    when 0 then 'Domingo'
                    when 1 then 'Lunes'
                    when 2 then 'Martes'
                    when 3 then 'Miércoles'
                    when 4 then 'Jueves'
                    when 5 then 'Viernes'
                    when 6 then 'Sábado'
                END as dia_semana_nombre,
                EXTRACT(DOW FROM fecha) as dow,
                COUNT(*) as cantidad
            FROM llamadas_c5i_procedentes
            WHERE fecha IS NOT NULL
        """
        params = {}

        if municipio and municipio != "TODOS":
            query += " AND municipio = :municipio"
            params["municipio"] = municipio

        if clasificaciones:
            query += " AND clasificacion = ANY(:clasificaciones)"
            params["clasificaciones"] = clasificaciones

        if fecha_inicio:
            query += " AND fecha >= :fecha_inicio"
            params["fecha_inicio"] = fecha_inicio
            
        if fecha_fin:
            query += " AND fecha <= :fecha_fin"
            params["fecha_fin"] = fecha_fin
            
        query += " GROUP BY dow, dia_semana_nombre ORDER BY dow;"
        with engine.connect() as conn:
            df = pd.read_sql(text(query), conn, params=params)
        return {"data": df.to_dict(orient='records')}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/perfil-demografico")
def get_perfil_demografico(municipio: str = None, fecha_inicio: str = None, fecha_fin: str = None):
    try:
        query = """
            SELECT COALESCE(NULLIF(TRIM(sexo_reportante), ''), 'Sin Especificar') as sexo_reportante, clasificacion, COUNT(*) as cantidad
            FROM llamadas_c5i_procedentes
            WHERE clasificacion IS NOT NULL
        """
        params = {}

        if municipio and municipio != "TODOS":
            query += " AND municipio = :municipio"
            params["municipio"] = municipio
        
        if fecha_inicio:
            query += " AND fecha >= :fecha_inicio"
            params["fecha_inicio"] = fecha_inicio
            
        if fecha_fin:
            query += " AND fecha <= :fecha_fin"
            params["fecha_fin"] = fecha_fin
            
        query += " GROUP BY 1, clasificacion ORDER BY cantidad DESC LIMIT 15;"
        with engine.connect() as conn:
            df = pd.read_sql(text(query), conn, params=params)
        return {"data": df.to_dict(orient='records')}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    

@app.get("/api/mapa-municipios")
def get_mapa_municipios(fecha_inicio: str = None, fecha_fin: str = None,
                        clasificaciones: list[str] | None = Query(None)):
    try:
        # Usamos INITCAP para que coincida con el formato de nombres del GeoJSON (ej. 'Hermosillo')
        query = """
            SELECT INITCAP(TRIM(municipio)) as municipio, COUNT(*) as cantidad
            FROM llamadas_c5i_procedentes
            WHERE municipio IS NOT NULL
        """
        params = {}

        if clasificaciones:
            query += " AND clasificacion = ANY(:clasificaciones)"
            params["clasificaciones"] = clasificaciones

        if fecha_inicio:
            query += " AND fecha >= :fecha_inicio"
            params["fecha_inicio"] = fecha_inicio
            
        if fecha_fin:
            query += " AND fecha <= :fecha_fin"
            params["fecha_fin"] = fecha_fin
        
        query += " GROUP BY INITCAP(TRIM(municipio));"
        
        with engine.connect() as conn:
            df = pd.read_sql(text(query), conn, params=params)

        return {
            "data": df.to_dict(orient='records'),
            "geojson": cargar_geojson()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    
@app.get("/api/improcedentes")
def get_llamadas_c5i_improcedentes(fecha_inicio: str = None, fecha_fin: str = None):
    try:
        query = """
            SELECT CAST(fecha AS DATE) AS fecha, hora, motivo_no_procedente, COUNT(*) AS cantidad
            FROM llamadas_c5i_improcedentes
            WHERE 1=1
        """
        params = {}
        
        # Filtro dinámico opcional por rango de fechas
        if fecha_inicio:
            query += " AND fecha >= :fecha_inicio"
            params["fecha_inicio"] = fecha_inicio
        if fecha_fin:
            query += " AND fecha <= :fecha_fin"
            params["fecha_fin"] = fecha_fin
            
        query += " GROUP BY CAST(fecha AS DATE), hora, motivo_no_procedente ORDER BY fecha;"
        
        with engine.connect() as conn:
            df = pd.read_sql(text(query), conn, params=params)
            
        # Convertir la columna fecha a string para evitar problemas de serialización JSON
        if not df.empty and 'fecha' in df.columns:
            df['fecha'] = df['fecha'].astype(str)
            
        return {"data": df.to_dict(orient='records')}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/kpis")
def get_kpis():
    """Indicadores globales para las tarjetas de resumen del dashboard."""
    try:
        with engine.connect() as conn:
            total_proc = conn.execute(text("SELECT COUNT(*) FROM llamadas_c5i_procedentes")).scalar()
            total_improc = conn.execute(text("SELECT COUNT(*) FROM llamadas_c5i_improcedentes")).scalar()
            dias = conn.execute(text("SELECT COUNT(DISTINCT CAST(fecha AS DATE)) FROM llamadas_c5i_procedentes")).scalar()

            top_mun = conn.execute(text("""
                SELECT INITCAP(TRIM(municipio)) AS municipio, COUNT(*) AS cantidad
                FROM llamadas_c5i_procedentes
                WHERE municipio IS NOT NULL
                GROUP BY 1 ORDER BY cantidad DESC LIMIT 1
            """)).fetchone()

            top_clas = conn.execute(text("""
                SELECT clasificacion, COUNT(*) AS cantidad
                FROM llamadas_c5i_procedentes
                WHERE clasificacion IS NOT NULL
                GROUP BY clasificacion ORDER BY cantidad DESC LIMIT 1
            """)).fetchone()

            hora_pico = conn.execute(text("""
                SELECT hora, COUNT(*) AS cantidad
                FROM llamadas_c5i_procedentes
                WHERE hora IS NOT NULL
                GROUP BY hora ORDER BY cantidad DESC LIMIT 1
            """)).fetchone()

            # La tasa de mal uso solo es comparable dentro del periodo que
            # cubren AMBAS tablas: las improcedentes no traen todo el año.
            rango = conn.execute(text(
                "SELECT MIN(CAST(fecha AS DATE)), MAX(CAST(fecha AS DATE)) "
                "FROM llamadas_c5i_improcedentes"
            )).fetchone()
            if rango and rango[0]:
                proc_periodo = conn.execute(text("""
                    SELECT COUNT(*) FROM llamadas_c5i_procedentes
                    WHERE CAST(fecha AS DATE) BETWEEN :f_ini AND :f_fin
                """), {"f_ini": rango[0], "f_fin": rango[1]}).scalar() or 0
                base = proc_periodo + (total_improc or 0)
                pct = round(100 * (total_improc or 0) / base, 1) if base else 0
            else:
                total = (total_proc or 0) + (total_improc or 0)
                pct = round(100 * (total_improc or 0) / total, 1) if total else 0

        total = (total_proc or 0) + (total_improc or 0)
        return {
            "total_llamadas": total,
            "total_procedentes": total_proc,
            "total_improcedentes": total_improc,
            "pct_improcedentes": pct,
            "promedio_diario": round((total_proc or 0) / dias) if dias else 0,
            "municipio_top": {"municipio": top_mun[0], "cantidad": top_mun[1]} if top_mun else None,
            "clasificacion_top": {"clasificacion": top_clas[0], "cantidad": top_clas[1]} if top_clas else None,
            "hora_pico": {"hora": hora_pico[0], "cantidad": hora_pico[1]} if hora_pico else None,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ============================================================================
# ENDPOINTS DE MACHINE LEARNING (modelos entrenados con `make train`)
# ============================================================================

class EntradaImprocedente(BaseModel):
    """Solo features disponibles al entrar la llamada (ver ml/features.py)."""
    hora: int          # 0-23
    dia_semana: int    # 0=lunes ... 6=domingo
    mes: int           # 1-12

class EntradaClasificacion(BaseModel):
    municipio: str
    hora: int
    dia_semana: int    # 0=lunes ... 6=domingo
    sexo: str          # ej. "Masculino", "Femenino", "Sin Especificar"

@app.get("/api/modelo/info")
def get_modelo_info():
    """Versiones, métricas de evaluación y baselines de los modelos entrenados."""
    metrics = cargar_metrics(MODELS_DIR)
    return {
        "modelos_disponibles": sorted(MODELOS.keys()),
        "metrics": metrics if metrics else "Ejecuta `make train` para generar models/metrics.json",
    }

@app.get("/api/predict/forecast")
def get_predict_forecast(dias: int = 7, historico_dias: int = 60):
    """
    Pronóstico recursivo de llamadas procedentes para los próximos `dias` días,
    junto con el historial reciente para graficar la continuidad de la serie.
    """
    artefacto = _modelo_o_503("forecast")
    try:
        with engine.connect() as conn:
            df = pd.read_sql(text("""
                SELECT CAST(fecha AS DATE) AS fecha, COUNT(*) AS total
                FROM llamadas_c5i_procedentes
                GROUP BY CAST(fecha AS DATE)
                ORDER BY fecha
            """), conn)

        df["fecha"] = pd.to_datetime(df["fecha"])
        historial = df["total"].tolist()
        ultima_fecha = df["fecha"].max()

        predicciones = forecast_proximos(artefacto, historial, ultima_fecha, dias=dias)

        historico = df.tail(historico_dias).assign(
            fecha=lambda d: d["fecha"].dt.strftime("%Y-%m-%d")
        )[["fecha", "total"]].rename(columns={"total": "llamadas"}).to_dict(orient="records")

        metrics = cargar_metrics(MODELS_DIR).get("modelos", {}).get("forecast", {})
        return {
            "historico": historico,
            "predicciones": predicciones,
            "metricas": metrics.get("metricas", {}),
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/predict/improcedente")
def post_predict_improcedente(entrada: EntradaImprocedente):
    """Probabilidad de que una llamada sea improcedente (mal uso del 911)."""
    artefacto = _modelo_o_503("improcedente")
    try:
        return predecir_improcedente(
            artefacto, hora=entrada.hora, dia_semana=entrada.dia_semana, mes=entrada.mes
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/improcedente-meses")
def get_improcedente_meses():
    """Meses que realmente tienen datos de improcedentes (la tabla no cubre todo el año)."""
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT DISTINCT EXTRACT(MONTH FROM CAST(fecha AS DATE))::int AS mes
                FROM llamadas_c5i_improcedentes
                WHERE fecha IS NOT NULL
                ORDER BY 1
            """)).fetchall()
        return {"meses": [r[0] for r in rows]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/improcedente-tasa-matriz")
def get_improcedente_tasa_matriz(mes: int = 6):
    """Tasa observada de improcedencia (improcedentes / total) por dia_semana x hora.

    dia_semana usa convención pandas: 0=lunes ... 6=domingo.
    Permite comparar la matriz PREDICHA por el modelo contra lo OBSERVADO en los datos.
    """
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("""
                WITH proc AS (
                    SELECT (EXTRACT(DOW FROM CAST(fecha AS DATE))::int + 6) % 7 AS dia_semana,
                           hora, COUNT(*) AS n
                    FROM llamadas_c5i_procedentes
                    WHERE EXTRACT(MONTH FROM CAST(fecha AS DATE)) = :mes
                    GROUP BY 1, 2
                ),
                improc AS (
                    SELECT (EXTRACT(DOW FROM CAST(fecha AS DATE))::int + 6) % 7 AS dia_semana,
                           hora, COUNT(*) AS n
                    FROM llamadas_c5i_improcedentes
                    WHERE EXTRACT(MONTH FROM CAST(fecha AS DATE)) = :mes
                    GROUP BY 1, 2
                )
                SELECT COALESCE(p.dia_semana, i.dia_semana) AS dia_semana,
                       COALESCE(p.hora, i.hora) AS hora,
                       COALESCE(p.n, 0) AS procedentes,
                       COALESCE(i.n, 0) AS improcedentes
                FROM proc p
                FULL OUTER JOIN improc i
                    ON p.dia_semana = i.dia_semana AND p.hora = i.hora
            """), {"mes": mes}).fetchall()

        matriz = [[None] * 24 for _ in range(7)]
        for dia, hora, n_proc, n_improc in rows:  # noqa: B007
            total = n_proc + n_improc
            if 0 <= dia < 7 and hora is not None and 0 <= int(hora) < 24 and total > 0:
                matriz[int(dia)][int(hora)] = round(n_improc / total, 4)
        return {"matriz": matriz}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/improcedente-tasa")
def get_improcedente_tasa(hora: int, dia_semana: int, mes: int):
    """Tasa observada (improcedentes / total) para UNA combinación día_semana × hora × mes.

    Misma convención que la matriz: dia_semana 0=lunes ... 6=domingo.
    Alimenta la comparación punto a punto del widget del velocímetro.
    """
    try:
        with engine.connect() as conn:
            row = conn.execute(text("""
                SELECT
                    (SELECT COUNT(*) FROM llamadas_c5i_procedentes
                     WHERE hora = :hora
                       AND (EXTRACT(DOW FROM CAST(fecha AS DATE))::int + 6) % 7 = :dia
                       AND EXTRACT(MONTH FROM CAST(fecha AS DATE)) = :mes) AS procedentes,
                    (SELECT COUNT(*) FROM llamadas_c5i_improcedentes
                     WHERE hora = :hora
                       AND (EXTRACT(DOW FROM CAST(fecha AS DATE))::int + 6) % 7 = :dia
                       AND EXTRACT(MONTH FROM CAST(fecha AS DATE)) = :mes) AS improcedentes
            """), {"hora": hora, "dia": dia_semana, "mes": mes}).fetchone()

        n_proc, n_improc = (row[0] or 0, row[1] or 0) if row else (0, 0)
        total = n_proc + n_improc
        return {
            "procedentes": n_proc,
            "improcedentes": n_improc,
            "tasa": round(n_improc / total, 4) if total > 0 else None,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/predict/improcedente-matriz")
def get_improcedente_matriz(mes: int = 6):
    """Matriz dia_semana x hora con la probabilidad de improcedente (mapa de calor)."""
    artefacto = _modelo_o_503("improcedente")
    try:
        return matriz_improcedente(artefacto, mes)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/predict/clasificacion")
def post_predict_clasificacion(entrada: EntradaClasificacion):
    """Top-3 tipos de incidente más probables para la llamada descrita."""
    artefacto = _modelo_o_503("clasificacion")
    try:
        return predecir_clasificacion(
            artefacto,
            municipio=entrada.municipio,
            hora=entrada.hora,
            dia_semana=entrada.dia_semana,
            sexo=entrada.sexo,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))