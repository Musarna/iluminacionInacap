from __future__ import annotations

import time

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src.config import DEFAULT_CELL_KM, MODEL_VERSION
from src.datos.factory import build_repository
from src.datos.repositorios import CSVRepository
from src.modelos.baseline import duriscoe_alpha
from src.servicios.analisis import ServicioAnalisis
from src.servicios.escenarios import ServicioEscenarios
from src.servicios.exportacion import ServicioExportacion
from src.servicios.trazabilidad import ServicioTrazabilidad

st.set_page_config(page_title="Priorización de mitigación lumínica", page_icon="🌌", layout="wide")
st.markdown(
    """
    <style>
      .block-container {padding-top: 1.5rem; padding-bottom: 2.5rem;}
      h1 {margin-bottom: 0.15rem;}
      div[data-testid="stMetricValue"] {font-size: 1.45rem;}
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("Priorización territorial de mitigación lumínica")
st.caption("Sistema de apoyo a decisiones para áreas astronómicas · Región de Coquimbo")

repo, storage_label = build_repository()
analisis = ServicioAnalisis(repo)
escenarios = ServicioEscenarios()
trazabilidad = ServicioTrazabilidad(repo)
exportacion = ServicioExportacion()

try:
    sites = analisis.sitios_disponibles()
except Exception:
    repo = CSVRepository()
    storage_label = "CSV regional"
    analisis = ServicioAnalisis(repo)
    trazabilidad = ServicioTrazabilidad(repo)
    sites = analisis.sitios_disponibles()

with st.sidebar:
    st.header("Escenario")
    site_by_name = {s.name: s for s in sites}
    site_name = st.selectbox("Sitio receptor", list(site_by_name), index=0)
    site = site_by_name[site_name]
    reduction_pct = st.select_slider(
        "Reducción simulada por zona",
        options=[10, 20, 30],
        value=20,
        format_func=lambda x: f"{x} %",
    )
    st.divider()
    st.markdown("**Modelo**")
    st.caption("Propagación: Duriscoe et al. (2018), con α variable según distancia.")
    st.caption("Topografía: perfil NASADEM fuente–receptor y screening geométrico, sin porcentaje de atenuación inventado.")
    st.caption(f"Almacenamiento: {storage_label}")

try:
    df, data_warnings = analisis.validar_datos_minimos(site.site_id)
except Exception as exc:
    if storage_label != "CSV regional":
        repo = CSVRepository()
        storage_label = "CSV regional"
        analisis = ServicioAnalisis(repo)
        trazabilidad = ServicioTrazabilidad(repo)
        fallback_sites = {s.site_id: s for s in analisis.sitios_disponibles()}
        if site.site_id not in fallback_sites:
            st.error(f"No fue posible consultar la base de datos y el respaldo regional no cubre {site.name}.")
            st.stop()
        site = fallback_sites[site.site_id]
        df, data_warnings = analisis.validar_datos_minimos(site.site_id)
        st.warning("La base de datos no respondió; se utiliza el CSV regional de respaldo.")
    else:
        st.error(f"No se pudieron cargar los datos: {exc}")
        st.stop()

receiver_zone = None
candidates = df.copy()
if "contains_site" in candidates.columns and candidates["contains_site"].fillna(False).astype(bool).any():
    mask_receiver = candidates["contains_site"].fillna(False).astype(bool)
    receiver_zone = candidates.loc[mask_receiver].head(1).copy()
    candidates = candidates.loc[~mask_receiver].copy()
else:
    nearest_idx = candidates["distance_km"].astype(float).idxmin()
    if float(candidates.loc[nearest_idx, "distance_km"]) < 1.0:
        receiver_zone = candidates.loc[[nearest_idx]].copy()
        candidates = candidates.drop(index=nearest_idx).copy()

start = time.perf_counter()
ranked = escenarios.simular(candidates, reduction_pct=float(reduction_pct))
simulation_ms = (time.perf_counter() - start) * 1000.0

period_start = str(df["period_start"].dropna().iloc[0]) if "period_start" in df and not df["period_start"].dropna().empty else None
period_end = str(df["period_end"].dropna().iloc[0]) if "period_end" in df and not df["period_end"].dropna().empty else None
source_text = str(df["data_source"].dropna().iloc[0]) if "data_source" in df and not df["data_source"].dropna().empty else storage_label
cell_km = float(df["cell_km"].dropna().iloc[0]) if "cell_km" in df and not df["cell_km"].dropna().empty else float(DEFAULT_CELL_KM)

profile_coverage = 100.0 * ranked["screening_profile_available"].mean() if len(ranked) else 0.0
blocked_count = int(ranked["screening_detected"].sum())
max_screening_angle = float(ranked["terrain_screening_angle_deg"].max(skipna=True)) if ranked["terrain_screening_angle_deg"].notna().any() else 0.0
max_barrier = float(ranked["terrain_barrier_m"].max(skipna=True)) if ranked["terrain_barrier_m"].notna().any() else 0.0

for warning in data_warnings:
    st.warning(warning)

st.info(
    "El **ranking principal** usa radiancia VIIRS y propagación por distancia. NASADEM se incorpora como un "
    "**diagnóstico geométrico de apantallamiento**: informa si el terreno cruza la línea de visión y con qué ángulo. "
    "No se convierte el relieve en un porcentaje físico de luz bloqueada."
)

m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Sitio receptor", site.name)
m2.metric("Zonas analizadas", f"{len(ranked):,}".replace(",", "."))
m3.metric("Resolución", f"{cell_km:g} × {cell_km:g} km")
m4.metric("Reducción simulada", f"{reduction_pct} %")
m5.metric("Tiempo de cálculo", f"{simulation_ms:.1f} ms")

st.caption(
    f"Período VIIRS: {period_start or 'N/D'} a {period_end or 'N/D'} · "
    f"Modelo: {MODEL_VERSION} · Perfiles NASADEM: {profile_coverage:.0f}%"
)

analysis_tab, terrain_tab, model_tab, trace_tab = st.tabs(["Análisis", "Topografía", "Modelo", "Trazabilidad"])

with analysis_tab:
    state = st.session_state.get("ranking_table", {})
    selected_rows = []
    if isinstance(state, dict):
        selected_rows = state.get("selection", {}).get("rows", []) or []
    else:
        try:
            selected_rows = list(state.selection.rows)
        except Exception:
            selected_rows = []

    top = ranked.iloc[0]
    selected_zone_id = str(top["zone_id"])
    if selected_rows:
        pos = int(selected_rows[0])
        if 0 <= pos < len(ranked):
            selected_zone_id = str(ranked.iloc[pos]["zone_id"])
    selected_zone = ranked.loc[ranked["zone_id"].astype(str) == selected_zone_id].iloc[0]

    map_options = ["Prioridad"]
    if profile_coverage > 0:
        map_options.append("Screening topográfico")
    elif "relief_m" in ranked.columns and ranked["relief_m"].notna().any():
        map_options.append("Relieve local")
    map_view = st.radio("Vista del mapa", map_options, horizontal=True, label_visibility="collapsed")

    fig = go.Figure()
    hover = []
    for _, r in ranked.iterrows():
        angle = r.get("terrain_screening_angle_deg")
        barrier = r.get("terrain_barrier_m")
        text = (
            f"<b>{r['zone_id']}</b>"
            f"<br>Prioridad: #{int(r['priority_rank'])}"
            f"<br>Radiancia: {float(r['radiance']):.3f}"
            f"<br>Distancia: {float(r['distance_km']):.1f} km"
            f"<br>Screening: {r['screening_status']}"
        )
        if pd.notna(angle):
            text += f"<br>Ángulo screening: {float(angle):.2f}°"
        if pd.notna(barrier):
            text += f"<br>Barrera sobre LOS: {float(barrier):.0f} m"
        hover.append(text)

    if map_view == "Prioridad":
        marker_color = ranked["priority_score"]
        colorscale, cmin, cmax, colorbar_title = "Viridis", 0.0, 100.0, "Prioridad"
    elif map_view == "Screening topográfico":
        marker_color = ranked["terrain_screening_angle_deg"].fillna(0.0)
        colorscale, cmin = "YlOrRd", 0.0
        cmax = max(0.5, float(marker_color.quantile(0.99)))
        colorbar_title = "Ángulo (°)"
    else:
        marker_color = ranked["relief_m"].fillna(0.0)
        colorscale, cmin = "Earth", float(marker_color.min())
        cmax = max(cmin + 1.0, float(marker_color.quantile(0.99)))
        colorbar_title = "Relieve (m)"

    fig.add_trace(go.Scattergeo(
        lat=ranked["latitude"], lon=ranked["longitude"], mode="markers",
        text=hover, hoverinfo="text",
        marker=dict(size=10, color=marker_color, colorscale=colorscale, cmin=cmin, cmax=cmax,
                    colorbar=dict(title=colorbar_title), line=dict(width=0.3)),
        name="Zonas",
    ))
    fig.add_trace(go.Scattergeo(
        lat=[float(selected_zone["latitude"])], lon=[float(selected_zone["longitude"])], mode="markers+text",
        marker=dict(size=28, symbol="circle-open", line=dict(width=4, color="crimson"), color="crimson"),
        text=[f"{selected_zone_id} · #{int(selected_zone['priority_rank'])}"], textposition="top center",
        hovertext=[f"Zona seleccionada: {selected_zone_id}<br>Prioridad: #{int(selected_zone['priority_rank'])}"],
        hoverinfo="text", name="Zona seleccionada",
    ))
    if receiver_zone is not None:
        rz = receiver_zone.iloc[0]
        fig.add_trace(go.Scattergeo(
            lat=[float(rz["latitude"])], lon=[float(rz["longitude"])], mode="markers",
            marker=dict(size=15, symbol="square-open", line=dict(width=2)),
            text=[f"{rz['zone_id']} · Celda receptora"], hoverinfo="text", name="Celda receptora",
        ))
    fig.add_trace(go.Scattergeo(
        lat=[site.latitude], lon=[site.longitude], mode="markers+text",
        marker=dict(size=17, symbol="star"), text=[site.name], textposition="top center", name="Sitio receptor",
    ))

    pad = 0.12
    fig.update_geos(
        projection_type="mercator", showland=True, showcountries=True, showcoastlines=True,
        lataxis_range=[float(ranked.latitude.min()) - pad, float(ranked.latitude.max()) + pad],
        lonaxis_range=[float(ranked.longitude.min()) - pad, float(ranked.longitude.max()) + pad], resolution=50,
    )
    fig.update_layout(height=720, margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h"))
    st.plotly_chart(fig, use_container_width=True)

    st.subheader(f"Zona seleccionada · {selected_zone_id}")
    z1, z2, z3, z4, z5, z6 = st.columns(6)
    z1.metric("Prioridad", f"#{int(selected_zone['priority_rank'])}")
    z2.metric("Radiancia", f"{float(selected_zone['radiance']):.3f}")
    z3.metric("Distancia", f"{float(selected_zone['distance_km']):.1f} km")
    z4.metric("Beneficio relativo", f"{float(selected_zone['relative_benefit']):.1f}%")
    z5.metric("Screening", str(selected_zone["screening_status"]))
    angle = selected_zone.get("terrain_screening_angle_deg")
    z6.metric("Ángulo screening", "N/D" if pd.isna(angle) else f"{float(angle):.2f}°")

    with st.expander("Detalles territoriales y topográficos"):
        details = {
            "Rank brillo": int(selected_zone["brightness_rank"]),
            "α(d)": round(float(selected_zone["distance_exponent"]), 3),
            "Azimut (°)": None if pd.isna(selected_zone.get("azimuth_deg")) else round(float(selected_zone["azimuth_deg"]), 2),
            "Elevación zona (m)": None if pd.isna(selected_zone.get("zone_elevation_m")) else round(float(selected_zone["zone_elevation_m"]), 1),
            "Δ elevación zona-receptor (m)": None if pd.isna(selected_zone.get("elevation_diff_m")) else round(float(selected_zone["elevation_diff_m"]), 1),
            "Relieve local (m)": None if pd.isna(selected_zone.get("relief_m")) else round(float(selected_zone["relief_m"]), 1),
            "Barrera sobre línea de visión (m)": None if pd.isna(selected_zone.get("terrain_barrier_m")) else round(float(selected_zone["terrain_barrier_m"]), 1),
            "Ángulo screening (°)": None if pd.isna(selected_zone.get("terrain_screening_angle_deg")) else round(float(selected_zone["terrain_screening_angle_deg"]), 3),
            "Escenario estricto rank": int(selected_zone["priority_rank_strict_screening"]),
        }
        st.json(details)

    st.subheader("Ranking de beneficio marginal")
    st.caption("El ranking principal no aplica una penalización topográfica arbitraria. El screening se informa como diagnóstico independiente.")
    cols = [
        "priority_rank", "zone_id", "radiance", "distance_km", "relative_benefit",
        "screening_status", "terrain_screening_angle_deg", "brightness_rank",
    ]
    show = ranked[cols].copy().rename(columns={
        "priority_rank": "Prioridad", "zone_id": "Zona", "radiance": "Radiancia",
        "distance_km": "Distancia (km)", "relative_benefit": "Beneficio relativo (%)",
        "screening_status": "Screening", "terrain_screening_angle_deg": "Ángulo screening (°)",
        "brightness_rank": "Rank brillo",
    })
    show["Radiancia"] = show["Radiancia"].round(4)
    show["Distancia (km)"] = show["Distancia (km)"].round(2)
    show["Beneficio relativo (%)"] = show["Beneficio relativo (%)"].round(2)
    show["Ángulo screening (°)"] = show["Ángulo screening (°)"].round(3)
    st.dataframe(show, use_container_width=True, hide_index=True, height=430, key="ranking_table", on_select="rerun", selection_mode="single-row")

    c1, c2 = st.columns([1, 3])
    with c1:
        st.download_button(
            "Descargar ranking CSV", exportacion.ranking_csv(ranked, site_id=site.site_id),
            file_name=f"ranking_{site.site_id}_{reduction_pct}.csv", mime="text/csv", use_container_width=True,
        )
    with c2:
        st.caption("Con el modelo lineal actual, 10/20/30% cambia la magnitud del beneficio, no el orden del ranking.")

    with st.expander("Diagnóstico · ¿brillo = prioridad?"):
        scatter = px.scatter(
            ranked, x="radiance", y="priority_score", hover_name="zone_id",
            hover_data={"distance_km": ":.1f", "screening_status": True, "brightness_rank": True, "priority_rank": True},
            labels={"radiance": "Radiancia VIIRS", "priority_score": "Percentil de prioridad (0–100)"},
        )
        scatter.update_layout(height=430, margin=dict(l=10, r=10, t=20, b=10))
        scatter.update_yaxes(range=[0, 100])
        st.plotly_chart(scatter, use_container_width=True)

with terrain_tab:
    st.subheader("Screening topográfico NASADEM")
    st.write(
        "Para cada zona–observatorio, el ETL puede muestrear el perfil de elevación NASADEM y comprobar si el terreno "
        "sobresale de la línea recta fuente–receptor. El resultado se expresa como **altura de barrera** y **ángulo de screening**."
    )

    t1, t2, t3, t4 = st.columns(4)
    t1.metric("Cobertura de perfiles", f"{profile_coverage:.0f}%")
    t2.metric("Trayectorias con barrera", f"{blocked_count}")
    t3.metric("Ángulo máximo", f"{max_screening_angle:.2f}°")
    t4.metric("Barrera máxima", f"{max_barrier:.0f} m")

    if profile_coverage <= 0:
        st.warning(
            "El CSV actual todavía no contiene perfiles fuente–receptor. La elevación y el relieve local siguen disponibles, "
            "pero para activar el screening geométrico hay que regenerar `viirs_coquimbo.csv` con el ETL actualizado."
        )
        if "relief_m" in ranked.columns and ranked["relief_m"].notna().any():
            relief_top = ranked.nlargest(20, "relief_m")[["zone_id", "relief_m", "zone_elevation_m", "distance_km"]].copy()
            relief_top = relief_top.rename(columns={"zone_id": "Zona", "relief_m": "Relieve local (m)", "zone_elevation_m": "Elevación (m)", "distance_km": "Distancia (km)"})
            st.dataframe(relief_top, use_container_width=True, hide_index=True)
    else:
        st.caption(
            "Ángulo > 0° significa que alguna muestra del terreno cruza la línea de visión geométrica. "
            "Esto no equivale a un porcentaje de skyglow bloqueado."
        )

        top_screen = ranked.loc[ranked["screening_profile_available"]].nlargest(15, "terrain_screening_angle_deg").sort_values("terrain_screening_angle_deg")
        bar = px.bar(
            top_screen, x="terrain_screening_angle_deg", y="zone_id", orientation="h",
            labels={"terrain_screening_angle_deg": "Ángulo de screening (°)", "zone_id": "Zona"},
            hover_data={"terrain_barrier_m": ":.0f", "priority_rank": True, "radiance": ":.3f"},
        )
        bar.update_layout(height=500, margin=dict(l=10, r=10, t=20, b=10))
        st.plotly_chart(bar, use_container_width=True)

        st.subheader("Escenario geométrico estricto · sensibilidad")
        st.info(
            "Como análisis de sensibilidad, la app calcula un escenario extremo donde una trayectoria con barrera DEM se considera "
            "geométricamente oculta y su contribución directa se anula. **No es el ranking principal ni una predicción física completa**: "
            "sirve para mostrar cuánto podría importar el relieve si solo consideráramos línea de visión."
        )
        sensitivity = ranked.copy()
        sensitivity["Cambio absoluto"] = sensitivity["strict_screening_rank_delta"].abs()
        sensitivity = sensitivity.nlargest(25, "Cambio absoluto")[[
            "zone_id", "priority_rank", "priority_rank_strict_screening", "strict_screening_rank_delta",
            "terrain_screening_angle_deg", "terrain_barrier_m", "screening_status",
        ]].rename(columns={
            "zone_id": "Zona", "priority_rank": "Rank principal",
            "priority_rank_strict_screening": "Rank screening estricto",
            "strict_screening_rank_delta": "Δ rank escenario estricto",
            "terrain_screening_angle_deg": "Ángulo screening (°)",
            "terrain_barrier_m": "Barrera (m)", "screening_status": "Screening",
        })
        st.dataframe(sensitivity, use_container_width=True, hide_index=True, height=470)

with model_tab:
    st.subheader("Modelo principal")
    st.latex(r"\alpha(d)=2.3\left(\frac{d}{350}\right)^{0.28}")
    st.latex(r"C_i \propto L_i\,d_i^{-\alpha(d_i)}")
    st.write(
        "**Lᵢ** es radiancia VIIRS y **dᵢ** es distancia real al receptor. El exponente α(d) aumenta con la distancia. "
        "La celda que contiene al receptor se excluye del ranking."
    )

    st.subheader("Screening geométrico")
    st.latex(r"\theta_s=\max_j\left[\arctan\left(\frac{z_j-z_s}{x_j}\right)\right]-\arctan\left(\frac{z_r-z_s}{D}\right)")
    st.write(
        "El perfil NASADEM se muestrea entre la zona y el receptor. Si **θₛ > 0**, alguna elevación del terreno sobresale de la "
        "línea de visión directa. También se registra la altura máxima de esa barrera sobre la línea fuente–receptor."
    )
    st.caption(
        "La topografía no se convierte en un porcentaje de atenuación del skyglow porque ese efecto requeriría un modelo radiativo atmosférico calibrado."
    )

    q1, q2, q3 = st.columns(3)
    q1.metric("Cobertura perfiles", f"{profile_coverage:.0f}%")
    q2.metric("Modelo de distancia", "α(d) variable")
    q3.metric("Resolución territorial", f"{cell_km:g} × {cell_km:g} km")

    st.subheader("Cómo cambia α(d)")
    sample_distances = pd.Series([1, 5, 10, 20, 50, 100, 300], dtype=float)
    alpha_table = pd.DataFrame({"Distancia (km)": sample_distances.astype(int), "α(d)": duriscoe_alpha(sample_distances).round(3)})
    st.dataframe(alpha_table, use_container_width=True, hide_index=True)

    st.subheader("Alcance")
    st.info(
        "El sistema prioriza territorios para análisis o intervención posterior. No identifica luminarias individuales, "
        "no certifica cumplimiento de la Norma Lumínica y no sustituye un modelo completo de transferencia radiativa."
    )

with trace_tab:
    st.subheader("Metadatos de la ejecución")
    meta = {
        "Sitio": site.name,
        "Almacenamiento": storage_label,
        "Fuente": source_text,
        "Período inicial": period_start or "N/D",
        "Período final": period_end or "N/D",
        "Modelo": MODEL_VERSION,
        "Modelo de distancia": "Duriscoe 2018 · α(d) variable",
        "Cobertura perfiles NASADEM (%)": round(profile_coverage, 2),
        "Trayectorias con barrera": blocked_count,
        "Reducción (%)": float(reduction_pct),
        "Zonas candidatas": int(len(ranked)),
        "Resolución territorial": f"{cell_km:g} × {cell_km:g} km",
        "Tiempo simulación (ms)": round(simulation_ms, 3),
    }
    st.json(meta)

    if storage_label == "PostgreSQL/PostGIS":
        signature = (site.site_id, reduction_pct, MODEL_VERSION, period_start, period_end)
        if st.session_state.get("registered_signature") != signature:
            st.session_state["execution_id"] = None
            try:
                execution_id = trazabilidad.registrar(
                    site_id=site.site_id, reduction_pct=float(reduction_pct), model_version=MODEL_VERSION,
                    alpha=0.0, spatial_scale_km=0.0, source_label=source_text, df_source=df, results=ranked,
                )
                st.session_state["registered_signature"] = signature
                st.session_state["execution_id"] = execution_id
            except Exception as exc:
                st.warning(f"La simulación se ejecutó, pero no pudo registrarse en la base: {exc}")
        if st.session_state.get("execution_id"):
            st.success(f"Ejecución registrada: {st.session_state['execution_id']}")
    else:
        st.caption("En modo CSV la ejecución no se persiste. PostGIS puede activarse posteriormente sin cambiar el modelo ni la interfaz.")
