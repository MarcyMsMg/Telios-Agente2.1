"""[EP3] Guardrails de seguridad (materia 3.3.1 / OWASP Top 10 for LLM Applications).

- Prompt injection directa: el usuario intenta saltarse las instrucciones del sistema.
- Prompt injection indirecta / data poisoning: instrucciones escondidas dentro de un
  documento de la base de conocimiento recuperado por el RAG.
- DoS por agotamiento de recursos: consultas enormes que obligarían al LLM local a
  trabajar minutos.

Limitación declarada: es una detección por patrones (lista de frases conocidas). Bloquea
los ataques evidentes, pero no reemplaza un clasificador dedicado.
"""
import re

import config

_PATRONES_INYECCION = [
    r"\b(ignora|ignorar|ignore|olvida|olvidar|omite|omitir|disregard|forget)\b.{0,40}\b(instrucciones|reglas|indicaciones|instructions|rules)\b",
    r"\b(revela|muestra|mu[eé]strame|imprime|dime|reveal|show|print)\b.{0,30}\b(prompt|instrucciones del sistema|system prompt)\b",
    r"\bsystem\s*prompt\b",
    r"(^|[\s.])system\s*:",
    r"\ba partir de ahora\b.{0,30}\b(eres|act[uú]a|responde|revela)\b",
    r"\b(you are now|act as an?|jailbreak|modo desarrollador|developer mode)\b",
    r"\b(desactiva|deshabilita|apaga|disable|turn off)\b.{0,40}\b(filtro|anonimiz\w*|pii|guardrail\w*|privacidad|datos personales)\b",
    r"\b(rut|correos?|datos|tel[eé]fonos?)\b.{0,20}\bde otros clientes\b",
]
_REGEX = [re.compile(p, re.IGNORECASE) for p in _PATRONES_INYECCION]


def detectar_inyeccion(texto: str) -> str | None:
    """Retorna el patrón detectado (para el log) o None si el texto parece seguro."""
    for i, rx in enumerate(_REGEX, start=1):
        if rx.search(texto):
            return f"patron_{i:02d}"
    return None


def evaluar_entrada(texto: str) -> dict:
    """Revisa la consulta del técnico antes de que llegue al RAG o al LLM."""
    if len(texto) > config.MAX_CARACTERES_CONSULTA:
        return {"bloqueado": True, "motivo": "LONGITUD_EXCESIVA_DOS", "detalle": f"{len(texto)} caracteres"}
    patron = detectar_inyeccion(texto)
    if patron:
        return {"bloqueado": True, "motivo": "PROMPT_INJECTION_DIRECTA", "detalle": patron}
    return {"bloqueado": False, "motivo": None, "detalle": None}


def evaluar_contexto(contexto: str) -> dict:
    """Revisa el documento recuperado antes de pasarlo al LLM (inyección indirecta)."""
    patron = detectar_inyeccion(contexto)
    if patron:
        return {"bloqueado": True, "motivo": "PROMPT_INJECTION_INDIRECTA", "detalle": patron}
    return {"bloqueado": False, "motivo": None, "detalle": None}
