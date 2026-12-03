"""Telemetría y trazabilidad de Telios (observabilidad EP3).

[EP3] Cambios respecto a la v2.0:
- Antes solo existía un trace_id de 8 caracteres. Ahora cada ejecución registra
  session_id, trace_id y una lista de spans (span_id / parent_span_id) por etapa,
  siguiendo el modelo de trazabilidad visto en la materia 3.2.1 (OpenTelemetry /
  OpenInference: tipos de span CHAIN, GUARDRAIL, RETRIEVER, LLM, TOOL).
- Se registran métricas del LLM: tokens de entrada/salida, TTFT y tokens/segundo.
- Recursos: antes solo se medía la RAM del proceso Python (≈50-130 MB), pero el
  modelo corre dentro del proceso de Ollama. Ahora se mide también la RAM de Ollama.
- Rotación del archivo de logs al superar LOG_MAX_MB.
"""
import os
import json
import time
import uuid
import datetime
from contextlib import contextmanager

import psutil

import config

_PROCESO = psutil.Process(os.getpid())
psutil.cpu_percent(interval=None)  # primera llamada inicializa el contador de CPU


def nuevo_session_id() -> str:
    return "ses-" + uuid.uuid4().hex[:12]


class Traza:
    """Una traza = una solicitud del técnico. Agrupa los spans de cada etapa."""

    def __init__(self, session_id: str, nombre_raiz: str = "procesar_consulta"):
        self.session_id = session_id
        self.trace_id = uuid.uuid4().hex
        self.root_span_id = uuid.uuid4().hex[:16]
        self.nombre_raiz = nombre_raiz
        self.inicio_iso = datetime.datetime.now().isoformat(timespec="milliseconds")
        self._t0 = time.perf_counter()
        self.spans = []

    @contextmanager
    def span(self, nombre: str, tipo: str, **atributos):
        registro = {
            "span_id": uuid.uuid4().hex[:16],
            "parent_span_id": self.root_span_id,
            "nombre": nombre,
            "tipo": tipo,
            "inicio_ms": round((time.perf_counter() - self._t0) * 1000, 2),
            "duracion_ms": None,
            "estado": "OK",
            "atributos": dict(atributos),
        }
        t = time.perf_counter()
        try:
            yield registro
        except Exception as e:
            registro["estado"] = "ERROR"
            registro["atributos"]["error"] = type(e).__name__
            raise
        finally:
            registro["duracion_ms"] = round((time.perf_counter() - t) * 1000, 2)
            self.spans.append(registro)

    def duracion(self, nombre: str) -> float:
        return round(sum(s["duracion_ms"] or 0 for s in self.spans if s["nombre"] == nombre), 2)

    def cerrar(self) -> dict:
        total = round((time.perf_counter() - self._t0) * 1000, 2)
        raiz = {
            "span_id": self.root_span_id,
            "parent_span_id": None,
            "nombre": self.nombre_raiz,
            "tipo": "CHAIN",
            "inicio_ms": 0.0,
            "duracion_ms": total,
            "estado": "OK",
            "atributos": {},
        }
        return {"total_ms": total, "spans": [raiz] + self.spans}


def _ram_ollama_mb() -> float:
    """Suma la RAM de los procesos de Ollama (servidor + runner del modelo)."""
    total = 0
    for p in psutil.process_iter(["name", "memory_info"]):
        try:
            nombre = (p.info["name"] or "").lower()
            if "ollama" in nombre and p.info["memory_info"] is not None:
                total += p.info["memory_info"].rss
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return round(total / (1024 * 1024), 2)


def obtener_recursos_actuales() -> dict:
    """Recursos medidos al cerrar cada ejecución.

    cpu_porcentaje = uso promedio de CPU del sistema desde la ejecución anterior.
    """
    return {
        "ram_proceso_mb": round(_PROCESO.memory_info().rss / (1024 * 1024), 2),
        "ram_ollama_mb": _ram_ollama_mb(),
        "cpu_porcentaje": round(psutil.cpu_percent(interval=None), 2),
        "ram_sistema_porcentaje": round(psutil.virtual_memory().percent, 2),
    }


def _rotar_si_corresponde():
    if os.path.exists(config.LOG_PATH) and os.path.getsize(config.LOG_PATH) > config.LOG_MAX_MB * 1024 * 1024:
        sello = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        os.replace(config.LOG_PATH, config.LOG_PATH.replace(".jsonl", f"_{sello}.jsonl"))


def registrar_ejecucion(
    traza: Traza,
    consulta_sanitizada: str,
    categoria_prueba: str,
    pii_detectados: dict,
    rag_info: dict,
    llm_info: dict,
    seguridad: dict,
    calidad: dict,
    evaluacion: dict,
) -> dict:
    """Guarda una traza estructurada (sin PII) en logs/ejecuciones.jsonl."""
    os.makedirs(os.path.dirname(config.LOG_PATH), exist_ok=True)
    _rotar_si_corresponde()
    cierre = traza.cerrar()

    evento = {
        "session_id": traza.session_id,
        "trace_id": traza.trace_id,
        "timestamp": traza.inicio_iso,
        "version_agente": "2.1",
        "categoria_prueba": categoria_prueba,
        # Se trunca para que una consulta gigante (ataque DoS) no infle los logs.
        "consulta_sanitizada": consulta_sanitizada[:300],
        "pii_detectados": pii_detectados,
        "total_pii_ocultados": sum(pii_detectados.values()),
        # Se mantienen las mismas claves de la v2.0 para poder comparar con la línea base.
        "latencias_ms": {
            "seguridad_ms": traza.duracion("Guardrail"),
            "anonimizador_ms": traza.duracion("AnonimizerTool"),
            "rag_ms": round(traza.duracion("CacheLookup") + traza.duracion("RAGQueryTool"), 2),
            "llm_ms": traza.duracion("LLM"),
            "ticket_ms": traza.duracion("TicketWriterTool"),
            "total_ms": cierre["total_ms"],
        },
        "rag_metrics": rag_info,
        "llm_metrics": llm_info,
        "seguridad": seguridad,
        "recursos": obtener_recursos_actuales(),
        "calidad": calidad,
        "evaluacion": evaluacion,
        "spans": cierre["spans"],
    }

    with open(config.LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(evento, ensure_ascii=False) + "\n")
    return evento
