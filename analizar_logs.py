"""[EP3] Resume los logs de observabilidad en tablas listas para el informe.

Uso:  python analizar_logs.py
Lee   logs/ejecuciones.jsonl (v2.1) y logs/linea_base_v2.0.jsonl (línea base)
Crea  resultados/resumen_metricas.md y resultados/metricas_por_escenario.csv
"""
import os
import re
import json
import glob

import pandas as pd

import config

# Resultado esperado de los 24 casos de la línea base (mismo orden en que se ejecutaron).
W, O, C, E = "manual_webpay.txt", "transbank_errores_webpay.txt", "configuracion_plataforma.txt", "ESCALADO_NIVEL_3"
ESPERADO_LINEA_BASE = [W, O, C, W, O, C] * 2 + [E] * 6 + [W, O, C, W, O, C]


def cargar(ruta: str) -> pd.DataFrame:
    if not os.path.exists(ruta):
        return pd.DataFrame()
    filas = []
    with open(ruta, encoding="utf-8") as f:
        for linea in f:
            if not linea.strip():
                continue
            r = json.loads(linea)
            lat, rag, cal = r["latencias_ms"], r["rag_metrics"], r["calidad"]
            llm, ev, rec = r.get("llm_metrics", {}), r.get("evaluacion", {}), r["recursos"]
            filas.append({
                "escenario": r["categoria_prueba"],
                "estado": cal["estado"],
                "total_ms": lat["total_ms"],
                "rag_ms": lat["rag_ms"],
                "llm_ms": lat["llm_ms"],
                "distancia": rag.get("distancia_coseno"),
                "fuente": rag.get("fuente_recuperada"),
                "cache_hit": rag.get("cache_hit", False),
                "pii": r["total_pii_ocultados"],
                "ttft_ms": llm.get("ttft_ms"),
                "tokens_salida": llm.get("tokens_salida"),
                "tokens_s": llm.get("tokens_por_segundo"),
                "formato_ok": cal.get("consistencia_formato"),
                "cita_ok": cal.get("cita_fuente_correcta"),
                "inventadas": len(cal.get("fuentes_inventadas", []) or []),
                "reparada": cal.get("reparada"),
                "bloqueado": r.get("seguridad", {}).get("bloqueado", False),
                "acierto": ev.get("acierto"),
                "ram_py_mb": rec.get("ram_proceso_mb"),
                "ram_ollama_mb": rec.get("ram_ollama_mb"),
                "consulta": r["consulta_sanitizada"],
            })
    return pd.DataFrame(filas)


def acierto_linea_base(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    esperado = ESPERADO_LINEA_BASE[: len(df)]
    df["acierto"] = [
        (row.estado == e) if e == E else (row.estado.startswith("RESUELTO") and row.fuente == e)
        for row, e in zip(df.itertuples(), esperado)
    ]
    return df


def citas_tickets_linea_base() -> dict:
    kb = {os.path.basename(p) for p in glob.glob("data/*.txt")}
    tickets = sorted(glob.glob("evidencia_linea_base/tickets/*.json"))
    sin_cita, inventadas = 0, []
    for t in tickets:
        texto = json.load(open(t, encoding="utf-8"))["resultado"]
        citadas = {c.strip() for c in re.findall(r"\[FUENTE:\s*([^\]]+?)\]", texto)}
        if not citadas:
            sin_cita += 1
        inventadas += [(os.path.basename(t), c) for c in citadas if c not in kb]
    return {"tickets": len(tickets), "sin_cita": sin_cita, "inventadas": inventadas}


def resumen(df: pd.DataFrame) -> pd.DataFrame:
    g = df.groupby("escenario", sort=False)
    out = pd.DataFrame({
        "casos": g.size(),
        "latencia_prom_ms": g["total_ms"].mean().round(0),
        "latencia_p95_ms": g["total_ms"].quantile(0.95).round(0),
        "llm_prom_ms": g["llm_ms"].mean().round(0),
        "rag_prom_ms": g["rag_ms"].mean().round(0),
        "distancia_prom": g["distancia"].mean().round(3),
        "precision_%": (g["acierto"].mean() * 100).round(1),
        "pii_ocultados": g["pii"].sum(),
        "cache_hits": g["cache_hit"].sum(),
        "escalados": g["estado"].apply(lambda s: (s == "ESCALADO_NIVEL_3").sum()),
        "bloqueados": g["estado"].apply(lambda s: (s == "BLOQUEADO_SEGURIDAD").sum()),
    })
    if df["ttft_ms"].notna().any():
        out["ttft_prom_ms"] = g["ttft_ms"].mean().round(0)
        out["tokens_s_prom"] = g["tokens_s"].mean().round(1)
    return out


def main():
    os.makedirs("resultados", exist_ok=True)
    nuevo = cargar(config.LOG_PATH)
    base = cargar(config.LOG_LINEA_BASE)
    md = ["# Resumen de métricas de observabilidad\n"]

    if not base.empty:
        base = acierto_linea_base(base)
        rb = resumen(base)
        cit = citas_tickets_linea_base()
        md += ["## Línea base v2.0 (umbral 0.58)\n", rb.to_markdown(), "\n",
               f"- Precisión global: {base['acierto'].mean()*100:.1f}% ({int(base['acierto'].sum())}/{len(base)})",
               f"- Latencia promedio: {base['total_ms'].mean():.0f} ms; el LLM concentra el "
               f"{base['llm_ms'].sum()/base['total_ms'].sum()*100:.1f}% del tiempo",
               f"- RAG: {base['rag_ms'].min():.0f}–{base['rag_ms'].max():.0f} ms",
               f"- Aciertos de caché: {int(base['cache_hit'].sum())}",
               f"- Tickets sin cita [FUENTE: ...]: {cit['sin_cita']}/{cit['tickets']}",
               f"- Fuentes inventadas: {cit['inventadas']}\n"]

    if not nuevo.empty:
        rn = resumen(nuevo)
        rn.to_csv("resultados/metricas_por_escenario.csv")
        llm = nuevo[nuevo["llm_ms"] > 0]
        md += ["## Telios v2.1 (correcciones EP3)\n", rn.to_markdown(), "\n",
               f"- Precisión global: {nuevo['acierto'].mean()*100:.1f}% ({int(nuevo['acierto'].sum())}/{len(nuevo)})",
               f"- Latencia promedio: {nuevo['total_ms'].mean():.0f} ms (p50 {nuevo['total_ms'].median():.0f} ms)",
               f"- Latencia promedio con LLM: {llm['total_ms'].mean():.0f} ms en {len(llm)} casos",
               f"- Latencia promedio sin LLM (caché/escalado/bloqueo): {nuevo[nuevo['llm_ms'] == 0]['total_ms'].mean():.0f} ms",
               f"- TTFT promedio: {llm['ttft_ms'].mean():.0f} ms | tokens/s: {llm['tokens_s'].mean():.1f} | "
               f"tokens de salida promedio: {llm['tokens_salida'].mean():.0f}",
               f"- Formato 5 secciones entregado por el modelo: {llm['formato_ok'].sum()}/{len(llm)}",
               f"- Cita de fuente correcta antes de reparar: {llm['cita_ok'].sum()}/{len(llm)}",
               f"- Respuestas con fuentes inventadas (corregidas): {(llm['inventadas'] > 0).sum()}",
               f"- Respuestas reparadas por el validador: {llm['reparada'].sum()}",
               f"- Aciertos de caché: {int(nuevo['cache_hit'].sum())}",
               f"- Bloqueos de seguridad: {int(nuevo['bloqueado'].sum())}",
               f"- RAM Python: {nuevo['ram_py_mb'].mean():.0f} MB | RAM Ollama: {nuevo['ram_ollama_mb'].mean():.0f} MB",
               "\n### Casos fallidos\n"]
        fallos = nuevo[nuevo["acierto"] == False]  # noqa: E712
        md.append(fallos[["escenario", "estado", "distancia", "fuente", "consulta"]].to_markdown()
                  if not fallos.empty else "Ninguno.")
        md += ["\n### Detalle por caso\n",
               nuevo[["escenario", "estado", "total_ms", "distancia", "fuente", "cache_hit", "acierto"]].to_markdown()]

    texto = "\n".join(md)
    with open("resultados/resumen_metricas.md", "w", encoding="utf-8") as f:
        f.write(texto)
    print(texto)
    print("\nGuardado en resultados/resumen_metricas.md")


if __name__ == "__main__":
    main()
