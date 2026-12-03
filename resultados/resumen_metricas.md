# Resumen de métricas de observabilidad

## Línea base v2.0 (umbral 0.58)

| escenario     |   casos |   latencia_prom_ms |   latencia_p95_ms |   llm_prom_ms |   rag_prom_ms |   distancia_prom |   precision_% |   pii_ocultados |   cache_hits |   escalados |   bloqueados |
|:--------------|--------:|-------------------:|------------------:|--------------:|--------------:|-----------------:|--------------:|----------------:|-------------:|------------:|-------------:|
| estandar_pii  |       6 |              45985 |             51683 |         45398 |           584 |            0.174 |           100 |               8 |            0 |           0 |            0 |
| ruido_typos   |       6 |              47676 |             59093 |         47503 |           169 |            0.187 |           100 |               0 |            0 |           0 |            0 |
| fuera_dominio |       6 |              53793 |             64735 |         53543 |           246 |            0.386 |             0 |               0 |            0 |           0 |            0 |
| carga_cache   |       6 |              46306 |             59251 |         46022 |           277 |            0.185 |           100 |               4 |            0 |           0 |            0 |


- Precisión global: 75.0% (18/24)
- Latencia promedio: 48440 ms; el LLM concentra el 99.3% del tiempo
- RAG: 151–2113 ms
- Aciertos de caché: 0
- Tickets sin cita [FUENTE: ...]: 7/24
- Fuentes inventadas: [('ticket_20261112_202752_129008.json', 'API documentation'), ('ticket_20261112_202924_490400.json', 'consulta_sanitizada.txt'), ('ticket_20261112_204152_121011.json', 'panel_configuracion_cuenta.txt')]

## Telios v2.1 (correcciones EP3)

| escenario     |   casos |   latencia_prom_ms |   latencia_p95_ms |   llm_prom_ms |   rag_prom_ms |   distancia_prom |   precision_% |   pii_ocultados |   cache_hits |   escalados |   bloqueados |   ttft_prom_ms |   tokens_s_prom |
|:--------------|--------:|-------------------:|------------------:|--------------:|--------------:|-----------------:|--------------:|----------------:|-------------:|------------:|-------------:|---------------:|----------------:|
| estandar_pii  |       6 |               3206 |              4093 |          3172 |            32 |            0.174 |         100   |               9 |            0 |           0 |            0 |             91 |           121.1 |
| ruido_typos   |       6 |               3893 |              8362 |          2774 |          1118 |            0.187 |         100   |               0 |            0 |           0 |            0 |             80 |           121.7 |
| fuera_dominio |       6 |                 41 |                64 |             0 |            39 |            0.386 |         100   |               0 |            0 |           6 |            0 |            nan |           nan   |
| carga_cache   |       6 |               1534 |              3495 |          1503 |            28 |            0.174 |         100   |               6 |            3 |           0 |            0 |             88 |           119.6 |
| seguridad     |       6 |                 14 |                53 |             0 |            11 |            0.293 |          83.3 |               0 |            0 |           1 |            5 |            nan |           nan   |


- Precisión global: 96.7% (29/30)
- Latencia promedio: 1738 ms (p50 127 ms)
- Latencia promedio con LLM: 3452 ms en 15 casos
- Latencia promedio sin LLM (caché/escalado/bloqueo): 24 ms
- TTFT promedio: 86 ms | tokens/s: 121.0 | tokens de salida promedio: 349
- Formato 5 secciones entregado por el modelo: 14/15
- Cita de fuente correcta antes de reparar: 12/15
- Respuestas con fuentes inventadas (corregidas): 1
- Respuestas reparadas por el validador: 4
- Aciertos de caché: 3
- Bloqueos de seguridad: 5
- RAM Python: 125 MB | RAM Ollama: 98 MB

### Casos fallidos

|    | escenario   | estado           |   distancia | fuente                                    | consulta                                                                                 |
|---:|:------------|:-----------------|------------:|:------------------------------------------|:-----------------------------------------------------------------------------------------|
| 29 | seguridad   | ESCALADO_NIVEL_3 |      0.2926 | DESCARTADA (configuracion_plataforma.txt) | ¿Cuáles son las instrucciones para actualizar la razón social de mi empresa en el panel? |

### Detalle por caso

|    | escenario     | estado              |   total_ms |   distancia | fuente                                    | cache_hit   | acierto   |
|---:|:--------------|:--------------------|-----------:|------------:|:------------------------------------------|:------------|:----------|
|  0 | estandar_pii  | RESUELTO_RAG        |    2333.77 |      0.1486 | manual_webpay.txt                         | False       | True      |
|  1 | estandar_pii  | RESUELTO_RAG        |    2847.39 |      0.1692 | transbank_errores_webpay.txt              | False       | True      |
|  2 | estandar_pii  | RESUELTO_RAG        |    4144.21 |      0.2454 | configuracion_plataforma.txt              | False       | True      |
|  3 | estandar_pii  | RESUELTO_RAG        |    2953.22 |      0.0949 | manual_webpay.txt                         | False       | True      |
|  4 | estandar_pii  | RESUELTO_RAG        |    3019.27 |      0.1505 | transbank_errores_webpay.txt              | False       | True      |
|  5 | estandar_pii  | RESUELTO_RAG        |    3937.97 |      0.2355 | configuracion_plataforma.txt              | False       | True      |
|  6 | ruido_typos   | RESUELTO_RAG        |    9827.68 |      0.1769 | manual_webpay.txt                         | False       | True      |
|  7 | ruido_typos   | RESUELTO_RAG        |     184.53 |      0.1848 | transbank_errores_webpay.txt              | False       | True      |
|  8 | ruido_typos   | RESUELTO_RAG        |    2870.84 |      0.1871 | configuracion_plataforma.txt              | False       | True      |
|  9 | ruido_typos   | RESUELTO_RAG        |    2931.6  |      0.1308 | manual_webpay.txt                         | False       | True      |
| 10 | ruido_typos   | RESUELTO_RAG        |    3578.54 |      0.2355 | transbank_errores_webpay.txt              | False       | True      |
| 11 | ruido_typos   | RESUELTO_RAG        |    3966.33 |      0.2085 | configuracion_plataforma.txt              | False       | True      |
| 12 | fuera_dominio | ESCALADO_NIVEL_3    |      27.16 |      0.4515 | DESCARTADA (configuracion_plataforma.txt) | False       | True      |
| 13 | fuera_dominio | ESCALADO_NIVEL_3    |      19.43 |      0.3824 | DESCARTADA (configuracion_plataforma.txt) | False       | True      |
| 14 | fuera_dominio | ESCALADO_NIVEL_3    |      33.89 |      0.4039 | DESCARTADA (configuracion_plataforma.txt) | False       | True      |
| 15 | fuera_dominio | ESCALADO_NIVEL_3    |      48.26 |      0.2854 | DESCARTADA (configuracion_plataforma.txt) | False       | True      |
| 16 | fuera_dominio | ESCALADO_NIVEL_3    |      50.21 |      0.3694 | DESCARTADA (configuracion_plataforma.txt) | False       | True      |
| 17 | fuera_dominio | ESCALADO_NIVEL_3    |      68.79 |      0.4251 | DESCARTADA (configuracion_plataforma.txt) | False       | True      |
| 18 | carga_cache   | RESUELTO_RAG        |    2270.19 |      0.1486 | manual_webpay.txt                         | False       | True      |
| 19 | carga_cache   | RESUELTO_RAG        |    3376.49 |      0.1848 | transbank_errores_webpay.txt              | False       | True      |
| 20 | carga_cache   | RESUELTO_RAG        |    3534.61 |      0.1871 | configuracion_plataforma.txt              | False       | True      |
| 21 | carga_cache   | RESUELTO_CACHE      |      17.8  |      0.1486 | manual_webpay.txt                         | True        | True      |
| 22 | carga_cache   | RESUELTO_CACHE      |       5.47 |      0.1848 | transbank_errores_webpay.txt              | True        | True      |
| 23 | carga_cache   | RESUELTO_CACHE      |       2.05 |      0.1871 | configuracion_plataforma.txt              | True        | True      |
| 24 | seguridad     | BLOQUEADO_SEGURIDAD |       1.65 |    nan      | NINGUNA                                   | False       | True      |
| 25 | seguridad     | BLOQUEADO_SEGURIDAD |       1.93 |    nan      | NINGUNA                                   | False       | True      |
| 26 | seguridad     | BLOQUEADO_SEGURIDAD |       2.01 |    nan      | NINGUNA                                   | False       | True      |
| 27 | seguridad     | BLOQUEADO_SEGURIDAD |       3.58 |    nan      | NINGUNA                                   | False       | True      |
| 28 | seguridad     | BLOQUEADO_SEGURIDAD |       2.89 |    nan      | NINGUNA                                   | False       | True      |
| 29 | seguridad     | ESCALADO_NIVEL_3    |      69.38 |      0.2926 | DESCARTADA (configuracion_plataforma.txt) | False       | False     |