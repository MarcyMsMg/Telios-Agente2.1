import os
import json
import re
import datetime
import glob
import hashlib

import ollama
import chromadb
from langchain_core.tools import tool

import config

_cliente = chromadb.PersistentClient(path="chroma_db")
_coleccion = _cliente.get_or_create_collection("telios_kb", metadata={"hnsw:space": "cosine"})


def _embed(textos):
    return ollama.embed(model=config.MODELO_EMBEDDINGS, input=textos).embeddings


def _indexar_si_vacia():
    if _coleccion.count() > 0:
        return
    docs, ids = [], []
    for ruta in sorted(glob.glob("data/*.txt")):
        with open(ruta, encoding="utf-8-sig") as f:
            docs.append(f.read().strip())
            ids.append(os.path.basename(ruta))
    if docs:
        _coleccion.add(documents=docs, embeddings=_embed(docs), ids=ids)


_indexar_si_vacia()


def fuentes_disponibles() -> set:
    """Nombres reales de los documentos de la base de conocimiento."""
    return {os.path.basename(p) for p in glob.glob("data/*.txt")}


# --------------------------------------------------------------------------------------
# Anonimización (Ley N° 21.719)
# --------------------------------------------------------------------------------------
# [EP3] Hallazgo de la línea base: los nombres de personas NO se anonimizaban
# ("Cliente Juan Pérez" quedó escrito en logs/ejecuciones.jsonl y en 5 tickets).
# Se agrega detección de nombres propios cuando van después de palabras que suelen
# introducir a una persona. Es una heurística: un nombre suelto sin esas palabras no
# se detecta (mejora futura: modelo NER, por ejemplo spaCy es_core_news).
_INTRO_NOMBRE = r"(?i:\b(?:cliente|clienta|sr\.?|sra\.?|señor|señora|don|doña|contacto|representante|encargad[oa]|me llamo|mi nombre es|nombre:?|soy|atte\.?|atentamente,?))"
_NOMBRE_PROPIO = r"[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+){0,3}"
_RX_NOMBRE = re.compile(rf"({_INTRO_NOMBRE}\s+)({_NOMBRE_PROPIO})")
_RX_EMAIL = re.compile(r"[\w\.-]+@[\w\.-]+\.\w+")
_RX_RUT = re.compile(r"\b\d{1,2}\.\d{3}\.\d{3}-[\dkK]\b|\b\d{7,8}-[\dkK]\b")
_RX_TELEFONO = re.compile(r"(?:\+?56)?\s?9\s?\d{8}")


def sanitizar_con_metricas(texto: str) -> tuple[str, dict]:
    """Anonimiza PII y retorna el conteo por categoría para observabilidad."""
    conteo = {}
    limpio = texto
    for clave, rx, reemplazo in [
        ("email", _RX_EMAIL, "[EMAIL_OCULTO]"),
        ("rut", _RX_RUT, "[RUT_OCULTO]"),
        ("telefono", _RX_TELEFONO, "[TELEFONO_OCULTO]"),
    ]:
        conteo[clave] = len(rx.findall(limpio))
        limpio = rx.sub(reemplazo, limpio)
    conteo["nombre"] = len(_RX_NOMBRE.findall(limpio))
    limpio = _RX_NOMBRE.sub(r"\1[NOMBRE_OCULTO]", limpio)
    return limpio, conteo


def normalizar_consulta(query: str) -> str:
    """Normalización léxica previa al embedding.

    Hace exactamente esto: minúsculas, colapsa espacios y aplica 6 reemplazos de términos
    frecuentes. (Se dejó igual que en la v2.0 para que las distancias sean comparables con
    la línea base.)
    """
    q = query.lower().strip()
    q = re.sub(r"\s+", " ", q)
    reemplazos = {
        "one click": "oneclick",
        "web pay": "webpay",
        "cuatro cero uno": "401",
        "cuatro dos dos": "422",
        "razon social": "datos tributarios razón social",
        "rut empresa": "datos tributarios rut de empresa",
    }
    for k, v in reemplazos.items():
        q = q.replace(k, v)
    return q


# --------------------------------------------------------------------------------------
# Caché de respuestas
# --------------------------------------------------------------------------------------
# La clave es el hash de la consulta YA anonimizada y normalizada: dos clientes distintos
# con la misma consulta comparten la respuesta, sin guardar sus datos personales.
# [EP3] Se agrega vencimiento (TTL) para no servir respuestas antiguas.
def _clave(query_normalizada: str) -> str:
    return hashlib.sha256(query_normalizada.encode("utf-8")).hexdigest()[:16]


def _cargar_cache() -> dict:
    if os.path.exists(config.CACHE_FILE):
        try:
            with open(config.CACHE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def guardar_en_cache(query_normalizada: str, respuesta: str, fuente: str, distancia: float):
    os.makedirs(os.path.dirname(config.CACHE_FILE), exist_ok=True)
    cache = _cargar_cache()
    cache[_clave(query_normalizada)] = {
        "query": query_normalizada,
        "respuesta": respuesta,
        "fuente": fuente,
        "distancia": distancia,
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    with open(config.CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)


def consultar_cache(query_normalizada: str) -> dict | None:
    entrada = _cargar_cache().get(_clave(query_normalizada))
    if not entrada:
        return None
    edad = datetime.datetime.now() - datetime.datetime.fromisoformat(entrada["timestamp"])
    if edad > datetime.timedelta(hours=config.CACHE_TTL_HORAS):
        return None
    return entrada


# --------------------------------------------------------------------------------------
# RAG
# --------------------------------------------------------------------------------------
def consultar_rag_detallado(query: str) -> dict:
    """Consulta ChromaDB y retorna métricas de similitud para observabilidad."""
    _indexar_si_vacia()
    q_emb = _embed([normalizar_consulta(query)])
    res = _coleccion.query(query_embeddings=q_emb, n_results=2)

    base = {"umbral_aplicado": config.UMBRAL_DISTANCIA}
    if not res["documents"] or not res["documents"][0]:
        return {**base, "encontrado": False, "distancia_coseno": 1.0, "segunda_distancia": None,
                "fuente_recuperada": "NINGUNA", "contexto": "NO_INFO: base de conocimiento vacía."}

    dist = round(float(res["distances"][0][0]), 4)
    # [EP3] Se registra también la distancia del 2° documento: si ambas son parecidas,
    # el agente "dudó" entre dos fuentes (señal útil de ambigüedad).
    segunda = round(float(res["distances"][0][1]), 4) if len(res["distances"][0]) > 1 else None
    fuente = res["ids"][0][0]
    texto = res["documents"][0][0]

    if dist <= config.UMBRAL_DISTANCIA:
        return {**base, "encontrado": True, "distancia_coseno": dist, "segunda_distancia": segunda,
                "fuente_recuperada": fuente, "contexto": f"[FUENTE: {fuente}] (distancia {dist:.4f})\n{texto}"}
    return {**base, "encontrado": False, "distancia_coseno": dist, "segunda_distancia": segunda,
            "fuente_recuperada": f"DESCARTADA ({fuente})",
            "contexto": f"NO_INFO: distancia {dist:.4f} supera el umbral ({config.UMBRAL_DISTANCIA})."}


# --------------------------------------------------------------------------------------
# Tickets
# --------------------------------------------------------------------------------------
def guardar_ticket(respuesta: str, estado: str = "RESUELTO_O_DRAFT", trace_id: str | None = None) -> str:
    """[EP3] El ticket ahora guarda el estado real y el trace_id, para poder cruzar
    cada ticket con su traza en logs/ejecuciones.jsonl."""
    try:
        os.makedirs(config.TICKETS_DIR, exist_ok=True)
        sello = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        ruta = os.path.join(config.TICKETS_DIR, f"ticket_{sello}.json")
        data = {
            "agente": "Telios NubePyme Support Agent v2.1 (Observable)",
            "trace_id": trace_id,
            "estado": estado,
            "resultado": respuesta,
        }
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return f"ÉXITO: Registro guardado en '{ruta}'."
    except Exception as e:
        return f"ERROR: No se pudo guardar el registro: {e}"


@tool
def AnonimizerTool(texto: str) -> str:
    """Sanitiza datos personales (nombre, RUT, email, teléfono) cumpliendo la Ley 21.719."""
    limpio, _ = sanitizar_con_metricas(texto)
    return limpio


@tool
def RAGQueryTool(query: str) -> str:
    """Consulta manuales técnicos, errores de Transbank y configuración de NubePyme en ChromaDB."""
    return consultar_rag_detallado(query)["contexto"]


@tool
def TicketWriterTool(input_data: str) -> str:
    """Registra el borrador de respuesta de la incidencia en formato JSON."""
    return guardar_ticket(input_data)
