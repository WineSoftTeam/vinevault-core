# Analítica, histórico ambiental y contexto de IA

## Rutas y autorización

Todas requieren JWT de usuario activo y permiso READ del espacio mediante el guard compartido. `space_id` es obligatorio; `cellar_id` es opcional y debe pertenecer a ese espacio (una cava de otro espacio devuelve `404`, incluso si el usuario tiene acceso a ambos). Sin sesión: `401`; sin membresía: `403`.

```http
GET /api/v1/analytics/inventory?space_id=<uuid>&cellar_id=<uuid>
GET /api/v1/analytics/environment/history?space_id=<uuid>&period=24h
GET /api/v1/analytics/environment/history?space_id=<uuid>&cellar_id=<uuid>&period=7d
GET /api/v1/analytics/environment/history?space_id=<uuid>&start=2026-11-20T00:00:00Z&end=2026-11-21T00:00:00Z
GET /api/v1/analytics/export.csv?space_id=<uuid>&cellar_id=<uuid>
```

`period` admite `24h`, `7d`, `30d`. El rango explícito requiere ambas fechas con zona horaria, inicio anterior a fin, fin no futuro y duración máxima de 30 días; errores: `422`. Los filtros temporales afectan el histórico y el conteo de incidentes iniciados en ese periodo; el snapshot y los incidentes activos representan el estado actual, aunque su origen sea anterior al rango.

Analítica determinista e histórico están disponibles en Free. CSV comparte la capacidad de exportación tabular `excel_export` existente (disponible en Free/Pro). La IA mantiene sus permisos ANALYZE y Pro efectivo; no se habilita IA en Free mediante estas rutas.

## Ingesta y almacenamiento ambiental

Se reutiliza `device_telemetry` para puntos históricos y se agrega `device_environment_states`, una fila reemplazable por dispositivo. Los umbrales siguen perteneciendo a `device_assignments.configuration` (`threshold.temperature_min/max`, `threshold.humidity_min/max`): no se inventan umbrales globales si un espacio tiene varios sensores.

La ruta REST de ingesta y el consumidor Kafka usan el mismo servicio. Con lecturas ordenadas:

- Se actualizan actividad/presencia y el snapshot actual aunque no haya un nuevo punto histórico.
- Se guarda el primer punto ambiental de cada combinación dispositivo/asignación/espacio/cava.
- Se guarda al entrar/salir de cualquier límite habilitado, incluso con una variación pequeña. Igualdad con el límite está dentro del rango.
- Se guarda al variar temperatura **>= 0.5 °C** o humedad **>= 2.0 puntos porcentuales**, respecto al último punto guardado, no respecto al último paquete recibido.
- Se guarda si transcurrieron **más de 6 horas** desde ese punto, al recibir otra lectura. No existe un scheduler que invente puntos cuando el sensor no comunica.
- Una lectura estable clavada fuera de rango no crea puntos repetidos. Los incidentes se evalúan independientemente del muestreo.
- Los eventos atrasados/repetidos no reemplazan el snapshot, no cambian la base histórica y no reabren/resuelven incidentes. Se conserva la última recepción para diagnóstico.
- Los paquetes sin métricas ambientales válidas pueden actualizar presencia, pero no convierten valores ambientales antiguos en recientes. Métricas inválidas/no finitas no se usan en el histórico.
- Los timestamps futuros se acotan al momento de recepción para evitar actividad futura indefinida.

El snapshot, la actividad, el punto opcional, los incidentes y sus eventos de outbox se confirman juntos. La serialización por asignación evita duplicados concurrentes. Los dispositivos sin asignación no generan histórico de un tenant.

La respuesta de ingesta conserva los campos previos y agrega `history_saved`. Cuando es `false`, `id` identifica el acuse de esa lectura, no una fila consultable en `device_telemetry`; los valores vigentes están en el snapshot. Los eventos de telemetría siguen representando lecturas aceptadas, no exclusivamente puntos históricos. No se cambia el esquema Kafka existente ni se limita su emisión por deadband.

### Consulta histórica

```json
{
  "space_id": "<uuid>",
  "cellar_id": null,
  "start": "2026-11-27T00:00:00Z",
  "end": "2026-11-28T00:00:00Z",
  "sampling_mode": "events_deadband_heartbeat",
  "statistics_basis": "stored_points_not_time_weighted",
  "thresholds_scope": "single_sensor",
  "thresholds": {"min_temp": 12, "max_temp": 18, "min_humidity": 60, "max_humidity": 80},
  "points": [
    {"device_id": "<uuid>", "cellar_id": "<uuid>", "timestamp": "2026-11-27T12:00:00Z", "temperature": 20, "humidity": 70, "is_out_of_bounds": true, "reason": "threshold_crossing"}
  ],
  "sensors": [],
  "summary": {
    "temperature": {"min": 14, "max": 20, "avg": 17},
    "humidity": {"min": 70, "max": 70, "avg": 70},
    "total_points": 2,
    "total_incidents": 1,
    "active_incidents_count": 0,
    "unmonitored_cellars": 0,
    "last_reading_at": "2026-11-27T23:59:00Z",
    "is_stale": false
  }
}
```

Ejemplo esquemático: las listas pueden estar truncadas y los agregados se calculan sobre todos los puntos del periodo, no sobre la lista devuelta. La ruta de inventario incluye este bloque ambiental sin cargar la serie de puntos.

- Cada sensor devuelve límites y lectura actual, última lectura ambiental, última comunicación, conectividad y antigüedad. Con varios sensores, `thresholds` global es `null` y se usan `sensors[].thresholds`; nunca se mezclan límites distintos.
- El promedio es aritmético de puntos guardados, **no ponderado por tiempo**. No sirve por sí solo para estimar horas fuera de rango, estabilidad continua o certificación de conservación.
- Sin datos válidos, límites comparables o umbrales históricos conocidos se devuelve `null` donde corresponde; ausencia no significa cero ni condición segura.
- `is_stale` considera lecturas de más de 5 minutos, ausencia de lectura y estados de desconexión/control. La comunicación sin temperatura/humedad no basta para afirmar actualidad ambiental.
- La cobertura incompleta de cavas se informa en `unmonitored_cellars` y hace conservador el indicador agregado `is_stale`.
- Se devuelven hasta 5.000 puntos, 100 sensores y 20 incidentes activos, con flags explícitos de truncamiento. Los conteos/estadísticas del histórico no se calculan desde las listas truncadas.
- Los puntos e incidentes nuevos capturan su cava de origen. Mover un sensor no reasigna puntos antiguos a la nueva cava; los incidentes activos se muestran según la asociación actual. Al cambiar la asociación no se presenta el snapshot anterior como lectura de la nueva cava.
- El histórico agregado se filtra por el espacio/cava capturado al registrar el punto. La ruta legacy de telemetría del dispositivo también filtra por su asignación/espacio vigente para no exponer datos de otra titularidad.

## Analítica SQL de inventario

`/inventory` responde con dos bloques: `inventory` y `environment`.

- `total_references`: número de fichas/IDs, incluyendo stock cero. No se deduplican por nombre; dos fichas con el mismo nombre siguen siendo referencias separadas según el modelo actual.
- `total_bottles`: suma de `quantity` de todas las fichas del ámbito.
- `estimated_total_value`: suma de `purchase_price * quantity` únicamente con precio registrado. Precio cero es un precio conocido.
- `bottles_without_price`: suma de unidades sin precio; `references_without_price`: número de fichas sin precio.
- `price_basis=purchase_price`; `currency=null`: no se infiere moneda ni valor de mercado. `valuation_is_partial` señala fichas sin precio.
- `by_type` y `by_country`: grupos con fichas y botellas; valor `null` indica dato no informado. Se limitan a 50 grupos por dimensión, con `distributions_truncated`.
- `stagnant`: stock positivo y al menos 30 días desde la última salida o, si no hay salidas, desde el registro. Un vino recién registrado no se etiqueta automáticamente como estancado. Se indican días y fecha de última salida.
- `replenishment`: heurística explícita, no predicción. Candidato si stock <= mínimo registrado (o 3 si falta), o si hay al menos 5 unidades de salida en 30 días y las salidas superan el stock actual. Cantidad sugerida: `max(0, max(minimo + 1, salidas_30d) - stock)`.
- Las salidas incluyen descorche, venta, cata y rotura: no se equiparan automáticamente con ventas/demanda. No hay órdenes de compra automáticas.
- Se devuelven hasta 20 candidatos de cada lista, con totales SQL y `lists_truncated`. La IA usa límites menores (10 candidatos y 12 grupos por dimensión).
- `references_without_recorded_exits` y `movement_coverage` advierten que ajustes absolutos, Excel y operaciones anteriores sin movimientos no constituyen un ledger completo. No se inventan entradas ni consumo previo.

## CSV

Descarga UTF-8 con BOM y `Content-Disposition: attachment`. Incluye IDs, cava, nombre, añada, tipo, país, existencias, precio de compra/venta, valor conocido, base de valoración, moneda vacía y última lectura/estado ambiental de la cava del ítem. Sin sensor o lectura, los valores quedan vacíos y el indicador es stale. También se incluye el indicador agregado del espacio.

El límite técnico es 10.000 fichas: exceso devuelve `413`, nunca un archivo silenciosamente incompleto. Campos de texto que podrían interpretarse como fórmulas de hoja de cálculo se neutralizan; el escape de comas y saltos de línea se realiza con el módulo `csv` de Python. No incluye claves de sensores ni credenciales.

## DeepSeek

El lector SQL del asistente conserva el contexto previo y agrega `inventory_context.analytics`, reutilizando las mismas consultas de analítica e histórico ambiental que los endpoints. Tanto `CHAT` como `SOMMELIER_ANALYSIS` reciben el resumen estructurado: conteos, valor conocido, distribuciones, rotación, reposición orientativa, lecturas, antigüedad e incidentes activos. No se envía la serie histórica completa ni el payload IoT arbitrario.

El system prompt exige usar exclusivamente los números suministrados, declarar faltantes antes de concluir, reconocer límites del muestreo y adaptar la orientación a conservación/organización/rotación. Prohíbe publicidad, descuentos, promociones y venta cruzada externa. Sigue siendo de solo lectura, sin herramientas para cambiar inventario o sensores.

Esto mejora el sustento del contexto, pero no constituye una garantía matemática de que un proveedor generativo nunca alucine. Las pruebas usan proveedor simulado; no se hicieron llamadas reales ni se afirma validación enológica.

Los endpoints legacy de análisis Gemini mantienen su proveedor y contrato. No se sustituyen por DeepSeek ni se cambia la semántica de streaming existente en este trabajo.

## Migración y pruebas

Nueva revisión Alembic: `20261128_environment_analytics`, posterior a `20261120_active_subscriptions`.

- Agrega `device_environment_states`, columnas ambientales tipadas/umbrales/motivo/cava al histórico y cava de origen a incidentes; índices de consulta.
- Conserva las lecturas antiguas. Hace backfill de temperatura/humedad numéricas seguras; no inventa umbrales ni la cava histórica de los registros anteriores.
- Los puntos legacy pueden tener `is_out_of_bounds`, `thresholds` y cava histórica desconocidos. Una consulta de cava no atribuye artificialmente registros legacy sin cava conocida.
- El snapshot actual se construye al recibir nuevas lecturas; no se inventa una comunicación reciente durante la migración.
- Respaldo y coordinación de instancias antes de `python -m alembic upgrade head`. No ejecutar startup contra datos existentes para probar una migración.

Pruebas compatibles con el runner unittest existente y con pytest:

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:TEST_DATABASE_URL = 'postgresql+asyncpg://postgres:postgres@localhost:5432/vinevault_core_db'
.\venv\Scripts\python.exe -B -m pytest tests/test_analytics.py -q -p no:cacheprovider
.\venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

Los casos de integración crean/eliminan esquemas temporales, no ejecutan lifespan ni semillas y simulan autenticación Edge/proveedores externos. Sin `TEST_DATABASE_URL` se omiten; los casos de política pura no necesitan DB.

### Verificación realizada el 2026-11-28

232 pruebas correctas con pytest, ejecutadas por bloques: 19 de `test_analytics.py`, 17 de cuotas, 79 de alertas/tenancy/suscripciones/inventario unificado/autocompletado y 117 del resto de módulos. Los dos intentos monolíticos alcanzaron el timeout de 600 segundos y no se contabilizan como ejecuciones aprobadas. Las advertencias observadas son de deprecación Pydantic en configuración/esquemas IAM existentes.

Se verificaron migración y backfill en esquemas temporales, no en la base habitual. No se ejecutó el lifespan de producción ni se validaron llamadas reales a DeepSeek, entrega de Kafka o hardware. `git diff --check` sin errores de whitespace.
