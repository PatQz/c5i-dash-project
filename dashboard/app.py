import os
import requests
import pandas as pd
from dash import Dash, html, dcc, callback, Output, Input
import plotly.express as px
import plotly.graph_objects as go
import unicodedata
import re
import logging

# Configurar logger básico si no lo tienes
logger = logging.getLogger(__name__)

API_HOST = os.getenv("API_HOST", "api-ubuntu")
BASE_API_URL = f"http://{API_HOST}:8000"

app = Dash(__name__)
app.title = "Dashboard C5i Sonora - Emergencias Avanzado"

# ---------------------------------------------------------------------------
# Sistema de diseño: paleta, tarjetas y estilo unificado de gráficas.
# Los estilos globales viven en dashboard/assets/styles.css (Dash los carga
# automáticamente); aquí solo se definen clases y estilos puntuales.
# ---------------------------------------------------------------------------
import plotly.io as pio

pio.templates.default = 'plotly_white'

PALETA = ['#38bdf8', '#fbbf24', '#34d399', '#fb7185', '#a78bfa',
          '#f472b6', '#2dd4bf', '#94a3b8']

DIAS_SEMANA = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']
MESES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
         'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']


def _gauge_probabilidad(prob):
    """Velocímetro 0-100% con zonas de riesgo y umbral de decisión en 50%."""
    fig = go.Figure(go.Indicator(
        mode="gauge+number",
        value=prob * 100,
        number={'suffix': '%', 'font': {'size': 36, 'color': '#1e293b'}},
        gauge={
            'axis': {'range': [0, 100], 'tickwidth': 1, 'tickcolor': '#64748b',
                     'tickfont': {'size': 11}},
            'bar': {'color': '#fb7185' if prob >= 0.5 else '#34d399'},
            'bgcolor': 'white',
            'steps': [
                {'range': [0, 40], 'color': '#dcfce7'},
                {'range': [40, 60], 'color': '#fef3c7'},
                {'range': [60, 100], 'color': '#fee2e2'},
            ],
            'threshold': {'line': {'color': '#334155', 'width': 3},
                          'thickness': 0.8, 'value': 50},
        },
        title={'text': 'P(improcedente)', 'font': {'size': 13, 'color': '#64748b'}},
    ))
    fig.update_layout(
        height=200, margin=dict(t=48, b=8, l=18, r=18),
        paper_bgcolor='rgba(0,0,0,0)',
        font=dict(family="Inter, 'Segoe UI', sans-serif"),
    )
    return fig


def estilizar_fig(fig):
    """Aplica el tema visual unificado a cualquier figura de Plotly."""
    fig.update_layout(
        font=dict(family="Inter, 'Segoe UI', sans-serif", size=13, color='#475569'),
        title=dict(font=dict(size=16, color='#0f172a')),
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        margin=dict(t=52, b=62, l=50, r=24),
        legend=dict(orientation='h', yanchor='top', y=-0.16,
                    xanchor='center', x=0.5, title_text=''),
        hovermode='closest',
    )
    return fig


def kpi_card(label, value, sub, accent='#38bdf8'):
    """Tarjeta de indicador (KPI) del encabezado."""
    return html.Div(className='kpi-card', style={'--accent': accent}, children=[
        html.Div(label, className='kpi-label'),
        html.Div(value, className='kpi-value'),
        html.Div(sub, className='kpi-sub'),
    ])

app.layout = html.Div(children=[

    # ---------- Header tipo banner ----------
    html.Header(className='app-header', children=[
        html.Div(className='header-inner', children=[
            html.Div(children=[
                html.H1("C5i Sonora · Analítica 9-1-1"),
                html.P("Centro de Control, Comando, Comunicación, Cómputo, Coordinación e Inteligencia",
                       className='header-sub'),
                html.P("Análisis interactivo de más de 800,000 llamadas de emergencia al 9-1-1 en el estado de Sonora "
                       "(primer semestre de 2026): evolución temporal, concentración horaria, perfil demográfico del "
                       "reportante, distribución geográfica por municipio y detección de llamadas improcedentes.",
                       className='header-desc'),
            ]),
            html.Div("DATOS ABIERTOS · SONORA", className='header-badge'),
        ]),
    ]),

    html.Div(className='page-content', children=[

    # ---------- Tarjetas KPI (se llenan vía /api/kpis) ----------
    html.Div(id='kpi-row', className='kpi-row'),
    dcc.Interval(id='kpi-interval', interval=60 * 1000, n_intervals=0),

    # ---------- Barra de filtros globales ----------
    html.Div(className='card filters-bar', children=[

        # 1. Tipo de Llamada
        html.Div(style={'width': '220px', 'minWidth': '220px'}, children=[
            html.Label("Tipo de Llamada", className='filter-label'),
            dcc.Dropdown(
                id='dropdown-tipo',
                options=[
                    {'label': 'PROCEDENTE', 'value': 'PROCEDENTE'},
                    {'label': 'IMPROCEDENTE', 'value': 'IMPROCEDENTE'},
                    {'label': 'PREDICCIÓN (ML)', 'value': 'PREDICCION'}
                ],
                value='PROCEDENTE',
                clearable=False,
                style={'width': '100%'}
            )
        ]),

        # 2. Municipio
        html.Div(id='contenedor-dropdown-municipio', style={'width': '220px', 'minWidth': '200px'}, children=[
            html.Label("Municipio", className='filter-label'),
            dcc.Dropdown(
                id='dropdown-municipio',
                # tus opciones de municipio aquí...
                value='TODOS',
                clearable=False,
                style={'width': '100%'}
            )
        ]),

        # 3. Clasificación(es) - Ahora independiente
        html.Div(id='contenedor-dropdown-dinamico', style={'width': '280px', 'minWidth': '280px'}, children=[
            html.Label("Clasificación(es)", className='filter-label'),
            dcc.Dropdown(
                id='dropdown-clasificacion',
                # tus opciones de clasificación aquí...
                placeholder="Selecciona clasificación...",
                multi=True,
                style={'width': '100%'}
            )
        ]),

        # 4. Rango de Fechas
        html.Div(style={'width': '420px', 'minWidth': '280px'}, children=[
            html.Label("Rango de Fechas", className='filter-label'),
            dcc.DatePickerRange(
                id='date-picker-range',
                start_date='2026-01-01',
                end_date='2026-06-30',
                display_format='YYYY-MM-DD',
                start_date_placeholder_text="Fecha inicio",
                end_date_placeholder_text="Fecha fin",
            )
        ]),
    ]),
    dcc.Loading(type='circle', color='#38bdf8', className='panel-spinner', parent_className='panel-loading', children=[
    html.Div(
        id='contenedor-analisis-avanzados',
        style={'display': 'none'},
        children=[
        # Sección 1: Gráficas de Evolución Temporal por Clasificación
        html.H3("Evolución Temporal por Clasificación de Incidentes", className='section-title'),
        html.Div(id='contenedor-graficas-temporales', children=[]),

        # Sección 2: Panel de Análisis Avanzados (Grid ampliado)
        html.H3("Analítica Operativa, Demográfica y Territorial", className='section-title'),

        html.Div(className='chart-grid', children=[
            # 1. Mapa de Calor Horario
            html.Div(className='card chart-half', children=[
                dcc.Graph(id='grafico-heatmap')
            ]),
            # 2. Distribución por Sexo
            html.Div(className='card chart-half', children=[
                dcc.Graph(id='grafico-sexo')
            ]),
            # 3. Top Colonias por Incidencia
            html.Div(className='card chart-half', children=[
                dcc.Graph(id='grafico-colonias-mal-uso')
            ]),
            # 4. Estacionalidad Semanal
            html.Div(className='card chart-half', children=[
                dcc.Graph(id='grafico-estacionalidad')
            ]),
            # 5. Mapa Geográfico de Sonora por Municipio
            html.Div(className='card chart-full', children=[
                dcc.Graph(id='grafico-mapa')
            ]),
        ]),
    ])]),

    # Sección dedicada a Llamadas Improcedentes
    dcc.Loading(type='circle', color='#38bdf8', className='panel-spinner', parent_className='panel-loading', children=[
    html.Div(
        #id='panel-improcedentes',
        id='contenedor-improcedentes',
        style={'display': 'none'}, # Se mostrará solo cuando elijas 'IMPROCEDENTE' en el filtro
        children=[
            html.H3("Análisis Detallado de Llamadas Improcedentes", className='section-title'),
            html.P("Llamadas que no derivaron en un servicio de emergencia: bromas, mal uso y errores de marcación.",
                   className='section-subtitle'),

            html.Div(className='chart-grid', children=[
                # 1. Top Motivos
                html.Div(className='card chart-half', children=[
                    dcc.Graph(id='grafico-improcedentes-top')
                ]),
                # 2. Evolución Temporal
                html.Div(className='card chart-half', children=[
                    dcc.Graph(id='grafico-improcedentes-temporal')
                ]),
                # 3. Mapa de Calor Horario
                html.Div(className='card chart-half', children=[
                    dcc.Graph(id='grafico-improcedentes-heatmap')
                ]),
            ])
        ]
    )]),

    # Sección dedicada a los modelos de Machine Learning (make train)
    # Sin dcc.Loading: las predicciones son locales y rápidas (~ms); el wrapper
    # haría parpadear el spinner en cada movimiento del slider.
    html.Div(
        id='contenedor-ml',
        style={'display': 'none'},  # Se muestra solo al elegir 'PREDICCIÓN'
        children=[
            html.H3("Modelos de Machine Learning", className='section-title'),
            html.P("Entrenados con `make train` — tracking en MLflow (localhost:5001) y métricas en models/metrics.json",
                   className='section-subtitle'),

            # Tarjetas de métricas de los 3 modelos (vs. baseline)
            html.Div(id='tarjetas-metricas', className='chart-grid', style={'marginBottom': '18px'}),

            # Pronóstico de volumen (historial + predicción)
            html.Div(className='card chart-full', style={'marginBottom': '18px'}, children=[
                dcc.Graph(id='grafico-forecast')
            ]),

            # Panel de predicción en vivo (sin botón: reacciona a cada cambio)
            html.Div(className='chart-grid', children=[

                # 1. Probabilidad de llamada improcedente — velocímetro en vivo
                html.Div(className='card chart-half', children=[
                    html.H4("Probabilidad de llamada improcedente", style={'color': '#1e293b', 'marginTop': '0'}),
                    html.P("Clasificador binario que estima, al entrar la llamada, la probabilidad de mal uso del 911 "
                           "(bromas, colgadas, marcaciones erróneas). Solo usa lo disponible en ese instante: hora, "
                           "día de la semana y mes. El velocímetro marca el umbral de decisión (50%).",
                           className='section-subtitle'),
                    html.Div(style={'display': 'flex', 'gap': '20px', 'flexWrap': 'wrap', 'alignItems': 'flex-end'}, children=[
                        html.Div(style={'flex': '1 1 220px', 'minWidth': '200px'}, children=[
                            html.Label("Hora del día", className='filter-label'),
                            dcc.Slider(id='input-hora', min=0, max=23, step=1, value=20,
                                       marks={0: '0h', 6: '6h', 12: '12h', 18: '18h', 23: '23h'},
                                       tooltip={'always_visible': True, 'placement': 'bottom'}),
                        ]),
                        html.Div(children=[
                            html.Label("Día de la semana", className='filter-label'),
                            dcc.Dropdown(
                                id='input-dia-semana',
                                options=[{'label': d, 'value': i} for i, d in enumerate(DIAS_SEMANA)],
                                value=5, clearable=False, style={'width': '150px'}
                            ),
                        ]),
                        html.Div(children=[
                            html.Label("Mes", className='filter-label'),
                            dcc.Dropdown(
                                id='input-mes',
                                # se puebla con los meses que tienen datos (callback)
                                value=6, clearable=False, style={'width': '140px'}
                            ),
                        ]),
                    ]),
                    html.Div(style={'display': 'flex', 'gap': '16px', 'alignItems': 'center',
                                    'flexWrap': 'wrap', 'marginTop': '6px'}, children=[
                        dcc.Graph(id='gauge-improcedente', style={'height': '210px', 'flex': '0 0 250px'},
                                  config={'displayModeBar': False}),
                        html.Div(id='salida-improcedente', style={'flex': '1', 'minWidth': '200px', 'fontSize': '15px'}),
                    ]),
                ]),

                # 2. Clasificador multiclase del tipo de incidente — en vivo
                html.Div(className='card chart-half', children=[
                    html.H4("Tipo de incidente más probable", style={'color': '#1e293b', 'marginTop': '0'}),
                    html.P("Clasificador multiclase para llamadas PROCEDENTES: "
                           "municipio + hora + día + sexo del reportante → top-3 clasificaciones.",
                           className='section-subtitle'),
                    html.Div(style={'display': 'flex', 'gap': '20px', 'flexWrap': 'wrap', 'alignItems': 'flex-end'}, children=[
                        html.Div(children=[
                            html.Label("Municipio", className='filter-label'),
                            dcc.Dropdown(id='input-municipio-clas', value='HERMOSILLO',
                                         clearable=False, style={'width': '200px'}),
                        ]),
                        html.Div(style={'flex': '1 1 220px', 'minWidth': '200px'}, children=[
                            html.Label("Hora del día", className='filter-label'),
                            dcc.Slider(id='input-hora-clas', min=0, max=23, step=1, value=20,
                                       marks={0: '0h', 6: '6h', 12: '12h', 18: '18h', 23: '23h'},
                                       tooltip={'always_visible': True, 'placement': 'bottom'}),
                        ]),
                        html.Div(children=[
                            html.Label("Día de la semana", className='filter-label'),
                            dcc.Dropdown(
                                id='input-dia-clas',
                                options=[{'label': d, 'value': i} for i, d in enumerate(DIAS_SEMANA)],
                                value=5, clearable=False, style={'width': '150px'}
                            ),
                        ]),
                        html.Div(children=[
                            html.Label("Sexo del reportante", className='filter-label'),
                            dcc.Dropdown(
                                id='input-sexo-clas',
                                options=[
                                    {'label': s, 'value': s} for s in
                                    ['Masculino', 'Femenino', 'No Registrado', 'Sin Especificar']
                                ],
                                value='Masculino', clearable=False, style={'width': '160px'}
                            ),
                        ]),
                    ]),
                    html.Div(style={'marginTop': '12px'}, children=[
                        html.Div(id='salida-clasificacion', style={'fontSize': '15px'}),
                        dcc.Graph(id='grafico-top3-clas', style={'height': '180px', 'marginTop': '6px'},
                                  config={'displayModeBar': False}),
                    ]),
                ]),

                # 3. Comparativo: probabilidad predicha por el modelo vs. tasa observada real
                html.Div(className='card chart-full', children=[
                    html.H4("¿Cuándo hay más mal uso del 911? — modelo vs. realidad", style={'color': '#1e293b', 'marginTop': '0'}),
                    html.P("Izquierda: probabilidad predicha por el modelo en las 168 combinaciones día × hora. "
                           "Derecha: tasa observada real (improcedentes ÷ total) en el mes seleccionado. "
                           "Que ambos mapas coincidan es validación visual de que el modelo aprendió el patrón.",
                           className='section-subtitle'),
                    html.Div(style={'display': 'flex', 'gap': '16px', 'flexWrap': 'wrap'}, children=[
                        dcc.Graph(id='grafico-matriz-improc', style={'flex': '1', 'minWidth': '380px'},
                                  config={'displayModeBar': False}),
                        dcc.Graph(id='grafico-matriz-observada', style={'flex': '1', 'minWidth': '380px'},
                                  config={'displayModeBar': False}),
                    ]),
                ]),
            ]),
        ]
    ),

    html.Footer(style={'textAlign': 'center', 'color': '#64748b', 'fontSize': '12px',
                       'padding': '30px 0 10px', 'borderTop': '1px solid #e2e8f0', 'marginTop': '36px'},
                children="Proyecto académico · Datos abiertos del Gobierno del Estado de Sonora · FastAPI + Dash + PostgreSQL + MLflow"),
    ])  # fin page-content
])

def normalizar_texto(texto):
    if not isinstance(texto, str):
        return ""
    
    # Manejar caracteres especiales específicos del español
    texto = texto.replace('ñ', 'n').replace('Ñ', 'N')
    
    # Convierte caracteres acentuados a su forma descompuesta y elimina las tildes
    nfkd_form = unicodedata.normalize('NFKD', texto)
    sin_acentos = "".join([c for c in nfkd_form if not unicodedata.combining(c)])
    
    # Pasa a minúsculas y elimina espacios sobrantes
    return sin_acentos.title()

# Callback para poblar municipios (y restablecer 'TODOS' al cambiar el tipo de llamada)
@callback(
    [Output('dropdown-municipio', 'options'),
     Output('dropdown-municipio', 'value')],
    Input('dropdown-tipo', 'value')
)
def load_municipios(tipo_seleccionado):
    options = [{'label': 'TODOS', 'value': 'TODOS'}]
    try:
        res_m = requests.get(f"{BASE_API_URL}/api/municipios", timeout=5)
        if res_m.status_code == 200:
            for m in res_m.json().get("municipios", []):
                options.append({'label': str(m), 'value': str(m)})
    except Exception as e:
        print(f"Error cargando municipios: {e}")
    return options, 'TODOS'

@callback(
    Output('dropdown-clasificacion', 'options'),
    [Input('dropdown-tipo', 'value'),
     Input('dropdown-municipio', 'value')]
)
def actualizar_opciones_clasificacion(selected_tipo, selected_municipio):
    params = {}
    if selected_tipo: # and selected_tipo != "TODOS":
        params["tipo_llamada"] = selected_tipo
    if selected_municipio and selected_municipio != "TODOS":
        params["municipio"] = selected_municipio
    try:
        res = requests.get(f"{BASE_API_URL}/api/clasificaciones", params=params, timeout=10)
        lista_clas = res.json().get("clasificaciones", [])
        return [{'label': c, 'value': c} for c in lista_clas]
    except:
        return []

@callback(
    [Output('contenedor-dropdown-dinamico', 'style'),
     Output('contenedor-dropdown-municipio', 'style')],
    Input('dropdown-tipo', 'value')
)
def alternar_visibilidad(tipo_seleccionado):
    # Los filtros de municipio y clasificación solo aplican a llamadas procedentes;
    # se devuelve el estilo completo para no perder el ancho del contenedor.
    if tipo_seleccionado == 'PROCEDENTE':
        return (
            {'display': 'block', 'width': '280px', 'minWidth': '280px'},
            {'display': 'block', 'width': '220px', 'minWidth': '200px'}
        )

    # De lo contrario, se ocultan ambos por completo
    return {'display': 'none'}, {'display': 'none'}

@callback(
    Output('contenedor-analisis-avanzados', 'style'),
    Input('dropdown-tipo', 'value')
)
def alternar_panel_avanzado(tipo_seleccionado):
    # Si está en 'TODOS' o no hay selección, mantenemos el panel oculto
    if tipo_seleccionado == 'PROCEDENTE':
        return {'display': 'block'}  # Muestra tanto el label como el dropdown
        
    # De lo contrario, se ocultan ambos por completo
    return {'display': 'none'}


@callback(
    Output('contenedor-improcedentes', 'style'),
    Input('dropdown-tipo', 'value')
)
def alternar_panel_improcedentes(tipo_seleccionado):
    # Si está en 'TODOS' o no hay selección, mantenemos el panel oculto
    if tipo_seleccionado == 'IMPROCEDENTE':
        return {'display': 'block'}  # Muestra tanto el label como el dropdown
        
    # De lo contrario, se ocultan ambos por completo
    return {'display': 'none'}

@callback(
    Output('contenedor-ml', 'style'),
    Input('dropdown-tipo', 'value')
)
def alternar_panel_ml(tipo_seleccionado):
    if tipo_seleccionado == 'PREDICCION':
        return {'display': 'block'}
    return {'display': 'none'}


@callback(
    Output('kpi-row', 'children'),
    Input('kpi-interval', 'n_intervals')
)
def cargar_kpis(_n):
    """Llena las tarjetas de indicadores globales desde /api/kpis."""
    try:
        kpis = requests.get(f"{BASE_API_URL}/api/kpis", timeout=10).json()
    except Exception:
        return []

    cards = [
        kpi_card("Llamadas totales", f"{kpis.get('total_llamadas', 0):,}",
                 f"{kpis.get('total_procedentes', 0):,} procedentes", '#38bdf8'),
        kpi_card("Promedio diario", f"{kpis.get('promedio_diario', 0):,}",
                 "llamadas procedentes / día", '#34d399'),
        kpi_card("Improcedentes", f"{kpis.get('pct_improcedentes', 0)}%",
                 f"{kpis.get('total_improcedentes', 0):,} llamadas de mal uso "
                 "(tasa del periodo con datos de ambas tablas)", '#fb7185'),
    ]
    top = kpis.get('municipio_top')
    if top:
        cards.append(kpi_card("Municipio con más llamadas", top['municipio'],
                              f"{top['cantidad']:,} llamadas", '#fbbf24'))
    pico = kpis.get('hora_pico')
    if pico:
        cards.append(kpi_card("Hora pico", f"{int(pico['hora']):02d}:00",
                              f"{pico['cantidad']:,} llamadas en esa hora", '#a78bfa'))
    return cards


def _tarjeta_metricas(titulo, info):
    """Tarjeta con las métricas del modelo vs. su baseline."""
    metricas = info.get('metricas', {})
    baseline = info.get('baseline', {})
    filas = [html.Div(f"{k}: {round(v, 4) if isinstance(v, float) else v}", style={'fontSize': '13px'})
             for k, v in metricas.items()]
    filas += [html.Div(f"baseline · {k}: {round(v, 4) if isinstance(v, float) else v}",
                      style={'fontSize': '12px', 'color': '#64748b'})
              for k, v in baseline.items()]
    return html.Div(
        className='card',
        style={'flex': '1 1 30%', 'minWidth': '280px'},
        children=[html.H4(titulo, style={'color': '#1e293b', 'marginTop': '0'}), *filas]
    )


@callback(
    [Output('grafico-forecast', 'figure'),
     Output('tarjetas-metricas', 'children')],
    Input('dropdown-tipo', 'value')
)
def cargar_panel_ml(tipo_seleccionado):
    fig = px.line()
    tarjetas = []
    if tipo_seleccionado != 'PREDICCION':
        return fig, tarjetas

    # 1. Pronóstico de volumen: historial + predicción
    res = None
    try:
        res = requests.get(f"{BASE_API_URL}/api/predict/forecast", params={"dias": 14}, timeout=10)
        js = res.json()
        df_hist = pd.DataFrame(js.get("historico", []))
        df_pred = pd.DataFrame(js.get("predicciones", []))
    except Exception:
        df_hist, df_pred = pd.DataFrame(), pd.DataFrame()

    if not df_hist.empty and not df_pred.empty:
        df_hist["fecha"] = pd.to_datetime(df_hist["fecha"])
        df_pred["fecha"] = pd.to_datetime(df_pred["fecha"])
        df_hist["serie"] = "Histórico"
        df_pred = df_pred.rename(columns={"prediccion": "llamadas"})
        df_pred["serie"] = "Pronóstico"
        df_plot = pd.concat([
            df_hist[["fecha", "llamadas", "serie"]],
            df_pred[["fecha", "llamadas", "serie"]]
        ])
        fig = px.line(df_plot, x="fecha", y="llamadas", color="serie", markers=True,
                      title="Pronóstico de volumen diario de llamadas (próximos 14 días)",
                      labels={"fecha": "Fecha", "llamadas": "Llamadas", "serie": ""},
                      color_discrete_map={"Histórico": "#64748b", "Pronóstico": "#fbbf24"})
        estilizar_fig(fig)
        fig.update_layout(hovermode='x unified')
    elif res is not None and res.status_code == 503:
        tarjetas = [html.Div("⚠️ Modelos no entrenados aún. Ejecuta `make train`.",
                             style={'color': '#fb7185', 'padding': '20px'})]

    # 2. Tarjetas de métricas (modelo vs baseline)
    try:
        info = requests.get(f"{BASE_API_URL}/api/modelo/info", timeout=10).json()
        modelos = info.get("metrics", {}).get("modelos", {})
        nombres = {"forecast": "📈 Forecast de volumen",
                   "clasificacion": "🏷️ Clasificación de incidente",
                   "improcedente": "🚨 Detector de improcedente"}
        tarjetas += [_tarjeta_metricas(nombres.get(k, k), v) for k, v in modelos.items()]
    except Exception:
        pass

    return fig, tarjetas


@callback(
    [Output('gauge-improcedente', 'figure'),
     Output('salida-improcedente', 'children')],
    [Input('input-hora', 'value'),
     Input('input-dia-semana', 'value'),
     Input('input-mes', 'value')]
)
def actualizar_prob_improcedente(hora, dia_semana, mes):
    """Predicción en vivo: se dispara con cada cambio de los controles."""
    fig = _gauge_probabilidad(0)
    texto = ""
    if hora is None or dia_semana is None or mes is None:
        return fig, texto
    try:
        res = requests.post(f"{BASE_API_URL}/api/predict/improcedente",
                            json={"hora": hora, "dia_semana": dia_semana, "mes": mes},
                            timeout=10)
        if res.status_code == 503:
            return fig, html.Span("⚠️ Modelo no entrenado. Ejecuta `make train`.",
                                  style={'color': '#fb7185'})
        if res.status_code != 200:
            return fig, html.Span(f"⚠️ La API respondió {res.status_code}.",
                                  style={'color': '#fb7185'})
        js = res.json()
        prob = js.get("probabilidad_improcedente", 0)
        es_imp = js.get("es_improcedente")
        color = '#fb7185' if es_imp else '#34d399'

        # Tasa observada real para la misma combinación (validación punto a punto)
        linea_obs = None
        try:
            res_obs = requests.get(f"{BASE_API_URL}/api/improcedente-tasa",
                                   params={"hora": hora, "dia_semana": dia_semana, "mes": mes},
                                   timeout=10)
            if res_obs.status_code == 200:
                obs = res_obs.json()
                if obs.get("tasa") is not None:
                    dia_nom = DIAS_SEMANA[dia_semana].lower() + 's'
                    mes_nom = MESES[mes - 1].lower() if 1 <= mes <= len(MESES) else f"mes {mes}"
                    linea_obs = html.Div(
                        f"En los datos reales, los {dia_nom} a las {hora:02d}:00h en {mes_nom} "
                        f"fueron improcedentes el {obs['tasa']:.1%} de las veces "
                        f"(n={obs['procedentes'] + obs['improcedentes']:,} llamadas)",
                        style={'color': '#64748b', 'fontSize': '13px', 'marginTop': '10px',
                               'paddingTop': '8px', 'borderTop': '1px dashed #e2e8f0'})
        except Exception:
            pass

        texto = html.Div([
            html.Div("Con este perfil, el modelo clasifica la llamada como:",
                     style={'color': '#64748b', 'fontSize': '13px'}),
            html.Div("IMPROCEDENTE" if es_imp else "PROCEDENTE",
                     style={'color': color, 'fontWeight': '800', 'fontSize': '22px', 'margin': '4px 0'}),
            html.Div(f"{prob:.1%} de probabilidad de mal uso del 911",
                     style={'color': '#475569', 'fontSize': '14px'}),
            *( [linea_obs] if linea_obs else [] ),
        ])
        fig = _gauge_probabilidad(prob)
    except Exception as e:
        texto = html.Span(f"Error: {e}", style={'color': '#fb7185'})
    return fig, texto


def _fig_matriz(matriz, titulo, etiqueta_color, zmin=0, zmax=1):
    """Heatmap día × hora estilizado (misma escala en ambos mapas para comparar)."""
    fig = px.imshow(
        matriz, x=list(range(24)), y=['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom'],
        color_continuous_scale='YlOrRd', zmin=zmin, zmax=zmax, aspect='auto',
        labels=dict(x='Hora del día', y='', color=etiqueta_color),
        title=titulo,
    )
    fig.update_layout(xaxis=dict(dtick=2))
    return estilizar_fig(fig)


@callback(
    [Output('grafico-matriz-improc', 'figure'),
     Output('grafico-matriz-observada', 'figure')],
    [Input('dropdown-tipo', 'value'),
     Input('input-mes', 'value')]
)
def cargar_matrices_improc(tipo_seleccionado, mes):
    """Matrices día × hora: probabilidad PREDICHA vs. tasa OBSERVADA (mismo mes)."""
    fig_vacia = estilizar_fig(px.imshow([[float('nan')] * 24 for _ in range(7)],
                                        x=list(range(24)), color_continuous_scale='YlOrRd'))
    if tipo_seleccionado != 'PREDICCION':
        return fig_vacia, fig_vacia

    matriz_pred, matriz_obs = None, None
    try:
        res = requests.get(f"{BASE_API_URL}/api/predict/improcedente-matriz",
                           params={"mes": mes or 6}, timeout=15)
        matriz_pred = res.json().get("matriz")
    except Exception:
        pass
    try:
        res = requests.get(f"{BASE_API_URL}/api/improcedente-tasa-matriz",
                           params={"mes": mes or 6}, timeout=15)
        matriz_obs = res.json().get("matriz")
    except Exception:
        pass

    # Escala compartida ajustada al rango real de ambos mapas (más contraste)
    planos = [v for m in (matriz_pred, matriz_obs) if m for fila in m for v in fila
              if v is not None]
    if planos:
        zmin = max(0.0, min(planos) - 0.05)
        zmax = min(1.0, max(planos) + 0.05)
    else:
        zmin, zmax = 0, 1

    fig_pred = fig_obs = fig_vacia
    if matriz_pred:
        fig_pred = _fig_matriz(matriz_pred, 'Predicha por el modelo', 'P(improc.)', zmin, zmax)
    if matriz_obs:
        obs = [[v if v is not None else float('nan') for v in fila]
               for fila in matriz_obs]
        fig_obs = _fig_matriz(obs, 'Observada en los datos reales', 'Tasa', zmin, zmax)
    return fig_pred, fig_obs


@callback(
    [Output('input-mes', 'options'),
     Output('input-mes', 'value')],
    Input('dropdown-tipo', 'value')
)
def opciones_mes(_tipo):
    """Meses con datos de improcedentes (la tabla solo cubre parte del año)."""
    try:
        res = requests.get(f"{BASE_API_URL}/api/improcedente-meses", timeout=5)
        meses = res.json().get("meses", [])
    except Exception:
        meses = []
    opciones = [{'label': MESES[m - 1], 'value': m} for m in meses if 1 <= m <= 12]
    default = meses[-1] if meses else None  # último mes disponible
    return opciones, default


@callback(
    [Output('input-municipio-clas', 'options'),
     Output('input-municipio-clas', 'value')],
    Input('dropdown-tipo', 'value')
)
def opciones_municipio_clas(_tipo):
    """Puebla el dropdown de municipios del clasificador y fija el default."""
    try:
        res = requests.get(f"{BASE_API_URL}/api/municipios", timeout=5)
        opciones = [{'label': str(m), 'value': str(m)}
                    for m in res.json().get("municipios", [])]
    except Exception:
        return [], None
    default = 'HERMOSILLO' if any(o['value'] == 'HERMOSILLO' for o in opciones) \
        else (opciones[0]['value'] if opciones else None)
    return opciones, default


_ACCURACY_CLAS = None


def _accuracy_clasificacion():
    """Accuracy del clasificador desde models/metrics.json (vía API), cacheado."""
    global _ACCURACY_CLAS
    if _ACCURACY_CLAS is None:
        try:
            res = requests.get(f"{BASE_API_URL}/api/modelo/info", timeout=5)
            _ACCURACY_CLAS = (res.json().get("metrics", {}).get("modelos", {})
                              .get("clasificacion", {}).get("metricas", {}).get("accuracy"))
        except Exception:
            pass
    return _ACCURACY_CLAS


@callback(
    [Output('grafico-top3-clas', 'figure'),
     Output('salida-clasificacion', 'children')],
    [Input('input-municipio-clas', 'value'),
     Input('input-hora-clas', 'value'),
     Input('input-dia-clas', 'value'),
     Input('input-sexo-clas', 'value')]
)
def actualizar_clasificacion(municipio, hora, dia_semana, sexo):
    """Predicción en vivo del tipo de incidente (top-3 con probabilidades)."""
    fig = estilizar_fig(px.bar())
    texto = ""
    if not municipio or hora is None or dia_semana is None or not sexo:
        return fig, texto
    try:
        res = requests.post(f"{BASE_API_URL}/api/predict/clasificacion",
                            json={"municipio": municipio, "hora": hora,
                                  "dia_semana": dia_semana, "sexo": sexo},
                            timeout=10)
        if res.status_code == 503:
            return fig, html.Span("⚠️ Modelo no entrenado. Ejecuta `make train`.",
                                  style={'color': '#fb7185'})
        preds = res.json().get("predicciones", [])
        if preds:
            df_top = pd.DataFrame(preds)
            tope = min(1.0, df_top['probabilidad'].max() * 1.3)
            fig = px.bar(
                df_top, x='probabilidad', y='clasificacion', orientation='h',
                text=df_top['probabilidad'].map('{:.1%}'.format),
                labels={'probabilidad': '', 'clasificacion': ''},
                color_discrete_sequence=['#38bdf8'],
            )
            fig.update_traces(textposition='outside', textfont={'size': 13, 'color': '#475569'})
            estilizar_fig(fig)
            fig.update_layout(
                yaxis={'autorange': 'reversed', 'tickfont': {'size': 14}},
                xaxis={'tickformat': '.0%', 'range': [0, tope]},
                bargap=0.35,
                margin=dict(t=10, b=30, l=10, r=40),
            )
            top = preds[0]
            lineas = [
                html.Div("Incidente más probable:",
                         style={'color': '#64748b', 'fontSize': '13px'}),
                html.Div(top['clasificacion'],
                         style={'color': '#0f172a', 'fontWeight': '800', 'fontSize': '20px',
                                'margin': '4px 0'}),
                html.Div(f"{top['probabilidad']:.1%} de confianza",
                         style={'color': '#475569', 'fontSize': '14px'}),
            ]
            acc = _accuracy_clasificacion()
            if acc is not None:
                lineas.append(html.Div(
                    f"Accuracy del modelo en evaluación: {acc:.1%}",
                    style={'color': '#64748b', 'fontSize': '12px', 'marginTop': '8px'}))
            texto = html.Div(lineas)
    except Exception as e:
        texto = html.Span(f"Error: {e}", style={'color': '#fb7185'})
    return fig, texto

# Callbacks para actualizar todas las visualizaciones dinámicamente
@callback(
    [
        Output('contenedor-graficas-temporales', 'children'),
        Output('grafico-heatmap', 'figure'),
        Output('grafico-sexo', 'figure'),
        Output('grafico-colonias-mal-uso', 'figure'),
        Output('grafico-estacionalidad', 'figure'),
        Output('grafico-mapa', 'figure'),
        Output('grafico-improcedentes-top', 'figure'),
        Output('grafico-improcedentes-temporal', 'figure'),
        Output('grafico-improcedentes-heatmap', 'figure')
    ],
    [
        Input('dropdown-tipo', 'value'),
        Input('dropdown-municipio', 'value'),
        Input('dropdown-clasificacion', 'value'),  
        Input('date-picker-range', 'start_date'),
        Input('date-picker-range', 'end_date')
    ]
)
def update_all_analytics(selected_tipo, selected_municipio, selected_clasificaciones, start_date, end_date):
    params = {}
    if selected_tipo:
        params["tipo_llamada"] = selected_tipo
    if selected_municipio and selected_municipio != "TODOS":
        params["municipio"] = selected_municipio
    if selected_clasificaciones:
        params["clasificaciones"] = selected_clasificaciones

    params['fecha_inicio'] = start_date
    params['fecha_fin'] = end_date

    # Inicializamos todas las figuras vacías por defecto
    temporal_cards = []
    fig_heat = fig_sexo = fig_colonias = fig_est = fig_mapa = px.bar()
    fig_top_imp = fig_temp_imp = fig_heat_imp = px.bar()

    # =========================================================================
    # CASO 1: SI ES PROCEDENTE (Carga todas las analíticas operativas y territoriales)
    # =========================================================================
    if selected_tipo == 'PROCEDENTE':
        
        # 1. Series Temporales (Procedentes)
        try:
            res_temp = requests.get(f"{BASE_API_URL}/api/resumen-diario", params=params, timeout=10)
            df_temp = pd.DataFrame(res_temp.json().get("data", []))
        except:
            df_temp = pd.DataFrame()

        if not df_temp.empty:
            df_temp['fecha'] = pd.to_datetime(df_temp['fecha'])
            mask = (df_temp['fecha'] >= start_date) & (df_temp['fecha'] <= end_date)
            df_temp = df_temp.loc[mask]

        if df_temp.empty:
            temporal_cards = [html.Div("⚠️ No hay registros temporales para los filtros seleccionados.", style={'textAlign': 'center', 'color': '#fb7185', 'padding': '20px'})]
        else:
            df_filtrado = df_temp.copy()
            if selected_clasificaciones:
                df_filtrado = df_filtrado[df_filtrado['clasificacion'].isin(selected_clasificaciones)]
            
            df_grouped_clasif = df_filtrado.groupby(['fecha', 'clasificacion'])['cantidad'].sum().reset_index()
            fig = px.line(
                df_grouped_clasif, x='fecha', y='cantidad', color='clasificacion', markers=True,
                title=f"Evolución Temporal por Clasificación ({selected_tipo})",
                labels={'fecha': 'Fecha', 'cantidad': 'Llamadas', 'clasificacion': 'Clasificación'},
                color_discrete_sequence=PALETA,
            )
            estilizar_fig(fig)
            fig.update_layout(hovermode='x unified')
            temporal_cards = [html.Div(className='card', children=[dcc.Graph(figure=fig)])]

        # 2. Mapa de Calor Horario
        try:
            res_heat = requests.get(f"{BASE_API_URL}/api/analisis-horario", params=params, timeout=10)
            df_heat = pd.DataFrame(res_heat.json().get("data", []))
        except:
            df_heat = pd.DataFrame()

        if not df_heat.empty:
            dias_map = {0.0: 'Domingo', 1.0: 'Lunes', 2.0: 'Martes', 3.0: 'Miércoles', 4.0: 'Jueves', 5.0: 'Viernes', 6.0: 'Sábado'}
            df_heat['dia_nombre'] = df_heat['dia_semana'].map(dias_map)
            pivot_heat = df_heat.pivot(index='dia_nombre', columns='hora', values='cantidad').fillna(0)
            orden_dias = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']
            pivot_heat = pivot_heat.reindex([d for d in orden_dias if d in pivot_heat.index])
            pivot_heat = pivot_heat.reindex(columns=list(range(24)), fill_value=0)
            fig_heat = px.imshow(pivot_heat, labels=dict(x="Hora del Día", y="Día de la Semana", color="Llamadas"),
                                 color_continuous_scale='Viridis', aspect='auto', title="Concentración Horaria de Llamadas")


        # 5. Análisis Demográfico por Sexo
        try:
            res_sexo = requests.get(f"{BASE_API_URL}/api/analisis-sexo", params=params, timeout=10)
            df_sexo = pd.DataFrame(res_sexo.json().get("data", []))
        except:
            df_sexo = pd.DataFrame()

        if not df_sexo.empty:
            fig_sexo = px.pie(df_sexo, names='sexo_reportante', values='cantidad', title="Distribución por Sexo del Reportante",
                              hole=0.45, color_discrete_sequence=PALETA)

        # 6. Gráfico de Top Colonias
        try:
            res_colonias = requests.get(f"{BASE_API_URL}/api/analisis-colonias-mal-uso", params=params, timeout=10)
            df_colonias = pd.DataFrame(res_colonias.json().get("data", []))
        except:
            df_colonias = pd.DataFrame()

        if not df_colonias.empty:
            df_colonias = df_colonias.sort_values(by='cantidad', ascending=False)
            fig_colonias = px.bar(
                df_colonias, x='cantidad', y='colonia', orientation='h', title=f"Top 10 Colonias con Mayor Incidencia de Llamadas",
                labels={'cantidad': 'Total de Llamadas', 'colonia': 'Colonia'}, color_discrete_sequence=["#38bdf8"]
            )
            fig_colonias.update_layout(yaxis=dict(autorange='reversed'))

        # 7. Estacionalidad Semanal
        try:
            res_est = requests.get(f"{BASE_API_URL}/api/estacionalidad-semanal", params=params, timeout=10)
            df_est = pd.DataFrame(res_est.json().get("data", []))
        except:
            df_est = pd.DataFrame()

        if not df_est.empty:
            fig_est = px.bar(df_est, x='dia_semana_nombre', y='cantidad', title="Estacionalidad Semanal de Llamadas",
                             labels={'dia_semana_nombre': 'Día de la Semana', 'cantidad': 'Volumen'},
                             color_discrete_sequence=["#34d399"])

        # 8. Mapa Geográfico (vista estatal: no aplica el filtro de municipio a propósito)
        try:
            params_mapa = {k: v for k, v in params.items() if k != 'municipio'}
            res_mapa = requests.get(f"{BASE_API_URL}/api/mapa-municipios", params=params_mapa, timeout=10)
            mapa_json = res_mapa.json()
            df_mapa = pd.DataFrame(mapa_json.get("data", []))
            geojson_sonora = mapa_json.get("geojson", {})
        except:
            df_mapa = pd.DataFrame()
            geojson_sonora = {}

        if not df_mapa.empty and geojson_sonora:
            df_mapa['municipio_norm'] = df_mapa['municipio'].apply(normalizar_texto)
            for feature in geojson_sonora.get('features', []):
                nombre_original = feature['properties'].get('NOMGEO', '')
                feature['properties']['NOMGEO_2_norm'] = normalizar_texto(nombre_original)
                
            fig_mapa = px.choropleth(
                df_mapa, geojson=geojson_sonora, locations='municipio_norm', featureidkey="properties.NOMGEO_2_norm",
                color='cantidad', color_continuous_scale="YlOrRd",
                title="Distribución Geográfica por Municipio — Vista Estatal (no se filtra por municipio)",
                labels={'cantidad': 'Total de Llamadas'}
            )
            fig_mapa.update_geos(fitbounds="locations", visible=False)
            fig_mapa.update_layout(margin={"r":0,"t":52,"l":0,"b":0})

    # =========================================================================
    # CASO 2: SI ES IMPROCEDENTE (Carga las 4 gráficas exclusivas de improcedentes)
    # =========================================================================
    elif selected_tipo == 'IMPROCEDENTE':
        try:
            res_improc = requests.get(f"{BASE_API_URL}/api/improcedentes", params=params, timeout=10)
            df_improc = pd.DataFrame(res_improc.json().get("data", []))
        except Exception as e:
            print(f"Error cargando improcedentes: {e}")
            df_improc = pd.DataFrame()

        if not df_improc.empty:
            df_improc['fecha'] = pd.to_datetime(df_improc['fecha'])
            
            # 1. Top Motivos
            df_top_imp = df_improc.groupby('motivo_no_procedente')['cantidad'].sum().reset_index()
            df_top_imp = df_top_imp.sort_values(by='cantidad', ascending=True).tail(10)
            fig_top_imp = px.bar(df_top_imp, x='cantidad', y='motivo_no_procedente', orientation='h',
                                 title="Top Motivos de Improcedencia",
                                 labels={'cantidad': 'Total', 'motivo_no_procedente': 'Motivo'},
                                 color_discrete_sequence=["#fbbf24"])

            # --- 2. Evolución Temporal (Corregido para agrupar solo por fecha YYYY-MM-DD) ---
            df_improc['solo_fecha'] = pd.to_datetime(df_improc['fecha']).dt.date
            df_temp_imp = df_improc.groupby('solo_fecha')['cantidad'].sum().reset_index()
            
            fig_temp_imp = px.line(
                df_temp_imp, x='solo_fecha', y='cantidad', markers=True, 
                title="Evolución Diaria de Llamadas Improcedentes", 
                labels={'solo_fecha': 'Fecha', 'cantidad': 'Cantidad de Llamadas'}
            )
            fig_temp_imp.update_traces(line_color="#0891b2")
            fig_temp_imp.update_layout(xaxis=dict(type='date'))

            # --- 3. Mapa de Calor Horario (Corregido para mostrar todos los días ordenados y horas de 0 a 23) ---
            df_improc['dia_semana'] = pd.to_datetime(df_improc['fecha']).dt.dayofweek
            dias_orden = {0: 'Lunes', 1: 'Martes', 2: 'Miércoles', 3: 'Jueves', 4: 'Viernes', 5: 'Sábado', 6: 'Domingo'}
            df_improc['dia_nombre'] = df_improc['dia_semana'].map(dias_orden)
            
            # 1. Creamos la tabla pivote con todos los días y aseguramos las 24 horas (0 a 23) en las columnas
            pivot_imp = df_improc.pivot_table(
                index='dia_nombre', 
                columns='hora', 
                values='cantidad', 
                aggfunc='sum', 
                fill_value=0
            )
            
            # Asegurarnos de que existan las columnas de la hora 0 a la 23 completas
            horas_completas = list(range(24))
            pivot_imp = pivot_imp.reindex(columns=horas_completas, fill_value=0)
            
            # Reordenar los días de la semana de Lunes a Domingo
            dias_lista = ['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo']
            pivot_imp = pivot_imp.reindex([d for d in dias_lista if d in pivot_imp.index])
            
            # 2. Generar el Heatmap con Plotly Express
            fig_heat_imp = px.imshow(
                pivot_imp,
                labels=dict(x="Hora del Día (0 - 23 hrs)", y="Día de la Semana", color="Total de Llamadas"),
                x=horas_completas,
                y=pivot_imp.index,
                color_continuous_scale="YlOrRd",
                aspect="auto",
                title="Concentración Horaria de Llamadas Improcedentes (Heatmap)"
            )

            fig_heat_imp.update_layout(xaxis=dict(dtick=1))  # Muestra cada hora de forma exacta en el eje X

    # Tema visual unificado en todas las figuras
    for _f in (fig_heat, fig_sexo, fig_colonias, fig_est, fig_mapa,
               fig_top_imp, fig_temp_imp, fig_heat_imp):
        estilizar_fig(_f)

    # Retorno unificado de todas las figuras en el orden exacto del Output
    return (
        temporal_cards, fig_heat, fig_sexo,
        fig_colonias, fig_est, fig_mapa,
        fig_top_imp, fig_temp_imp, fig_heat_imp
    )

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=8050, debug=False)