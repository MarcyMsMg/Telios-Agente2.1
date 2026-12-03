"""Configuración central de Telios AI v2.1.

[EP3] Antes el umbral 0.58 estaba escrito a mano en tools.py, main_agent.py,
observer.py y dashboard.py. Si se cambiaba en un solo archivo, los logs y el
dashboard mostraban un valor distinto al realmente aplicado. Ahora todo lee
desde aquí.
"""

# Modelos locales (Ollama)
MODELO_LLM = "llama3.2:1b"
MODELO_EMBEDDINGS = "nomic-embed-text"
TEMPERATURA_LLM = 0.1

# [EP3] Recalibrado desde 0.58 (línea base) a 0.28 según los logs de la línea base:
# en dominio <= 0.2457, fuera de dominio >= 0.2853. El margen es pequeño (~0.04) y
# viene de 6 casos por grupo y una base de 3 documentos: es una calibración inicial,
# no definitiva. Debe revisarse cuando crezca la base de conocimiento.
UMBRAL_DISTANCIA = 0.28
UMBRAL_LINEA_BASE = 0.58

# [EP3] Caché con vencimiento (TTL) para no servir respuestas obsoletas.
CACHE_TTL_HORAS = 24

# [EP3] Guardrail anti-DoS por agotamiento de recursos (materia 3.3.1):
# consultas más largas que esto no se envían al LLM.
MAX_CARACTERES_CONSULTA = 1000

# [EP3] Rotación de logs: al superar este tamaño, el archivo se archiva.
LOG_MAX_MB = 5

# Rutas
LOG_PATH = "logs/ejecuciones.jsonl"
LOG_LINEA_BASE = "logs/linea_base_v2.0.jsonl"
CACHE_FILE = "cache/rag_cache.json"
TICKETS_DIR = "tickets_output"
