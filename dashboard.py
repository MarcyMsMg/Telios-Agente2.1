"""Dashboard de observabilidad de Telios (Streamlit + Plotly).

[EP3] Cambios respecto a la v2.0:
- El umbral se lee de config.py (antes la línea roja estaba fija en 0.58).
- Nuevos indicadores: precisión, TTFT, tokens/s, aciertos de caché, bloqueos de seguridad,
  fuentes inventadas y RAM de Ollama (antes solo RAM de Python).
- Comparación contra la línea base v2.0.
- Explorador de trazas: cascada de spans de una ejecución (session -> trace -> spans).
"""
import os
import json

import pandas as pd
import plotly.express as px
import streamlit as st

import config

st.set_page_config(page_title="Telios AI - Observabilidad", page_icon="📊", layout="wide")


@st.cache_data(ttl=10)
def cargar(ruta: str) -> tuple[pd.DataFrame, dict]:
    if not os.path.exists(ruta):
        return pd.DataFrame(), {}
    filas, spans = [], {}
    with open(ruta, encoding="utf-8") as f:
        for linea in f:
            if not linea.strip():
                continue
            r = json.loads(linea)
            lat, rag, cal, rec = r["latencias_ms"], r["rag_metrics"], r["calidad"], r["recursos"]
            llm, ev, seg = r.get("llm_metrics", {}), r.get("evaluacion", {}), r.get("seguridad", {})
            filas.append({
                "session_id": r.get("session_id", "-"),
                "trace_id": r["trace_id"],
                "timestamp": r["timestamp"],
                "escenario": r["categoria_prueba"],
                "estado": cal["estado"],
                "consulta_sanitizada": r["consulta_sanitizada"],
                "pii_ocultados": r["total_pii_ocultados"],
                "anonimizador_ms": lat["anonimizador_ms"],
                "seguridad_ms": lat.get("seguridad_ms", 0.0),
                "rag_ms": lat["rag_ms"],
                "llm_ms": lat["llm_ms"],
                "ticket_ms": lat["ticket_ms"],
                "total_ms": lat["total_ms"],
                "cache_hit": rag.get("cache_hit", False),
                "distancia_coseno": rag.get("distancia_coseno"),
                "fuente": rag.get("fuente_recuperada"),
                "ttft_ms": llm.get("ttft_ms"),
                "tokens_salida": llm.get("tokens_salida"),
                "tokens_por_segundo": llm.get("tokens_por_segundo"),
                "ram_python_mb": rec.get("ram_proceso_mb"),
                "ram_ollama_mb": rec.get("ram_ollama_mb"),
                "cpu_pct": rec.get("cpu_porcentaje"),
                "formato_ok": cal.get("consistencia_formato"),
                "cita_ok": cal.get("cita_fuente_correcta"),
                "fuentes_inventadas": len(cal.get("fuentes_inventadas", []) or []),
                "reparada": cal.get("reparada"),
                "bloqueado": seg.get("bloqueado", False),
                "motivo_bloqueo": seg.get("motivo"),
                "acierto": ev.get("acierto"),
            })
            spans[r["trace_id"]] = r.get("spans", [])
    return pd.DataFrame(filas), spans


st.title("📊 Telios AI v2.1 — Observabilidad y Trazabilidad (EP3)")
st.caption("Latencia, precisión RAG, recursos, seguridad y cumplimiento Ley N° 21.719 a partir de logs/ejecuciones.jsonl")

df, spans_por_traza = cargar(config.LOG_PATH)
base, _ = cargar(config.LOG_LINEA_BASE)

if df.empty:
    st.warning("No hay registros en logs/ejecuciones.jsonl. Ejecuta primero: python test_observabilidad.py")
    st.stop()

# ---------------- Filtros ----------------
st.sidebar.header("Filtros")
esc_sel = st.sidebar.multiselect("Escenario", df["escenario"].unique(), default=list(df["escenario"].unique()))
est_sel = st.sidebar.multiselect("Estado", df["estado"].unique(), default=list(df["estado"].unique()))
f = df[df["escenario"].isin(esc_sel) & df["estado"].isin(est_sel)].copy()
con_llm = f[f["llm_ms"] > 0]

# ---------------- KPIs ----------------
k = st.columns(6)
k[0].metric("Ejecuciones", len(f))
precision = f["acierto"].dropna()
k[1].metric("Precisión", f"{precision.mean()*100:.1f}%" if len(precision) else "—", help="Casos con el resultado esperado")
k[2].metric("Latencia p50", f"{f['total_ms'].median()/1000:.1f} s")
k[3].metric("Latencia p95", f"{f['total_ms'].quantile(0.95)/1000:.1f} s")
k[4].metric("TTFT promedio", f"{con_llm['ttft_ms'].mean()/1000:.1f} s" if len(con_llm) else "—")
k[5].metric("Tokens/s", f"{con_llm['tokens_por_segundo'].mean():.1f}" if len(con_llm) else "—")
k = st.columns(6)
k[0].metric("Aciertos de caché", int(f["cache_hit"].sum()))
k[1].metric("PII ocultados", int(f["pii_ocultados"].sum()))
k[2].metric("Bloqueos de seguridad", int(f["bloqueado"].sum()))
k[3].metric("Formato 5 secciones (modelo)", f"{con_llm['formato_ok'].mean()*100:.0f}%" if len(con_llm) else "—")
k[4].metric("Fuentes inventadas", int(f["fuentes_inventadas"].sum()))
k[5].metric("RAM Ollama prom.", f"{f['ram_ollama_mb'].mean():.0f} MB")

st.divider()

# ---------------- Fila 1 ----------------
c1, c2 = st.columns(2)
with c1:
    st.subheader("1. Latencia por etapa y escenario (cuellos de botella)")
    etapas = ["anonimizador_ms", "seguridad_ms", "rag_ms", "llm_ms", "ticket_ms"]
    d = f.groupby("escenario")[etapas].mean().reset_index().melt(id_vars="escenario", var_name="Etapa", value_name="ms")
    st.plotly_chart(px.bar(d, x="escenario", y="ms", color="Etapa", barmode="stack",
                           labels={"ms": "Latencia promedio (ms)", "escenario": "Escenario"}),
                    use_container_width=True)
with c2:
    st.subheader(f"2. Distancia coseno vs. umbral ({config.UMBRAL_DISTANCIA})")
    d = f[(~f["cache_hit"]) & f["distancia_coseno"].notna()].reset_index(drop=True)
    d["n"] = d.index + 1
    fig = px.scatter(d, x="n", y="distancia_coseno", color="escenario", symbol="estado",
                     hover_data=["consulta_sanitizada", "fuente"],
                     labels={"n": "N° consulta (sin caché)", "distancia_coseno": "Distancia coseno (menor = más similar)"})
    fig.add_hline(y=config.UMBRAL_DISTANCIA, line_dash="dash", line_color="red",
                  annotation_text=f"Umbral actual {config.UMBRAL_DISTANCIA}")
    fig.add_hline(y=config.UMBRAL_LINEA_BASE, line_dash="dot", line_color="gray",
                  annotation_text=f"Umbral línea base {config.UMBRAL_LINEA_BASE}")
    st.plotly_chart(fig, use_container_width=True)

# ---------------- Fila 2 ----------------
c1, c2 = st.columns(2)
with c1:
    st.subheader("3. Precisión por escenario")
    d = f.dropna(subset=["acierto"]).groupby("escenario")["acierto"].mean().mul(100).reset_index()
    st.plotly_chart(px.bar(d, x="escenario", y="acierto", range_y=[0, 105], text_auto=".0f",
                           labels={"acierto": "% de casos correctos", "escenario": "Escenario"}),
                    use_container_width=True)
with c2:
    st.subheader("4. Distribución de estados (guardrails)")
    st.plotly_chart(px.pie(f, names="estado", hole=0.4), use_container_width=True)

# ---------------- Fila 3 ----------------
c1, c2 = st.columns(2)
with c1:
    st.subheader("5. Uso de recursos por ejecución")
    d = f.reset_index(drop=True)
    d["n"] = d.index + 1
    d = d.melt(id_vars="n", value_vars=["ram_python_mb", "ram_ollama_mb"], var_name="Proceso", value_name="MB")
    st.plotly_chart(px.line(d, x="n", y="MB", color="Proceso", markers=True,
                            labels={"n": "Secuencia de ejecución"}), use_container_width=True)
with c2:
    st.subheader("6. Velocidad del LLM: TTFT vs tokens generados")
    if len(con_llm):
        st.plotly_chart(px.scatter(con_llm, x="tokens_salida", y="llm_ms", color="escenario", size="ttft_ms",
                                   hover_data=["tokens_por_segundo"],
                                   labels={"tokens_salida": "Tokens generados", "llm_ms": "Latencia LLM (ms)"}),
                        use_container_width=True)

# ---------------- Comparación con línea base ----------------
if not base.empty:
    st.divider()
    st.subheader("7. Comparación: línea base v2.0 (umbral 0.58) vs v2.1")
    comunes = [e for e in base["escenario"].unique() if e in df["escenario"].unique()]
    filas = []
    for nombre, datos in (("v2.0 línea base", base), ("v2.1 actual", df)):
        for e in comunes:
            s = datos[datos["escenario"] == e]
            filas.append({"versión": nombre, "escenario": e, "latencia_prom_s": s["total_ms"].mean() / 1000,
                          "% escalado": (s["estado"] == "ESCALADO_NIVEL_3").mean() * 100,
                          "aciertos_cache": int(s["cache_hit"].sum())})
    comp = pd.DataFrame(filas)
    c1, c2 = st.columns(2)
    c1.plotly_chart(px.bar(comp, x="escenario", y="latencia_prom_s", color="versión", barmode="group",
                           labels={"latencia_prom_s": "Latencia promedio (s)"}), use_container_width=True)
    c2.plotly_chart(px.bar(comp, x="escenario", y="% escalado", color="versión", barmode="group"),
                    use_container_width=True)

# ---------------- Explorador de trazas ----------------
st.divider()
st.subheader("8. Explorador de trazas (session → trace → spans)")
opciones = f["trace_id"].tolist()
etiqueta = {r.trace_id: f"{r.escenario} | {r.estado} | {r.total_ms/1000:.1f} s | {r.trace_id[:8]}" for r in f.itertuples()}
sel = st.selectbox("Traza", opciones, format_func=lambda t: etiqueta[t])
spans = pd.DataFrame(spans_por_traza.get(sel, []))
if not spans.empty:
    fila = f[f["trace_id"] == sel].iloc[0]
    st.caption(f"session_id: {fila['session_id']} · trace_id: {sel}")
    hijos = spans[spans["parent_span_id"].notna()]
    st.plotly_chart(px.bar(hijos, x="duracion_ms", y="nombre", base="inicio_ms", orientation="h", color="tipo",
                           hover_data=["span_id", "parent_span_id", "estado"],
                           labels={"duracion_ms": "ms desde el inicio de la traza", "nombre": "Span"}),
                    use_container_width=True)
    with st.expander("Detalle de spans (JSON)"):
        st.json(spans.to_dict(orient="records"))

# ---------------- Tabla de auditoría ----------------
st.divider()
st.subheader("9. Registro de auditoría (sin datos personales — Ley N° 21.719)")
cols = ["timestamp", "trace_id", "escenario", "estado", "acierto", "total_ms", "distancia_coseno",
        "fuente", "cache_hit", "pii_ocultados", "motivo_bloqueo", "consulta_sanitizada"]
st.dataframe(f[cols], use_container_width=True)
st.download_button("⬇️ Exportar CSV", f.to_csv(index=False).encode("utf-8"),
                   file_name="telios_observabilidad_ep3.csv", mime="text/csv")
