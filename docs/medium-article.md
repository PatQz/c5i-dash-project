# Borrador: Artículo para Medium

> **Instrucciones de uso:** copiar este contenido a Medium. Las imágenes ya están insertadas como preview (archivos en `docs/img/`). En Medium súbelas de nuevo una por una en el mismo lugar (Medium no acepta rutas locales).

---

# De Excel a modelo desplegado: un pipeline MLOps sobre 860,000 llamadas del 911 en Sonora

*Cómo un dashboard de llamadas del C5i evolucionó a un pipeline completo de Ciencia de Datos, con tres modelos, MLflow, Evidently y Docker, desde la ingesta hasta el despliegue y el monitoreo.*

![Smartphone marcando el número 911](img/portada-911.jpg)
*Foto: Image Hunter / Pexels*

## El proyecto

El **C5i** (Centro de Control, Comando, Comunicación, Cómputo, Coordinación e Inteligencia) es el centro que centraliza la atención de emergencias en todo el estado de Sonora: cada llamada al 911 de los 72 municipios entra por sus operadores, que la clasifican y despachan a la corporación correspondiente. Como parte de la política de transparencia del estado, esas llamadas se publican en el [portal de datos abiertos](https://datos.sonora.gob.mx).

Este proyecto aplica un ciclo MLOps completo sobre ese conjunto de datos. En el primer semestre de 2026 son **más de 531,000 llamadas procedentes y 327,000 improcedentes**.

El punto de partida fue un dashboard exploratorio de estos datos. La visualización describe qué ocurrió, pero no anticipa lo que sigue. El objetivo fue ir un paso más allá y responder preguntas con impacto operativo:

1. **¿Cuántas llamadas se recibirán el día siguiente?** → para planear los turnos de operadores
2. **¿Qué tipo de incidente reporta una llamada entrante?** → para enrutarla al área correspondiente
3. **¿Qué proporción de las llamadas de cada franja horaria es mal uso del servicio?** → porque en el trimestre con datos de ambos tipos de llamada, **más del 50% del volumen del 911 fue improcedente**

***Aclaración de alcance:*** *esto es una experimentación aplicada sobre datos abiertos, un prototipo académico, no un sistema real del C5i. Todo el código está en el repo y se puede reproducir.*

![El dashboard original: KPIs, evolución temporal, heatmap día por hora, perfil del reportante y mapa de municipios](img/dash-general.png)
*El punto de partida: el dashboard exploratorio que ya graficaba las 800,000+ llamadas.*

## Los datos (y sus obstáculos)

- **[Portal de Datos Abiertos de Sonora](https://datos.sonora.gob.mx/dataset/923b485b-515e-4fb9-a4ac-cccbeb88cc92):** llamadas procedentes 911, Q1+Q2 2026 (~531,495 registros)
- **[Portal de Datos Abiertos de Sonora](https://datos.sonora.gob.mx/dataset/19e5036d-dbe3-4e1d-b021-df5d47b6fb1f):** llamadas improcedentes 911, Q2 2026 (~327,633 registros)
- **[PhantomInsights/mexico-geojson](https://github.com/PhantomInsights/mexico-geojson):** geometría de los 72 municipios (72 features)

Los datos vienen en Excel crudo. El ETL los descarga del portal, los limpia y los carga a PostgreSQL. El primer problema digno de mención ocurrió en la ingesta: **el portal bloquea el User-Agent por defecto de `requests`**. La descarga fallaba con errores 403/500 y páginas HTML en lugar del Excel. Se resolvió enviando un User-Agent de navegador en las cabeceras HTTP, y con eso los 10 MB de datos descargan sin contratiempos.

La lección: la reproducibilidad también depende de fuentes externas hostiles. El ETL documenta este detalle para que `make etl` funcione sin intervención manual en cualquier entorno.

El segundo obstáculo fue la cobertura: el archivo de improcedentes del primer trimestre venía con la estructura movida (columnas y formato distintos al resto del dataset), así que quedó fuera de la carga. Consecuencia directa: **las improcedentes solo cubren Q2 (abr–jun)** mientras las procedentes cubren el semestre completo. Parecía un detalle menor de limpieza, pero terminó definiendo cómo se entrena y evalúa el estimador de mal uso — la cobertura dispareja entre tablas genera artefactos de evaluación que se retoman en la sección de metodología.

## La arquitectura

Todo corre en Docker Compose, cinco servicios:

![Diagrama de arquitectura: ETL carga a PostgreSQL, el trainer genera modelos, la API los sirve y el dashboard los consume](img/arquitectura.png)

- `db` — PostgreSQL 15
- `api-ubuntu` — FastAPI: consultas analíticas + endpoints de predicción
- `dashboard` — Dash/Plotly: exploración + panel de ML
- `mlflow` — tracking de experimentos + model registry
- `trainer` — entrena los modelos bajo demanda (`make train`)

El repo sigue la estructura de Cookiecutter Data Science v2 (adaptada a microservicios): `data/{raw,external,processed}`, `models/`, `reports/`, `ml/modeling/`.

## El ciclo MLOps, etapa por etapa

El recorrido completo que sigue cada llamada: los datos crudos se transforman en features, los features en modelos versionados, los modelos en endpoints, y los endpoints se vigilan. Así quedó cada etapa:

## Una sola fuente de verdad para los features

Todas las transformaciones viven en `ml/features.py`. Es la misma función que usa el trainer y la que usa la API al servir. Esto evita el *training-serving skew*, el problema clásico donde el modelo recibe features distintos en producción de los que vio en entrenamiento.

**Para el forecast** (regresión sobre la serie diaria de llamadas):
- `dia_semana`, `mes`, `dia_del_ano` → estacionalidad
- `lag_1`, `lag_7` → el mejor predictor de cuántas llamadas hay hoy es cuántas hubo ayer y el mismo día de la semana pasada
- `media_movil_7d` → el nivel reciente suavizado

**Para la clasificación de incidente:** `municipio`, `hora`, `dia_semana`, `sexo_reportante`. La intuición: la mezcla de incidentes cambia muchísimo entre Hermosillo (urbano) y municipios rurales, y de madrugada domina seguridad mientras que de día dominan servicios médicos.

**Para el estimador de mal uso:** solo `hora`, `dia_semana`, `mes`, y es restricción impuesta por los datos, no una decisión. Las tablas no comparten esquema (las improcedentes no traen municipio ni clasificación), así que solo quedan las features presentes en *ambas* y disponibles *al contestar la llamada*.

Lección de MLOps en la práctica: el modelo queda limitado por los datos que tendrás al predecir, no por los que quisieras tener.

## Entrenamiento con tracking en MLflow

`make train` levanta un contenedor `trainer` que entrena los tres modelos y registra cada corrida en MLflow: hiperparámetros, métricas, baseline y el modelo serializado. Los tres quedaron versionados en el Model Registry (`c5i-forecast`, `c5i-clasificacion`, `c5i-improcedente`).

![El experimento c5i-sonora-911 en MLflow: cada modelo registrado como run con sus métricas](img/mlflow.png)
*Los tres modelos versionados en MLflow: cada entrenamiento queda como un run con parámetros y métricas.*

Detalle de diseño: el tracking es *best-effort*: si MLflow no responde, el entrenamiento sigue y exporta los artefactos igual. El pipeline no debería depender de su propia infraestructura de observabilidad.

## Evaluación: demostrar que el modelo supera al azar

Cada modelo se evalúa contra una referencia ingenua: un modelo que no supera un baseline trivial no aporta valor.

- **Forecast** — split **temporal** (train ene–may / test jun). MAE **173.8** vs 325.7 del baseline de media móvil 7d, MAPE **5.7%** vs 10.4%.
- **Clasificación** — split aleatorio estratificado 80/20. Accuracy **0.587** vs 0.563 de la clase mayoritaria (~56%). F1-macro **0.262**.
- **Improcedente** — split aleatorio estratificado 80/20 **sobre Q2** (periodo común a ambas tablas). ROC-AUC **0.553** vs 0.5 del azar, recall **0.86** y calibración casi exacta.

Tres decisiones metodológicas definieron la evaluación:

- **Split temporal en el forecast (no aleatorio).** En series de tiempo, barajar los datos filtra información futura al entrenamiento (*leakage*). Train: ene–may, test: junio.
- **F1-macro en clasificación.** "Seguridad" concentra el 56% de las llamadas, así que el accuracy solo premia a la clase mayoritaria. F1-macro pondera todas las clases por igual: el 0.262 confirma que las minoritarias siguen siendo difíciles.
- **Entrenamiento en el periodo común (Q2) para el estimador de mal uso.** Las improcedentes solo cubren abr–jun. Con los 6 meses de procedentes el modelo aprendía el atajo "mes ≤ 3 → procedente" e inflaba su AUC a 0.77. Con procedentes de Q2 el AUC honesto es 0.55, pero las probabilidades quedan calibradas con precisión: media predicha 0.538 vs. observada 0.538.

## Despliegue: los modelos servidos

Los artefactos se exportan a `models/*.joblib` + `metrics.json`. La API los carga y sirve cuatro endpoints:

```
GET  /api/modelo/info                    → métricas y versiones
GET  /api/predict/forecast?dias=7        → historial + pronóstico recursivo
POST /api/predict/improcedente           → {hora, dia_semana, mes} → probabilidad
POST /api/predict/clasificacion          → {municipio, hora, dia_semana, sexo} → top-3
```

El forecast desplegado es **recursivo**: la predicción del día N se convierte en el lag del día N+1.

El componente más interactivo del despliegue es el panel de ML del dashboard: se mueve un slider de hora, se elige día y mes, y el modelo responde en vivo.

Para un sábado a las 20:00 de junio, el modelo estima **52.7% de probabilidad de improcedencia** contra una tasa real observada de 54.3% en esa misma franja, coherente con el patrón de mayor mal uso en noches de fin de semana.

El mismo panel incluye un heatmap día × hora que compara lo que el modelo predice contra la tasa real observada en los datos: que ambos mapas se vean casi iguales es una validación visual de que el modelo aprendió el patrón y no ruido.

![Swagger UI de la API con los endpoints de predicción](img/swagger.png)
*La API expone los modelos como endpoints REST documentados en /docs.*

![El panel PREDICCIÓN del dashboard: histórico y pronóstico de 14 días](img/dash-forecast.png)
*El forecast servido: histórico real (gris) contra el pronóstico recursivo (amarillo).*

![Widget interactivo: velocímetro de probabilidad y clasificador top-3](img/dash-widgets.png)
*El widget en vivo: sábado 20h, junio → 52.7% de probabilidad de mal uso, y abajo la tasa real observada (54.3%).*

![Heatmaps día por hora: lo que predice el modelo contra la tasa real](img/dash-heatmaps.png)
*Predicha (izquierda) vs. observada en los datos (derecha): que coincidan es la validación visual del modelo.*

## Monitoreo de drift con Evidently

`make monitor` corre Evidently comparando la distribución de las features del periodo de entrenamiento (ene–may) contra el más reciente (junio) y genera `reports/drift_report.html`.

Si el mundo se aleja de lo que el modelo aprendió (*data drift*) el reporte lo detecta.

![Reporte de data drift de Evidently](img/drift.png)
*El reporte de drift: compara la distribución de cada feature entre el periodo de entrenamiento y el mes más reciente.*

## Hallazgos principales

- **Los tres modelos superan su baseline.** El forecast reduce el error ~47% frente a la media móvil (MAPE 5.7% vs 10.4%). El estimador de mal uso reproduce el patrón temporal real casi celda por celda (correlación 0.96), con probabilidades calibradas al punto (media predicha = observada).
- **Más de la mitad de las llamadas al 911 en Q2 fueron improcedentes.** El 38% agregado mezcla 6 meses de procedentes con solo 3 de improcedentes. Sobre el periodo comparable, la magnitud del mal uso es aún mayor — y sustenta campañas de concientización en las franjas de mayor incidencia.
- **Las limitaciones también son resultados.** El estimador solo tiene 3 features por el esquema disjunto, y su AUC honesto de 0.55 muestra que no discrimina llamadas individuales: su valor es estimar la tasa por franja. Descubrir que el AUC 0.77 original estaba inflado por la cobertura dispareja es probablemente la lección MLOps más valiosa del proyecto.

## Limitaciones, declaradas

- **El detector discrimina poco a nivel llamada** (AUC honesto ~0.55): con solo hora y día de la semana, una broma y una emergencia de sábado por la noche son estadísticamente casi iguales. Funciona como estimador de tasa por franja (correlación 0.96 contra lo observado). Para filtrar llamadas individuales harían falta features compartidas más ricas (municipio, motivo).
- El periodo cubierto es de **6 meses**: no hay estacionalidad anual, ni feriados, ni clima.
- **Esquemas disjuntos** entre procedentes e improcedentes (ya descrito arriba).
- El monitoreo es **entre periodos**, no streaming. El ETL recrea las tablas completas.
- La fuente puede tener **sesgos de captura**: el Q1 de improcedentes fue excluido por inconsistencias de estructura.
- El forecast es estatal agregado. Un modelo por municipio necesitaría más historia por serie.

## Cómo reproducirlo

```bash
git clone https://github.com/PatQz/c5i-dash-project.git
cd c5i-dash-project
cp .env.example .env       # credenciales de PostgreSQL
make db && make etl        # base de datos + descarga/carga
make up                    # API + dashboard + MLflow
make train                 # entrena los 3 modelos
make monitor               # reporte de drift
```

- Dashboard → http://localhost:8050
- API/Swagger → http://localhost:8000/docs
- MLflow → http://localhost:5001

Como capa adicional de reproducibilidad, cada push ejecuta tests unitarios (`pytest tests/`) y el build completo de Docker en GitHub Actions: el repositorio se valida automáticamente en cada cambio.

## Cierre

La diferencia entre "un notebook que entrena un modelo" y "una solución MLOps" no es el algoritmo, es todo lo demás: features en una sola fuente, evaluación contra baselines, split temporal correcto, tracking, artefactos versionados, serving desacoplado y monitoreo.

Todas esas piezas quedaron en este repo, y se levantan con dos comandos.

**Repositorio:** https://github.com/PatQz/c5i-dash-project

---
*Proyecto desarrollado para la materia "Ciencia de Datos y sus Metodologías", Maestría en Ciencia de Datos.*
