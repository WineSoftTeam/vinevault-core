# Operación: resiliencia y logs seguros

## Hallazgos y alcance

El servicio usaba `logging.basicConfig` con texto libre, sin identificador por petición, y Uvicorn configuraba sus propios handlers. Los logs de excepciones podían añadir mensajes/tracebacks de librerías. DeepSeek ya tenía un timeout configurable, límite de respuesta, cero reintentos y traducción de errores, pero faltaba trazabilidad de inicio/fallo y de respuestas estructuralmente inválidas. La telemetría permitía valores ambientales inválidos que el muestreo podía ignorar; los errores de validación HTTP podían reflejar el input. Solo había manejadores globales de dominio e integridad, no para el resto de errores SQLAlchemy o inesperados.

No se modifica el modelo de datos ni se requiere migración. Se preservan contratos de éxito, permisos, cuotas, muestreo e incidentes. El cambio intencional en entradas inválidas es descrito abajo.

## Logging

`app/core/observability.py` instala un formatter JSON consistente para la aplicación y Uvicorn. Cada línea incluye `timestamp` UTC, `level`, `service`, `module`, `message` y `request_id`. Los eventos operativos pueden incluir `event`, `reason`, `error_type`, `status_code`, `duration_ms`, `route`, `method` e `history_saved`; otros extras no se serializan.

El middleware ASGI genera un UUID por petición o acepta un UUID válido en `X-Request-ID`. Rechaza/reemplaza valores arbitrarios para impedir inyección de texto/secretos en ese campo. Devuelve el identificador como cabecera, también en errores, y lo expone por CORS. Usa ContextVar por petición y restaura el contexto al terminar. No lee cuerpos ni almacena streams. Las rutas de acceso se registran como plantillas (`/devices/{device_id}`), sin query strings, URLs completas, direcciones IP ni valores de parámetros. Una ruta no reconocida se registra como `unmatched`.

Ejemplo de timeout de IA (líneas abreviadas):

```json
{"timestamp":"2026-11-29T10:00:00+00:00","level":"INFO","service":"vinevault-core","module":"app.shared.infrastructure.deepseek_client","message":"deepseek.request.started","event":"deepseek.request.started","request_id":"0f37b00f-6905-44cf-bacb-0375f09436ed"}
{"timestamp":"2026-11-29T10:00:20+00:00","level":"WARNING","service":"vinevault-core","module":"app.assistant.infrastructure.deepseek_client","message":"deepseek.assistant.failed","event":"deepseek.assistant.failed","reason":"timeout","request_id":"0f37b00f-6905-44cf-bacb-0375f09436ed"}
{"timestamp":"2026-11-29T10:00:20+00:00","level":"INFO","service":"vinevault-core","module":"app.core.observability","message":"http.request.completed","event":"http.request.completed","route":"/api/v1/assistant/chat","method":"POST","status_code":504,"duration_ms":20001.1,"request_id":"0f37b00f-6905-44cf-bacb-0375f09436ed"}
```

Un timeout de transporte añade `deepseek.request.failed`; el vencimiento del deadline total cancela la operación y lo clasifica el adaptador como `deepseek.assistant.failed`. `deepseek.request.completed` significa JSON HTTP recibido correctamente, no que el contenido del modelo haya superado la validación del asistente.

### Datos sensibles

- Los eventos nuevos no registran prompts, historial de chat, respuestas del proveedor, payloads IoT, cabeceras, contraseñas, tokens, claves, SQL ni parámetros SQL.
- Se elimina el texto/traceback de excepciones al formatear: se conserva solo la clase (`error_type`). Los errores controlados tampoco pasan la excepción cruda al logger.
- El formatter añade redacción de secretos configurados, Bearer/JWT, campos sensibles comunes y URLs para mensajes legacy/terceros. Esto es defensa adicional, no un sustituto de evitar datos sensibles en origen ni un detector universal de cadenas secretas desconocidas.
- El access logger crudo de Uvicorn queda desactivado: el middleware lo reemplaza. Se reduce ruido HTTP/Kafka. SQL echo se desactiva y los parámetros del motor se ocultan; `SQLALCHEMY_ECHO` ya no habilita SQL crudo en el motor de aplicación.
- `run.py` usa esta configuración también en el supervisor local de Uvicorn. Si se instalan handlers externos o un collector, deben mantener las mismas reglas. No habilitar logging de cuerpos ni de excepciones crudas en Render/proxies.

Los eventos de startup y workers sin petición HTTP tienen `request_id: null`; no se inventa una correlación con un usuario. No se añade infraestructura de tracing distribuido ni se altera el envelope Kafka.

## Resiliencia DeepSeek

Se reutiliza `DEEPSEEK_REQUEST_TIMEOUT_SECONDS`: por defecto **20 s**, validado `>0` y `<=60`. El transporte HTTP tiene timeout explícito y el asistente aplica el mismo deadline total a la operación, incluida lectura y cierre. Sigue sin reintentos automáticos ni redirecciones: evita multiplicar llamadas de pago. El cuerpo de respuesta está limitado a 512 KiB y se valida el objeto JSON, choices, contenido y terminación del modelo.

El contrato del asistente se conserva:

| Fallo | HTTP | `detail.code` |
| --- | --- | --- |
| Timeout local/upstream | 504 | `timeout` |
| Red, upstream no disponible | 503 | `unavailable` |
| JSON o estructura inválida/incompleta | 502 | `invalid_response` |
| Upstream 402/429 | 429 | `quota_exceeded` y `Retry-After: 30` |
| Sin clave configurada | 503 | `not_configured` |

Ejemplo de respuesta ante timeout:

```json
{"detail":{"code":"timeout","message":"El asistente tardó demasiado. Inténtalo más tarde."}}
```

El `X-Request-ID` permite buscar los eventos de esa petición sin exponer detalles del proveedor. No se devuelve un análisis inventado ante fallos. Inventario vacío sigue respondiendo localmente sin llamar a DeepSeek. Autocompletado conserva su degradación a sugerencias vacías; comparte instrumentación HTTP. Gemini/SSE conserva su protocolo y sus manejos existentes: un fallo posterior al inicio del stream no puede cambiar retroactivamente el código HTTP.

## Telemetría y excepciones

- Las métricas presentes y no nulas deben ser numéricas finitas: temperatura entre **-100 y 150 °C**, humedad entre **0 y 100 %** (límites inclusivos). Se aceptan valores numéricos serializados como texto por compatibilidad. Booleanos, NaN/infinito y datos no numéricos se rechazan. Es un envelope físico amplio, no los umbrales de conservación de cada cava: `40 °C` sigue siendo una lectura válida que puede abrir un incidente.
- La validación está compartida por el request REST y el comando usado por Kafka, antes de escrituras. REST devuelve `422`; no actualiza snapshot, actividad ni incidentes para entradas inválidas. Los campos ambientales ausentes/nulos conservan su semántica de desconocidos y se permiten metadatos existentes.
- Fallos de validación se registran como `http.validation.failed`/`invalid_telemetry`, sin input ni contexto de Pydantic en la respuesta. Se mantienen `detail` como lista, `type` y `loc`, con mensaje genérico seguro.
- JSON Kafka malformado/no UTF-8 y errores de validación se registran sin contenido y no impiden procesar el siguiente mensaje. Se conserva la política previa de auto-commit; **no** se implementa reentrega garantizada ni DLQ. Para evitar pérdida ante errores transitorios hace falta una política de offsets/outbox y DLQ en un trabajo específico.
- Ingesta correcta registra `telemetry.ingestion.completed` con `history_saved` y resultado aceptado/atrasado. Se mantienen snapshot, muestreo y transacción atómica existente.
- Histórico sin lecturas o con lecturas antiguas devuelve `200`, valores desconocidos/stale explícitos y evento `telemetry.readings.unavailable`; no inventa mediciones ni confunde ausencia con cero.
- SQLAlchemy inesperado devuelve `503`, `detail.code=database.unavailable` y un mensaje genérico; integridad mantiene `409`. Se registra solo el tipo del error. El health conserva `200`/`503` y añade evento de fallo seguro.
- Excepciones no previstas devuelven `500` sanitizado con `detail.code=internal.error` y `request_id`, nunca un stacktrace. El fallo se registra como evento y Uvicorn no imprime el texto de la excepción mediante su formatter. No se ocultan errores convirtiéndolos en éxitos. En pruebas, ASGITransport debe usar `raise_app_exceptions=False` para inspeccionar esa respuesta; su modo por defecto sigue propagando la excepción al test.

## Verificación

Con las dependencias de desarrollo y PostgreSQL de pruebas preparados (ver [testing.md](testing.md)):

```powershell
.\venv\Scripts\python.exe -B -m pytest tests/test_observability.py tests/test_telemetry_transport_resilience.py tests/integration --require-database -q
```

Los tests verifican errores DeepSeek sin secretos, request IDs concurrentes, errores globales/SQL, redacción de logs y validación, métricas inválidas sin escrituras, estado stale, fallo DB durante ingesta y continuidad del consumidor con mensajes inválidos. No requieren IA ni broker reales ni ejecutan lifespan.

Verificación local: **34 passed** para ese comando y **88 casos existentes adicionales** correctos por bloques (asistente, autocompletado DeepSeek, análisis Gemini, perfil, analítica, conectividad y alertas). Dos intentos agrupados alcanzaron sus timeouts y no se contabilizan como aprobados; los bloques posteriores completaron la cobertura indicada. `compileall` y `git diff --check` correctos. Las tres advertencias son de deprecaciones Pydantic existentes. No se ejecutó la suite completa nuevamente tras estos cambios ni se certifica infraestructura externa; el resultado de 248 pruebas de la tarea anterior corresponde a la versión previa.

## Monitoreo operativo recomendado

En Render/collector: indexar `event`, `request_id`, `status_code`, `reason`, `duration_ms` y `error_type`; alertar por tasas sostenidas de `deepseek.assistant.failed`, `database.unavailable`, `internal.error`, `http.request.failed` y rechazos de telemetría. Separar datos stale de errores de transporte. Configurar retención y acceso restringido a logs. Este cambio emite eventos: no instala dashboards, alertas, circuit breakers ni un collector externos.
