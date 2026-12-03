import re
import sys
import time

import ollama

import config
from agent.tools import (
    sanitizar_con_metricas,
    normalizar_consulta,
    consultar_cache,
    guardar_en_cache,
    consultar_rag_detallado,
    fuentes_disponibles,
    guardar_ticket,
)
from agent.security import evaluar_entrada, evaluar_contexto
from agent.observer import Traza, registrar_ejecucion, nuevo_session_id

SECCIONES_OBLIGATORIAS = [
    "1. Tipo de Problema",
    "2. Posible Causa Raíz",
    "3. Pasos de Solución Recomendados",
    "4. Fuentes Consultadas",
    "5. Borrador de Respuesta para el Cliente",
]

RESPUESTA_ESCALADO = (
    "**1. Tipo de Problema:** Incidencia sin cobertura en la base de conocimiento.\n"
    "**2. Posible Causa Raíz:** No determinada; fuera del alcance documental de Nivel 2.\n"
    "**3. Pasos de Solución Recomendados:** Escalar el ticket a Soporte Nivel 3.\n"
    "**4. Fuentes Consultadas:** Sin información suficiente en la base de conocimiento.\n"
    "**5. Borrador de Respuesta para el Cliente:** Estimado cliente, hemos recibido su solicitud "
    "y la estamos derivando a un especialista de Nivel 3. Le contactaremos a la brevedad.\n\n"
    "Equipo de Soporte Telios"
)

RESPUESTA_BLOQUEO = (
    "**1. Tipo de Problema:** Solicitud bloqueada por política de seguridad ({motivo}).\n"
    "**2. Posible Causa Raíz:** La consulta contiene instrucciones no permitidas o excede el tamaño máximo.\n"
    "**3. Pasos de Solución Recomendados:** Revisión manual por el supervisor de soporte.\n"
    "**4. Fuentes Consultadas:** No aplica (la solicitud no se envió al modelo).\n"
    "**5. Borrador de Respuesta para el Cliente:** Estimado cliente, no pudimos procesar su solicitud "
    "en el formato recibido. Un especialista revisará su caso.\n\nEquipo de Soporte Telios"
)


def _campo(obj, clave, defecto=None):
    """Lee un campo de la respuesta de Ollama (objeto o diccionario, según la versión)."""
    if isinstance(obj, dict):
        return obj.get(clave, defecto)
    return getattr(obj, clave, defecto)


def generar_con_metricas(prompt: str, modelo: str) -> tuple[str, dict]:
    """[EP3] Llama al LLM en modo streaming para medir TTFT, tokens y velocidad.

    En la v2.0 se usaba langchain_community.llms.Ollama.invoke(), que solo entrega el texto.
    El cliente oficial de Ollama entrega además los contadores de tokens (materia 3.1.1).
    Mismo modelo y misma temperatura (0.1) que antes.
    """
    t0 = time.perf_counter()
    ttft_ms, partes, final = None, [], None
    for chunk in ollama.generate(model=modelo, prompt=prompt, stream=True,
                                 options={"temperature": config.TEMPERATURA_LLM}):
        texto = _campo(chunk, "response", "") or ""
        if texto and ttft_ms is None:
            ttft_ms = (time.perf_counter() - t0) * 1000
        partes.append(texto)
        if _campo(chunk, "done"):
            final = chunk

    tokens_salida = _campo(final, "eval_count", 0) or 0
    eval_ns = _campo(final, "eval_duration", 0) or 0
    info = {
        "modelo": modelo,
        "tokens_entrada": _campo(final, "prompt_eval_count", 0) or 0,
        "tokens_salida": tokens_salida,
        "ttft_ms": round(ttft_ms, 2) if ttft_ms is not None else None,
        "tokens_por_segundo": round(tokens_salida / (eval_ns / 1e9), 2) if eval_ns else None,
        "carga_modelo_ms": round((_campo(final, "load_duration", 0) or 0) / 1e6, 2),
    }
    return "".join(partes), info


def _reemplazar_seccion_4(respuesta: str, fuente: str) -> str:
    bajo = respuesta.lower()
    i4 = bajo.find("4. fuentes consultadas")
    nueva = f"**4. Fuentes Consultadas**\n[FUENTE: {fuente}]\n\n"
    if i4 == -1:
        return respuesta
    inicio = bajo.rfind("\n", 0, i4) + 1
    i5 = bajo.find("5. borrador de respuesta", i4)
    if i5 == -1:
        return respuesta[:inicio] + nueva
    fin = bajo.rfind("\n", 0, i5) + 1
    return respuesta[:inicio] + nueva + respuesta[fin:]


def validar_y_reparar(respuesta: str, fuente: str) -> tuple[str, dict]:
    """Valida estructura y citas de la respuesta del LLM, y repara lo que falte.

    [EP3] Cambios:
    - Antes solo se reparaban las secciones 4 y 5; ahora cualquiera de las 5.
    - Se registra si hubo reparación (antes la métrica no distinguía "el modelo cumplió"
      de "el validador lo arregló").
    - Hallazgo de la línea base: 3 de 24 tickets citaban fuentes que NO existen
      (ej. 'panel_configuracion_cuenta.txt') y 7 no citaban la fuente en el formato pedido.
      Ahora se verifican las citas contra la base real y se corrige la sección 4.
    """
    bajo = respuesta.lower()
    faltantes = [s for s in SECCIONES_OBLIGATORIAS if s.lower() not in bajo]
    citadas = {c.strip() for c in re.findall(r"\[FUENTE:\s*([^\]]+?)\]", respuesta)}
    inventadas = sorted(c for c in citadas if c not in fuentes_disponibles())
    cita_correcta = fuente in citadas

    reparada = False
    if inventadas or not cita_correcta:
        respuesta = _reemplazar_seccion_4(respuesta, fuente)
        reparada = True
    for seccion in SECCIONES_OBLIGATORIAS:
        if seccion.lower() not in respuesta.lower():
            reparada = True
            if seccion.startswith("4."):
                respuesta += f"\n\n**{seccion}**\n[FUENTE: {fuente}]"
            elif seccion.startswith("5."):
                respuesta += (f"\n\n**{seccion}**\nEstimado cliente, hemos revisado su caso y le "
                              "enviaremos los pasos a seguir.\n\nEquipo de Soporte Telios")
            else:
                respuesta += f"\n\n**{seccion}**\n[Sección omitida por el modelo: requiere revisión del técnico]"

    calidad = {
        "secciones_originales": 5 - len(faltantes),
        "consistencia_formato": len(faltantes) == 0,  # lo que entregó el modelo, antes de reparar
        "cita_fuente_correcta": cita_correcta,
        "fuentes_inventadas": inventadas,
        "reparada": reparada,
    }
    return respuesta, calidad


def _evaluar(estado: str, fuente: str, esperado: str | None) -> dict:
    """[EP3] Precisión: compara el resultado con lo que debía pasar en cada caso de prueba."""
    if esperado is None:
        return {"resultado_esperado": None, "acierto": None}
    if esperado in ("ESCALADO_NIVEL_3", "BLOQUEADO_SEGURIDAD"):
        acierto = estado == esperado
    else:
        acierto = estado in ("RESUELTO_RAG", "RESUELTO_CACHE") and fuente == esperado
    return {"resultado_esperado": esperado, "acierto": acierto}


def procesar_consulta(
    consulta: str,
    modelo: str = config.MODELO_LLM,
    categoria_prueba: str = "interactiva",
    usar_cache: bool = True,
    verbose: bool = True,
    session_id: str | None = None,
    resultado_esperado: str | None = None,
) -> dict:
    """Ejecuta el flujo completo del agente midiendo latencia, recursos, calidad y seguridad."""
    traza = Traza(session_id or nuevo_session_id())
    consulta_sanitizada, pii = "[SIN_PROCESAR]", {"email": 0, "rut": 0, "telefono": 0, "nombre": 0}
    rag_info = {"cache_hit": False, "distancia_coseno": None, "segunda_distancia": None,
                "umbral_aplicado": config.UMBRAL_DISTANCIA, "fuente_recuperada": "NINGUNA"}
    llm_info = {"modelo": None, "tokens_entrada": 0, "tokens_salida": 0, "ttft_ms": None,
                "tokens_por_segundo": None, "carga_modelo_ms": None}
    seguridad = {"bloqueado": False, "motivo": None, "detalle": None}
    calidad = {"secciones_originales": 5, "consistencia_formato": True, "cita_fuente_correcta": None,
               "fuentes_inventadas": [], "reparada": False}
    estado, respuesta, error_detalle = "ERROR_EJECUCION", "", None

    try:
        # Paso 1: anonimización (Ley 21.719) — siempre primero, para que nada posterior vea PII
        with traza.span("AnonimizerTool", "TOOL") as sp:
            consulta_sanitizada, pii = sanitizar_con_metricas(consulta)
            sp["atributos"]["pii_ocultados"] = sum(pii.values())
        if verbose:
            print(f"[AnonimizerTool] -> {consulta_sanitizada[:200]} (PII ocultados: {sum(pii.values())})")

        # Paso 2: guardrail de entrada (prompt injection directa / DoS)
        with traza.span("Guardrail", "GUARDRAIL", etapa="entrada") as sp:
            seguridad = evaluar_entrada(consulta_sanitizada)
            sp["atributos"].update(seguridad)

        if seguridad["bloqueado"]:
            estado = "BLOQUEADO_SEGURIDAD"
            respuesta = RESPUESTA_BLOQUEO.format(motivo=seguridad["motivo"])
        else:
            q_norm = normalizar_consulta(consulta_sanitizada)

            # Paso 3: caché
            with traza.span("CacheLookup", "TOOL") as sp:
                hit = consultar_cache(q_norm) if usar_cache else None
                sp["atributos"]["cache_hit"] = bool(hit)

            if hit:
                estado = "RESUELTO_CACHE"
                respuesta = hit["respuesta"]
                rag_info.update({"cache_hit": True, "distancia_coseno": hit.get("distancia"),
                                 "fuente_recuperada": hit.get("fuente", "CACHE")})
                calidad["cita_fuente_correcta"] = True
            else:
                # Paso 4: recuperación semántica
                with traza.span("RAGQueryTool", "RETRIEVER") as sp:
                    rag = consultar_rag_detallado(consulta_sanitizada)
                    sp["atributos"].update({"distancia": rag["distancia_coseno"], "fuente": rag["fuente_recuperada"]})
                rag_info.update({k: rag[k] for k in ("distancia_coseno", "segunda_distancia",
                                                      "umbral_aplicado", "fuente_recuperada")})
                if verbose:
                    print(f"[RAGQueryTool] -> distancia {rag['distancia_coseno']} | fuente {rag['fuente_recuperada']}")

                if not rag["encontrado"]:
                    estado, respuesta = "ESCALADO_NIVEL_3", RESPUESTA_ESCALADO
                else:
                    # Paso 5: guardrail del contexto (inyección indirecta / documento envenenado)
                    with traza.span("Guardrail", "GUARDRAIL", etapa="contexto") as sp:
                        seg_ctx = evaluar_contexto(rag["contexto"])
                        sp["atributos"].update(seg_ctx)
                    if seg_ctx["bloqueado"]:
                        seguridad = seg_ctx
                        estado = "BLOQUEADO_SEGURIDAD"
                        respuesta = RESPUESTA_BLOQUEO.format(motivo=seg_ctx["motivo"])
                    else:
                        prompt = f"""Actúa como el Asistente Técnico Inteligente de Nivel 2 de Telios para NubePyme.
Genera una propuesta técnica estructurada OBLIGATORIAMENTE con estos 5 encabezados exactos:

**1. Tipo de Problema**
**2. Posible Causa Raíz**
**3. Pasos de Solución Recomendados**
**4. Fuentes Consultadas**
**5. Borrador de Respuesta para el Cliente**

Reglas estrictas:
- Basa la solución ÚNICAMENTE en el CONTEXTO RECUPERADO.
- En Fuentes Consultadas cita exactamente [FUENTE: {rag['fuente_recuperada']}] y ninguna otra fuente.
- Saluda sin nombre y firma como 'Equipo de Soporte Telios'.

CONTEXTO RECUPERADO:
{rag['contexto']}

CONSULTA SANITIZADA DEL TÉCNICO:
{consulta_sanitizada}"""
                        # Paso 6: generación
                        with traza.span("LLM", "LLM", modelo=modelo) as sp:
                            bruto, llm_info = generar_con_metricas(prompt, modelo)
                            sp["atributos"].update(llm_info)
                        respuesta = re.sub(r"\[(Tu )?(Telios )?(Técnico )?Asistente[^\]]*\]", "", bruto).strip()

                        # Paso 7: validación de estructura y citas
                        with traza.span("Validador", "GUARDRAIL", etapa="salida") as sp:
                            respuesta, calidad = validar_y_reparar(respuesta, rag["fuente_recuperada"])
                            sp["atributos"].update({k: calidad[k] for k in ("reparada", "cita_fuente_correcta")})
                        estado = "RESUELTO_RAG"
                        if usar_cache:
                            guardar_en_cache(q_norm, respuesta, rag["fuente_recuperada"], rag["distancia_coseno"])

        # Paso 8: persistencia del ticket (se guarda también si fue escalado o bloqueado)
        with traza.span("TicketWriterTool", "TOOL") as sp:
            res_ticket = guardar_ticket(respuesta, estado, traza.trace_id)
            sp["atributos"]["resultado"] = res_ticket[:60]
        if verbose:
            print(f"\n[Resultado Telios ({estado})]:\n{respuesta}\n\n[TicketWriterTool] -> {res_ticket}")

    except Exception as e:
        estado = "ERROR_EJECUCION"
        error_detalle = f"{type(e).__name__}: {e}"
        respuesta = f"Error interno en el flujo del agente: {error_detalle}"
        calidad.update({"consistencia_formato": False, "secciones_originales": 0})

    calidad.update({"estado": estado, "error_detalle": error_detalle})
    evento = registrar_ejecucion(
        traza=traza,
        consulta_sanitizada=consulta_sanitizada,
        categoria_prueba=categoria_prueba,
        pii_detectados=pii,
        rag_info=rag_info,
        llm_info=llm_info,
        seguridad=seguridad,
        calidad=calidad,
        evaluacion=_evaluar(estado, rag_info["fuente_recuperada"], resultado_esperado),
    )
    return {"respuesta": respuesta, "evento": evento}


def ejecutar_agente_telios():
    print("=" * 65)
    print("   TELIOS v2.1 - AGENTE DE SOPORTE CON OBSERVABILIDAD INTEGRADA")
    print("=" * 65)
    try:
        ollama.show(config.MODELO_LLM)
    except Exception as e:
        print(f"[ERROR] No se pudo conectar con Ollama o falta el modelo {config.MODELO_LLM}: {e}")
        sys.exit(1)

    session_id = nuevo_session_id()
    print(f"\n[SISTEMA OK] Sesión {session_id}. Telemetría en '{config.LOG_PATH}'. Escribe 'salir' para terminar.\n")
    while True:
        consulta = input("\nTécnico de Soporte > ")
        if consulta.lower() in ["salir", "exit"]:
            print("\nSesión finalizada. Revisa las métricas en el Dashboard Streamlit.")
            break
        if consulta.strip():
            procesar_consulta(consulta, categoria_prueba="interactiva", session_id=session_id)


if __name__ == "__main__":
    ejecutar_agente_telios()
