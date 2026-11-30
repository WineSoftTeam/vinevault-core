# Pruebas antes del despliegue

## Preparación local (Python 3.11)

Desde la raíz del repositorio, con un entorno virtual:

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt
docker compose -f docker-compose-test.yml up -d --wait
$env:TEST_DATABASE_URL = 'postgresql+asyncpg://postgres:postgres@localhost:5432/vinevault_core_db'
```

No levantar simultáneamente el compose de producción: comparten puerto y nombre de contenedor. Preferir una base dedicada y descartable. El usuario de PostgreSQL necesita permisos de creación/eliminación de esquemas. No usar credenciales ni URLs de producción.

## Un comando

Con las dependencias instaladas, PostgreSQL disponible y `TEST_DATABASE_URL` exportada:

```powershell
.\venv\Scripts\python.exe -B -m pytest --require-database
```

En Linux/CI: `python -B -m pytest --require-database`. Incluye tanto los tests históricos basados en unittest como los nuevos flujos pytest. Cualquier fallo devuelve código distinto de cero. Sin la URL, `--require-database` falla al configurar pytest; con una base inaccesible, los casos DB fallan, no se omiten silenciosamente.

Solo los nuevos flujos: `python -B -m pytest tests/integration --require-database -v`.
Sin PostgreSQL se puede ejecutar `python -B -m pytest`: los casos DB se omiten, pero esto **no** sustituye el check previo al despliegue. Los tres casos de salud simulada no necesitan DB.

## Estructura y aislamiento

- `pytest.ini`: descubrimiento en `tests/`, imports compatibles con los helpers históricos, asyncio estricto y loops por caso.
- `tests/conftest.py`: configuración de seguridad **antes** de importar la app. Sustituye la URL habitual por la de test (o una URL deshabilitada), desactiva Kafka y credenciales IA y usa una clave JWT solo de pruebas. Valida `--require-database`.
- `tests/integration/conftest.py`: fixtures `database`, `client`, `account`, `owner`, `sensor`, `pro_owner`. Cada caso DB crea `test_api_flow_<uuid>`, usa únicamente ese esquema y lo elimina en `finally`, incluso ante fallos. Las sesiones de requests pueden hacer commits reales sin contaminar otros casos. No se ejecuta lifespan ni los seeds mutantes de `app/main.py`.
- `client` utiliza `httpx.ASGITransport` sobre la app real. `get_db` y las factorías locales de sesiones de health/importación se redirigen al esquema temporal. Las sustituciones se restauran al terminar.
- Las cuentas se registran y autentican por las rutas IAM reales (login form `username`/`password`); no se sustituyen JWT ni guards de pertenencia. Se mantienen cuotas Free normales. La fixture Pro crea un ciclo ACTIVE iniciado/no vencido, sin simular el proveedor de pagos ni otorgar permisos por un simple flag.
- La fixture sensor crea un dispositivo asignado y un Edge activo con API key ficticia. Los envíos usan su Bearer real, no un bypass de autenticación Edge. Los umbrales se configuran por API.
- Se bloquean los transportes HTTP de red de httpx durante todos los nuevos flujos. Solo ASGITransport y MockTransport están permitidos. No se inicia Kafka y no se realizan llamadas reales a DeepSeek/Google. Este bloqueo no es un sandbox de sockets para bibliotecas arbitrarias; los mocks históricos conservan su propio aislamiento.

Se requiere PostgreSQL real: SQLite no reproduce JSONB, enums, agregados ni `SELECT FOR UPDATE`. El esquema se crea con metadata, igual que el helper histórico `PostgresAPITestCase`; estas fixtures **no** certifican por sí solas una migración desde una base antigua. Las pruebas Alembic existentes siguen ejecutándose en sus esquemas temporales.

Los overrides globales de la app exigen ejecución secuencial dentro de cada proceso. No se añade soporte de concurrencia entre tests/threads; la concurrencia dentro de un flujo se prueba por los casos históricos específicos.

## Flujos añadidos

| Archivo | Verificación |
| --- | --- |
| `tests/integration/test_health.py` | `/health` con DB simulada sana, error de conexión y timeout; `200`/`503`, `SELECT 1` y sanitización de errores. |
| `tests/integration/test_api_flows.py` | Registro/login/onboarding; salud con SQL real; rutas sin sesión y otro tenant; crear/listar/editar/borrar inventario; descorche y stock; rechazo de exceso y cantidad cero sin movimientos extra. |
| mismo archivo | Umbrales persistidos por API; autenticación Edge; lecturas normales sin incidente, fuera de rango con incidente, lectura estable sin duplicar histórico y recuperación; snapshot fresco y filtro temporal. |
| mismo archivo | Referencias vs botellas, valorización parcial, botellas sin precio, estancamiento de 45 días, CSV parseable y aislamiento de reportes. |
| `tests/integration/test_assistant_http.py` | CHAT y SOMMELIER_ANALYSIS usando el adaptador DeepSeek real con HTTP simulado; contexto estructurado calculado por SQL, sin herramientas de escritura. |
| mismo archivo | Timeout, error de red, JSON inválido, respuesta incompleta, cuota y fallo upstream: errores controlados `504`/`503`/`502`/`429`, sin reintentos ni fuga de secretos. Free/sin sesión no invocan al proveedor; inventario vacío responde localmente. |

**Contrato preservado:** stock insuficiente devuelve `409`, no `400`/`422`. Cantidades inválidas devuelven `422`. No se modifican endpoints productivos para adaptar los tests.

Se conserva cobertura histórica de roles, cuotas/concurrencia, exportaciones, límites Pro, deadband/heartbeat, rollback, migraciones y proveedores. Véanse también `docs/analytics.md` y los tests `test_*` existentes.

## GitHub Actions

`.github/workflows/ci.yml` instala `requirements-dev.txt`, levanta PostgreSQL 15 como service y ejecuta pytest con `--require-database`. Publica `test-results/pytest.xml` como artefacto incluso si hay fallos. No necesita secretos reales, internet hacia proveedores IA, Render activo ni broker.

El workflow manual `.github/workflows/post-deploy-smoke.yml` permanece separado: comprueba URLs públicas después del despliegue, no reemplaza esta suite. Para impedir merges o despliegues, seleccionar el check **Core CI / test** como obligatorio en las reglas de protección de GitHub/Render; el YAML por sí solo no cambia esa configuración externa.

## Siguientes casos recomendados

- Contratos Core/Edge y entrega Kafka/outbox con broker efímero, incluidos replay y reconexión.
- Migración completa sobre un respaldo anonimizado representativo y restauración verificada.
- Pruebas de carga y carreras de stock con múltiples procesos, además de los casos de concurrencia actuales.
- Despliegue Render de staging con comprobación de readiness, TLS y variables reales (sin invocar IA de pago).
- SSE de análisis Gemini, desconexión del cliente y cancelación en una suite de transporte específica; no confundirlo con el endpoint conversacional DeepSeek.

## Verificación local de la nueva suite

La suite inicial de integración completó **16 passed**. Tras el refuerzo de resiliencia, el comando de [operations-observability.md](operations-observability.md) completa **34 passed**, incluyendo los nuevos tests de telemetría/logging y estos flujos. La ejecución sin `TEST_DATABASE_URL` y con `--require-database` se rechaza como error de configuración, antes de importar la app. No se llamó a proveedores externos ni se ejecutó el arranque de la aplicación. Se observaron únicamente las advertencias existentes de deprecación Pydantic en configuración/IAM.
