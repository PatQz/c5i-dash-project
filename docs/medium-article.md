# Borrador: Artículo para Medium

> **Instrucciones de uso:** copiar este contenido a Medium. Las imágenes ya están insertadas como preview (archivos en `docs/img/`); en Medium súbelas de nuevo una por una en el mismo lugar (Medium no acepta rutas locales).

---

# Del Excel al modelo en producción: armé un pipeline MLOps con 860,000 llamadas del 911 en Sonora

*Cómo convertí un dashboard de llamadas del C5i en un pipeline completo de Ciencia de Datos, con tres modelos, MLflow, Evidently y Docker, y con varios golpes en el camino.*

![Smartphone marcando el número 911](img/portada-911.jpg)
*Foto: Image Hunter / Pexels*

## 1. De qué va esto

Este proyecto aplica un ciclo MLOps completo sobre un dataset bastante interesante: las llamadas al 911 del C5i de Sonora (el centro que centraliza todas las emergencias del estado), publicadas como datos abiertos. En el primer semestre de 2026 son **más de 531,000 llamadas procedentes y 327,000 improcedentes**.

Ya tenía un dashboard que graficaba estos datos, pero un dashboard solo te dice "qué pasó". Yo quería que el proyecto respondiera preguntas más útiles:

![El dashboard original: KPIs, evolución temporal, heatmap día por hora, perfil del reportante y mapa de municipios](img/dash-general.png)
*El punto de partida: el dashboard exploratorio que ya graficaba las 800,000+ llamadas.*

1. **¿Cuántas llamadas van a llegar mañana?** → para planear turnos de operadores
2. **¿De qué tipo será esta llamada?** → para enrutarla al operador correcto
3. **¿Esta llamada que acaba de entrar es probablemente una broma o mal uso?** → porque resulta que en el trimestre con datos de ambos tipos, **más de la mitad de las llamadas al 911 fueron improcedentes**. Más de la mitad.

**Aviso honesto antes de seguir:** esto es una experimentación aplicada sobre datos abiertos, un prototipo académico, no un sistema real del C5i. Todo el código está en el repo y se puede reproducir.

## 2. Los datos (y la primera pelea)

| Fuente | Contenido | Registros |
|---|---|---|
| Portal de Datos Abiertos de Sonora | Llamadas procedentes 911, Q1+Q2 2026 | ~531,495 |
| Portal de Datos Abiertos de Sonora | Llamadas improcedentes 911, Q2 2026 | ~327,633 |
| PhantomInsights/mexico-geojson | Geometría de los 72 municipios | 72 features |

Los datos vienen en Excel crudo. Mi ETL los descarga, los limpia y los sube a PostgreSQL. Aquí va el primer golpe que me pareció digno de contar: **el portal bloquea el User-Agent por defecto de `requests`**. La descarga fallaba con errores 403/500 y páginas HTML en lugar del Excel, hasta que le puse un User-Agent de navegador y listo, descargó 10 MB sin quejarse.

Moraleja: la reproducibilidad también se pelea contra fuentes de datos hostiles. Si el docente corre `make etl` y falla, no es mi código, es el WAF del gobierno.

## 3. La arquitectura

Todo corre en Docker Compose, cinco servicios:

![Diagrama de arquitectura: ETL carga a PostgreSQL, el trainer genera modelos, la API los sirve y el dashboard los consume](img/arquitectura.png)

| Servicio | Qué hace |
|---|---|
| `db` | PostgreSQL 15 |
| `api-ubuntu` | FastAPI, consultas analíticas + endpoints de predicción |
| `dashboard` | Dash/Plotly, exploración + panel de ML |
| `mlflow` | Tracking de experimentos + model registry |
| `trainer` | Entrena los modelos cuando le pido (`make train`) |

Estructuré el repo siguiendo Cookiecutter Data Science v2 (adaptado a microservicios): `data/{raw,external,processed}`, `models/`, `reports/`, `ml/modeling/`.

## 4. El ciclo MLOps, etapa por etapa

### 4.1 Features: una sola fuente de verdad

Todas las transformaciones viven en `ml/features.py`. Es la misma función que usa el trainer y la que usa la API al servir. Esto evita el *training-serving skew*, el bug clásico donde el modelo recibe features distintos en producción que en entrenamiento.

**Para el forecast** (regresión sobre la serie diaria de llamadas):
- `dia_semana`, `mes`, `dia_del_ano` → estacionalidad
- `lag_1`, `lag_7` → el mejor predictor de cuántas llamadas hay hoy es cuántas hubo ayer y el mismo día de la semana pasada
- `media_movil_7d` → el nivel reciente suavizado

**Para la clasificación de incidente:** `municipio`, `hora`, `dia_semana`, `sexo_reportante`. La intuición: la mezcla de incidentes cambia muchísimo entre Hermosillo (urbano) y municipios rurales, y de madrugada domina seguridad mientras que de día dominan servicios médicos.

**Para el detector de improcedente:** solo `hora`, `dia_semana`, `mes`. ¿Tan pocas? Sí, y es mi parte favorita del proyecto: las dos tablas tienen esquemas distintos; las improcedentes no traen municipio ni clasificación. Solo puedo usar lo que exista en *ambas* tablas y lo que sabría *en el momento de contestar la llamada*. Lección de MLOps en carne propia: el modelo queda limitado por los datos que tendrás al predecir, no por los que te gustaría tener.

### 4.2 Entrenamiento con MLflow

`make train` levanta un contenedor `trainer` que entrena los tres modelos y registra cada corrida en MLflow: hiperparámetros, métricas, baseline y el modelo serializado. Los tres quedaron versionados en el Model Registry (`c5i-forecast`, `c5i-clasificacion`, `c5i-improcedente`).

![El experimento c5i-sonora-911 en MLflow: cada modelo registrado como run con sus métricas](img/mlflow.png)
*Los tres modelos versionados en MLflow: cada entrenamiento queda como un run con parámetros y métricas.*

Detalle de diseño: el tracking es *best-effort*; si MLflow no responde, el entrenamiento sigue y exporta los artefactos igual. El pipeline no debería depender de su propia infraestructura de observabilidad.

### 4.3 Evaluación: una métrica sin baseline no dice nada

Cada modelo se evalúa contra una referencia ingenua. Si tu modelo no le gana al tonto, no sirve:

| Modelo | Split | Métricas | Baseline | Resultado |
|---|---|---|---|---|
| Forecast | **Temporal** (train ene–may / test jun) | MAE, RMSE, MAPE | Media móvil 7d | MAE **173.8** vs 325.7; MAPE **5.7%** vs 10.4% |
| Clasificación | Aleatorio estratificado 80/20 | Accuracy, **F1-macro** | Clase mayoritaria (~56%) | Accuracy **0.587** vs 0.563; F1-macro **0.262** |
| Improcedente | Aleatorio estratificado 80/20 **sobre Q2** (periodo común a ambas tablas) | ROC-AUC, F1, recall | Azar (AUC=0.5) | ROC-AUC **0.553**, recall **0.86**, calibración casi exacta |

Tres decisiones metodológicas que defendí en clase:

- **El forecast NO usa split aleatorio.** En series de tiempo, barajar los datos deja que el modelo "vea el futuro" para predecir el pasado (*leakage*). El test siempre es junio, el mes más reciente.
- **F1-macro en clasificación.** "Seguridad" concentra el 56% de las llamadas: un modelo que siempre dice "Seguridad" saca 56% de accuracy sin aprender nada. F1-macro le da el mismo peso a todas las clases y expone ese truco. Por eso mi accuracy de 0.587 vs baseline 0.563 se ve modesto pero el F1-macro de 0.262 cuenta la historia real: las clases chicas siguen siendo difíciles.
- **El detector de improcedentes solo entrena con el periodo donde ambas clases existen.** Las improcedentes solo cubren Q2 (abr–jun); las procedentes, todo el semestre. Entrenado con los 6 meses, el modelo reportaba AUC 0.77, pero el número era mentira: aprendía el atajo "mes ≤ 3 → procedente seguro" con meses donde las improcedentes ni siquiera existen. Filtrando las procedentes a Q2 el AUC honesto baja a 0.55 (con hora y día no hay cómo separar una broma de una emergencia a nivel llamada) pero las probabilidades quedan calibradas casi exactas: media predicha 0.538 contra 0.538 observada en junio.

### 4.4 Despliegue: los modelos en producción

Los artefactos se exportan a `models/*.joblib` + `metrics.json`. La API los carga y sirve cuatro endpoints:

```
GET  /api/modelo/info                    → métricas y versiones
GET  /api/predict/forecast?dias=7        → historial + pronóstico recursivo
POST /api/predict/improcedente           → {hora, dia_semana, mes} → probabilidad
POST /api/predict/clasificacion          → {municipio, hora, dia_semana, sexo} → top-3
```

El forecast en producción es **recursivo**: la predicción del día N se convierte en el lag del día N+1.

La parte que más disfruté construir fue el panel interactivo del dashboard: mueves un slider de hora, eliges día y mes, y el modelo responde en vivo. Para un sábado a las 20:00 de junio, el modelo estima **52.7% de probabilidad de improcedencia** contra una tasa real observada de 54.3% en esa misma franja (tiene sentido: los sábados por la noche es cuando más bromas llegan al 911). El mismo panel tiene un heatmap día × hora comparando lo que el modelo predice contra la tasa real observada en los datos: que ambos mapas se vean casi iguales es validación visual de que el modelo aprendió el patrón, no ruido.

![Swagger UI de la API con los endpoints de predicción](img/swagger.png)
*La API expone los modelos como endpoints REST documentados en /docs.*

![El panel PREDICCIÓN del dashboard: histórico y pronóstico de 14 días](img/dash-forecast.png)
*El forecast en producción: histórico real (gris) contra el pronóstico recursivo (amarillo).*

![Widget interactivo: velocímetro de probabilidad y clasificador top-3](img/dash-widgets.png)
*El widget en vivo: sábado 20h, junio → 52.7% de probabilidad de mal uso, y abajo la tasa real observada (54.3%).*

![Heatmaps día por hora: lo que predice el modelo contra la tasa real](img/dash-heatmaps.png)
*Predicha (izquierda) vs. observada en los datos (derecha): que coincidan es la validación visual del modelo.*

### 4.5 Monitoreo con Evidently

`make monitor` corre Evidently comparando la distribución de las features del periodo de entrenamiento (ene–may) contra el más reciente (junio) y genera `reports/drift_report.html`. Si el mundo se aleja de lo que el modelo aprendió (*data drift*) el reporte lo detecta.

![Reporte de data drift de Evidently](img/drift.png)
*El reporte de drift: compara la distribución de cada feature entre el periodo de entrenamiento y el mes más reciente.*

## 5. Qué aprendí (además de ML)

- **Los tres modelos le ganan a su baseline.** El forecast reduce el error ~47% frente a la media móvil (MAPE 5.7% vs 10.4%). El estimador de mal uso reproduce el patrón temporal real casi celda por celda (correlación 0.96) y con las probabilidades calibradas al punto (media predicha = media observada).
- **Más de la mitad de las llamadas al 911 en Q2 fueron improcedentes.** El número "oficial" del dataset sugiere 38%, pero ese porcentaje mezcla 6 meses de procedentes con solo 3 de improcedentes; contando bien, el mal uso es aún más grave de lo que parece. Merece análisis propio (y campañas de concientización en las franjas donde pega más).
- **Las limitaciones también son resultados.** El modelo de improcedentes solo tiene 3 features porque las tablas no comparten esquema, y su AUC honesto de 0.55 dice que no sirve para juzgar llamadas individuales; su valor es estimar la tasa por franja, que es como realmente lo usa el dashboard. Y el descubrimiento de que el AUC 0.77 original estaba inflado por la cobertura dispareja de las tablas es probablemente la lección MLOps más valiosa de todo el proyecto.

## 6. Limitaciones, declaradas

- **El detector discrimina poco a nivel llamada.** Su AUC honesto dentro del periodo común es ~0.55: con solo hora y día de la semana, una broma y una emergencia de sábado por la noche son estadísticamente casi iguales. Funciona como estimador de tasa por franja (correlación 0.96 contra lo observado), no como filtro por llamada; para lo segundo harían falta features compartidas más ricas (municipio, motivo).
- Solo tengo **6 meses de datos**: no hay estacionalidad anual, ni feriados, ni clima.
- **Esquemas disjuntos** entre procedentes e improcedentes (ya contado arriba).
- El monitoreo es **entre periodos**, no streaming; el ETL recrea las tablas completas.
- La fuente puede tener **sesgos de captura**: el Q1 de improcedentes lo tuve que excluir por inconsistencias.
- El forecast es estatal agregado; un modelo por municipio necesitaría más historia por serie.

## 7. Cómo reproducirlo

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

Y una última capa de reproducibilidad: cada push corre tests unitarios (`pytest tests/`) y el build completo de Docker en GitHub Actions, así que el repo se valida solo en cada cambio.

## 8. Cierre

La diferencia entre "un notebook que entrena un modelo" y "una solución MLOps" no es el algoritmo, es todo lo demás: features en una sola fuente, evaluación contra baselines, split temporal correcto, tracking, artefactos versionados, serving desacoplado y monitoreo. Todas esas piezas quedaron en este repo, y se levantan con dos comandos.

**Repositorio:** https://github.com/PatQz/c5i-dash-project

---
*Proyecto desarrollado para la materia "Ciencia de Datos y sus Metodologías", Maestría en Ciencia de Datos.*
