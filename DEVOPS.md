# Runbook DevOps de VineVault

Guía de cambios, respaldo, recuperación y evidencia operativa. **No ejecutar comandos de escritura contra producción sin confirmar el destino, respaldo verificado y autorización.** Un deploy de código no constituye un respaldo de PostgreSQL.

## 1. Estado real del repositorio

- PostgreSQL 15 en compose/CI; SQLAlchemy async + asyncpg en `app/core/database.py`. Modelos de IAM, device, wine_cellar, telemetry, shared y subscriptions comparten `Base.metadata`.
- Alembic ya está configurado en `alembic.ini`, `migrations/env.py` y `migrations/versions/`. Usa el mismo constructor de URL/TLS que la aplicación y requiere conexión **online**. No ejecuta lifespan ni seeds.
- `init_db()` comprueba parte del esquema y llama a `create_all`: crea tablas faltantes, **no actualiza columnas ni sustituye migraciones**. El arranque también modifica datos (inventario de fábrica y Edge); no usarlo para ensayar una recuperación o migración. Ver advertencia en README/AGENTS.
- `Dockerfile` ejecuta `alembic upgrade head` antes de Uvicorn. `python run.py` es desarrollo y no aplica Alembic automáticamente.
- CI (`.github/workflows/ci.yml`) usa Python 3.11, PostgreSQL 15 y **pytest**, no unittest como runner principal. Ahora migra la DB descartable de CI y comprueba el esquema antes de los tests. Casos DB crean esquemas temporales; `--require-database` evita omisiones por falta de URL.
- Existen ramas `main`/`develop` y mensajes con prefijos `feat`, `fix`, `test`, `chore`; no se encontró una política de commits obligatoria ni integración automática con un tablero. Las plantillas añadidas facilitan la trazabilidad, no configuran GitHub/Render/Netlify externamente.

## 2. Destinos, variables y secretos

| Entorno | Destino y control |
| --- | --- |
| Desarrollo | PostgreSQL local; `.env` local no versionado. Compose test solo levanta PostgreSQL. |
| Tests/CI | `TEST_DATABASE_URL` explícita; esquema exclusivo por worker con reset entre casos API y esquemas nuevos para DDL; nunca producción. CI además usa una DB `vinevault_ci` efímera para migración desde cero. |
| Producción | API en Render; confirmar proveedor y DB reales (Neon, Render PostgreSQL u otro) en su consola. No asumir que la base está alojada en Render porque la API lo esté. |
| UI | Netlify, solo configuración pública `API_BASE_URL`; nunca credenciales DB/IA/JWT. |

`DATABASE_URL` no vacía prevalece sobre `DATABASE_HOST/PORT/NAME/USER/PASSWORD`, incluso sobre compose. La aplicación/Alembic convierten `postgresql://` a asyncpg y eliminan parámetros query de la URL: activar TLS con **`DATABASE_SSL=true`**, no confiando en `?sslmode=`. Si el proveedor ofrece endpoint directo y pooler transaccional, preferir conexión directa para migraciones y herramientas de respaldo. Coordinar límites de conexiones.

En Render: revisar `ENVIRONMENT=production`, `DATABASE_URL`, `DATABASE_SSL`, `SECRET_KEY` única de al menos 32 caracteres, `CORS_ORIGINS` con el origen HTTPS real de Netlify, `SERVICE_VERSION` identificable, Kafka si aplica y claves IA/Edge necesarias. Secretos solo en los almacenes de entorno; no en commits, capturas, tarjetas, logs, comandos con URL completa ni artefactos CI. `.env.example` contiene nombres, no credenciales.

En Netlify: `API_BASE_URL` pública HTTPS de Core, comando configurado en el repo UI `npm run verify` (pruebas + build); publish `dist/vinevault-ui/browser`. El build genera el entorno: no editar manualmente `environment.generated.ts`. Ver también `DEVOPS.md` del repositorio UI; un cambio local no demuestra que esa configuración esté desplegada.

### Render: entorno, Gemini y SHA tras el push

1. Revisar por canal seguro `SECRET_KEY` fuerte antes de activar `ENVIRONMENT=production`. En **Environment** del servicio correcto definir `ENVIRONMENT=production`, `DATABASE_SSL=true`, el destino DB autorizado y CORS de Netlify. Las variables del proceso prevalecen sobre `.env`; el código normaliza espacios/mayúsculas y rechaza nombres de entorno desconocidos. No se fuerza production por detectar Render: staging también puede desplegarse allí.
2. Gemini es opcional. Para habilitarlo: `GEMINI_ENABLED=true`, `GEMINI_API_KEY` nueva en el almacén de secretos y `GEMINI_MODEL` válido para la cuenta. Para exclusión deliberada: `GEMINI_ENABLED=false`; no añadir una clave ficticia. `GEMINI_ENABLED=true` sin clave deja modo contingencia y **no impide arrancar**. DeepSeek es independiente del análisis Gemini.
3. Guardar, revisar rama de deploy y hacer deploy del commit aprobado tras su PR/CI. No activar un segundo migrador además del Dockerfile. Registrar SHA completo de `git rev-parse HEAD`, URL PR/CI y **deploy ID + SHA que muestra Render**, no solo la etiqueta `SERVICE_VERSION`.
4. Render proporciona `RENDER_GIT_COMMIT`. `/health` publica `revision` solo cuando es un SHA válido de 40 caracteres; fuera de Render queda `null` salvo configuración explícita de esa variable. `version` es SERVICE_VERSION, no un fallback que finja ser SHA. No se obtiene el SHA ejecutando Git en el contenedor. Comparar `revision` con el SHA mostrado en el deploy (puede ser el merge commit y no el head previo de develop).
5. `/` devuelve metadatos (`service`, `version`, `environment`, enlaces), **no** prueba DB ni publica `revision`. Verificar en `/health`: `status=ok`, `environment=production`, `checks.database=ok` y `revision` esperada. En `checks.ai` se conservan los booleanos compatibles y se añade `gemini`: `enabled`, `status` (`configured`, `not_configured`, `disabled`), `mode` (`enabled`, `contingency`) y `provider_checked=false`. `configured` solo significa configuración presente: health no valida clave, cuota/modelo ni hace llamadas facturables. La ausencia de IA no cambia por sí sola el HTTP 200; una falla de DB sí da 503.
6. Si Gemini entra en alcance del release, autorizar una prueba funcional con usuario sintético Pro y registrar solo código/latencia/reason, nunca prompts, claves o respuestas reales. Si no, aprobar explícitamente su exclusión/contingencia en la tarjeta. Adjuntar evidencia sanitizada y aprobación; no afirmar que el código local ya está en producción.

## 3. Esquema reproducible y cambios de BD

### Cadena actual

El orden lo determina `down_revision`, **no** ejecutar archivos Python/SQL a mano:

1. `20261116_space_memberships`: bootstrap de una base nueva o conversión de propietarios legacy a membresías OWNER.
2. `20261116_unified_wine_items`: ficha unificada de inventario/movimientos.
3. `20261117_resource_quotas`: cuotas y allowances.
4. `20261118_simplified_tasting`: notas/cata.
5. `20261119_subscription_intents`: intenciones de compra.
6. `20261120_user_preferred_language`: idioma de usuario.
7. `20261120_active_subscriptions`: ciclos de suscripción.
8. `20261128_environment_analytics`: snapshots/histórico ambiental y campos analíticos.

Confirmar siempre con `alembic heads/history`, ya que una versión futura puede añadir revisiones. Los downgrades destructivos están **bloqueados**; no se ofrece rollback automático de datos.

### Base nueva (sin datos)

Instalar Python 3.11 y `requirements.txt`; configurar el destino de desarrollo o una base vacía dedicada en el proveedor. Desde el checkout exacto que se desplegará:

```bash
python -m alembic heads
python -m alembic history
python -m alembic upgrade head
python -m alembic current
python -m scripts.check_database
```

El último comando es **solo lectura** (transacción READ ONLY): compara la revisión con el único head del código y comprueba presencia de tablas/columnas ORM. Sale `0` si coincide, `1` si falta esquema/revisión o hay varios heads y `2` ante fallo de conexión/configuración durante la ejecución. No imprime DSNs ni datos de negocio. No certifica tipos, índices, constraints, permisos, datos ni ausencia de columnas extra; complementar con tests e inspección de la migración. No ejecuta `app.main`, `create_all` ni seeds.

### Checker autónomo desde el checkout

Desde la raíz, `python scripts/check_database.py` equivale a `python -m scripts.check_database`; el script incorpora la raíz a imports y resuelve Alembic/migrations desde su ubicación. Requiere **Python 3.11**, checkout completo (app, migrations, alembic.ini) y `python -m pip install -r requirements.txt` (incluye SQLAlchemy, asyncpg, Alembic, configuración y dependencias de los modelos). No requiere FastAPI iniciado, Docker, pytest ni herramientas pg_dump.

Cargar `DATABASE_URL` de un destino autorizado mediante entorno seguro (o `.env` local ignorado), `DATABASE_SSL=true` para conexión remota verificada y la configuración válida habitual: en staging/production también `SECRET_KEY` fuerte por la validación compartida. Para un checker aislado puede usarse `ENVIRONMENT=test` sin arrancar la aplicación. No se hace una consulta productiva automáticamente. El usuario DB necesita conexión, acceso al esquema y lectura de revisión/catálogos; no necesita permisos de escritura para este script. Si faltan dependencias, el intérprete puede fallar antes del JSON sanitizado: instalar requirements primero.

La imagen API actual no contiene `scripts/` ni herramientas PostgreSQL: ejecutar desde checkout/job administrado, no asumir que Render Shell expone un checkout completo dentro de Docker.

Solo después arrancar la app: el lifespan puede normalizar los 50 dispositivos y reconciliar/eliminar registros Edge según su configuración. Verificar credenciales/configuración autorizadas antes del primer arranque. No arrancar contra una copia de recuperación para «ver si funciona» sin controlar esas mutaciones.

### Base existente/legacy

1. Identificar ambiente, proyecto/proveedor, base, versión PostgreSQL y commit. Confirmar destino sin publicar la URL.
2. Registrar revisión actual (`alembic current`), head objetivo y cambios esperados. **Respaldo verificado y restauración ensayada** según sección 4.
3. Ensayar `upgrade head` en una copia aislada del estado real, no solo una base vacía; comparar conteos, membresías OWNER, inventario/stock/movimientos, asignaciones, ciclos Pro y restricciones. Registrar evidencia anonimizada.
4. Ventana de cambio: detener/coordinar todos los escritores (API, ingesta, consumidores/jobs/importaciones), no solo ocultar la UI. Confirmar qué ocurre con los mensajes IoT pendientes. No lanzar dos migradores simultáneos.
5. Ejecutar en una única instancia administrada:

```bash
python -m alembic current
python -m alembic heads
python -m alembic upgrade head
python -m scripts.check_database
```

6. Ante fallo, no iniciar/reintentar a ciegas: verificar revisión y estado transaccional, logs sanitizados y copia de ensayo. No borrar tablas, manipular `alembic_version` ni ejecutar `alembic stamp head` para fingir una migración aplicada.
7. Validar cambios/conteos; recién entonces iniciar escritores y aplicar el checklist de despliegue. `upgrade head` repetido en una base ya al día no ejecuta otra vez las revisiones; eso **no** implica que cualquier script SQL arbitrario sea idempotente.

La primera revisión aborta si faltan identidades para propietarios legacy o si el esquema contiene solo una de las tablas `users/spaces`. Conciliar con autorización, sin inventar propietarios. Algunas revisiones históricas importan tablas ORM actuales y el bootstrap usa metadata actual: conservar checkout/dependencias asociados al release y probar tanto bootstrap como copia legacy. No editar revisiones ya aplicadas; agregar revisiones forward explícitas (`python -m alembic revision -m "descripcion"`) con operaciones revisadas y pruebas de preservación de datos. Alembic offline (`--sql`) no está soportado por esta cadena.

### Render: lugar de la migración

- Preferir **Pre-Deploy Command**/job de migración único cuando el plan lo permita, con writers coordinados. En ese caso adaptar el comando Docker/start en un cambio revisado para evitar dos migradores; no activarlo sin revisar que el Dockerfile también migra.
- El Dockerfile actual migra antes de Uvicorn; en runtime Python nativo sin pre-deploy usar `python -m alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Para una sola instancia es un mecanismo simple, no una garantía de despliegue sin downtime. Un rolling deploy puede mantener la versión vieja escribiendo: detenerla/coordinarla o diseñar cambios expand/contract compatibles antes de escalar.
- Si el plan tiene Shell, aplicar comandos desde el checkout exacto en esa sesión con su entorno. Si no, usar un job/estación administrada con acceso seguro. No borrar/recrear el servicio ni la base para forzar una migración.

## 4. Respaldos y restauración

### Verificar respaldos automáticos (consola del proveedor)

El código no puede certificar backups/PITR ni su disponibilidad en un plan gratuito. Responsable de BD debe registrar en la tarjeta/release:

- Proveedor/proyecto/base correctos; plan contratado y función real de backup/snapshot/PITR habilitada.
- Último respaldo **terminado correctamente**, hora UTC, cobertura, frecuencia, retención, ventana recuperable más antigua/reciente, zona/almacenamiento y permisos para restaurar. No basta con una opción marcada.
- RPO máximo aprobado (pérdida de datos tolerable) y RTO objetivo (tiempo de recuperación), con propietario. No inventar valores contractuales: acordarlos y medirlos en un ensayo.
- Evidencia de una restauración reciente en destino aislado y su duración; alertas ante fallo/antigüedad. Si el plan no incluye recuperación suficiente, acordar backup externo cifrado y/o cambio de plan **antes** de declarar listo producción.
- Revisar si una rama/snapshot depende de la base origen y puede expirar al borrarla. Guardar al menos una copia recuperable fuera del servicio cuando lo exija el riesgo/retención acordada.

### Neon: completar evidencia PITR/RPO sin restaurar producción

El administrador debe completar esta ficha en la tarjeta del release (el código no accede a la consola ni presume prestaciones de un plan):

| Dato requerido | Cómo obtenerlo / registrar |
| --- | --- |
| Proyecto, rama y base | En consola Neon seleccionar el proyecto y la rama que realmente utiliza Core; registrar IDs/nombres autorizados, no el DSN |
| Plan y history window efectiva | Revisar **Backup & Restore / History window** del proyecto/rama; anotar ventana configurada y límite real del plan, hora de consulta UTC y responsable |
| Punto más antiguo y más reciente recuperable | Inspeccionar selector de **Restore from history** / Time Travel Assist, sin confirmar ninguna operación; registrar timestamps UTC o referencia LSN protegida |
| Backups/snapshots programados | Registrar si existen, frecuencia, último terminado, retención y referencia protegida; si no están habilitados/disponibles, indicarlo expresamente |
| RPO observado y objetivo | Registrar instante del incidente/ensayo y último punto recuperable validado: diferencia = ventana de pérdida potencial; acordar máximo tolerable. La duración de history window **no es** el RPO |
| RTO observado y objetivo | Medir desde inicio de recuperación hasta aprobación del servicio, separando provisión, restauración, verificación, switch/arranque y flujos; acordar objetivo con datos/producto |
| Evidencia y aceptación | ID del ensayo aislado, volumen, revisión/SHA, tiempos, conteos autorizados, URL tarjeta y aprobación. Sin secretos ni archivos dump |

Para ensayar, crear una rama/base de recuperación **separada** y comprobar destino con otro responsable. La acción Neon **Restore from history sobrescribe todas las bases de la rama elegida**: nunca confirmar sobre la rama productiva como ensayo. Consultar la documentación oficial de [Instant restore](https://neon.com/docs/introduction/branch-restore) y [history window](https://neon.com/docs/postgres/backup-restore/history-window); sus capacidades/descripciones no certifican la configuración de esta cuenta. Si no hay PITR suficiente, aprobar un backup externo cifrado/programado y ensayarlo. No marcar cerrado solo por disponer de una rama o por una restauración sintética local.

### Respaldo manual recomendado: formato custom

Usar herramientas PostgreSQL instaladas en estación/job seguro (el Dockerfile de API **no** incluye `pg_dump/psql`). `pg_dump` debe ser de la misma major o una compatible más nueva que el servidor; restaurar con herramientas compatibles y ensayar contra la versión destino. No asumir restauración hacia una major anterior.

Ejemplos **Bash/Linux**. Preparar `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE` mediante el entorno seguro y contraseña en `PGPASSFILE`/`.pgpass` con permisos `0600`; no poner contraseña en comandos ni pegarla en el tablero. En Windows, libpq soporta `%APPDATA%\postgresql\pgpass.conf`; restringir ACL al usuario. Para remoto usar TLS según el proveedor: preferir `PGSSLMODE=verify-full` y `PGSSLROOTCERT` con su CA. Estos parámetros son de **libpq**, independientes de `DATABASE_SSL` de asyncpg.

```bash
set -euo pipefail
pg_dump --version
psql --no-psqlrc -v ON_ERROR_STOP=1 -c 'SELECT current_database(), current_user, version();'
mkdir -p backups
chmod 700 backups
umask 077
BACKUP="backups/vinevault-$(date -u +%Y%m%dT%H%M%SZ).dump"
test ! -e "$BACKUP"
pg_dump --format=custom --no-owner --no-acl --file="$BACKUP"
test -s "$BACKUP"
pg_restore --list "$BACKUP" > "$BACKUP.toc"
sha256sum "$BACKUP" > "$BACKUP.sha256"
```

Confirmar verbalmente/por revisión que la salida de la consulta identifica **origen autorizado**, no otro ambiente. Si cualquier paso falla, el respaldo no se acepta. `--list`, tamaño y checksum solo detectan errores básicos: la validación definitiva es restaurar y comprobar datos. `pg_dump` obtiene un snapshot consistente de una sola base, pero no de servicios externos/Edge: coordinar escritores antes del respaldo pre-migración y anotar instante de corte y mensajes pendientes.

Copiar archivo + checksum + manifiesto a almacenamiento **cifrado**, restringido y con retención acordada; no confiar solo en el disco de Render ni en `backups/`. Un dump contiene emails, hashes y claves de dispositivos aunque el código no las imprima. `.gitignore` evita commits accidentales de `backups/`, `*.dump`, `*.backup`; no es cifrado. No subir dumps como artefactos de CI, adjuntos de incidencias ni capturas. Registrar solo una referencia protegida, SHA-256, tamaño, hora UTC, versión PostgreSQL/herramientas, revisión Alembic y commit de origen. Las opciones `--no-owner --no-acl` no conservan roles/grants globales: inventariar y recrear permisos mínimos por separado.

PowerShell: usar directamente `pg_dump --format=custom --no-owner --no-acl --file=$Backup` y comprobar `$LASTEXITCODE` tras **cada** herramienta; calcular/verificar hash con `Get-FileHash -Algorithm SHA256`. No usar `>`/pipelines para transportar el binario del dump. Los ejemplos Bash no se pegan tal cual en PowerShell.

### Ensayo de restauración / recuperación

1. Obtener autorización y seleccionar destino **nuevo y vacío**, aislado de producción. Crear la base mediante el proveedor o administrador; no ejecutar lifespan ni migraciones antes de restaurar. Usar igual major PostgreSQL o una versión compatible ensayada.
2. Guardar evidencia del destino y cambiar `PGHOST/PGPORT/PGUSER/PGDATABASE`/`PGPASSFILE` al **destino**, no solo un nombre local. Verificar por consulta; conservar el origen sin modificaciones. No usar `--clean`, `DROP DATABASE` ni una restauración sobre producción como ensayo.
3. Comprobar SHA-256 contra el manifiesto seguro; `sha256sum --check` asume las mismas rutas relativas que el manifiesto. Ejecutar:

```bash
set -euo pipefail
sha256sum --check "$BACKUP.sha256"
psql --no-psqlrc -v ON_ERROR_STOP=1 -c 'SELECT current_database(), current_user;'
pg_restore --dbname="$PGDATABASE" --no-owner --no-acl --exit-on-error --single-transaction "$BACKUP"
```

4. Si se usa **PITR/snapshot del proveedor**, elegir instante anterior al incidente y restaurar a nueva base/rama; no sobrescribir el origen. Continuar con las mismas validaciones. La semántica/retención depende del plan real.
5. Validar con el **checkout correspondiente al respaldo**: configurar `DATABASE_URL`/TLS de esa copia, `alembic current`, `python -m scripts.check_database`; revisar tablas, constraints/permisos, conteos y muestras autorizadas de memberships, existencias, movimientos, dispositivos/asignaciones y suscripciones. Guardar resultados agregados sin PII/claves. Un backup antiguo puede estar por debajo del head del código nuevo: no «corregirlo» con `stamp`.
6. Para probar la versión nueva sobre esa copia, aplicar Alembic una sola vez y repetir verificaciones. Ejecutar flujos con usuarios sintéticos y proveedores simulados; no lanzar pytest contra credenciales de producción ni cobrar IA real.
7. Registrar inicio/fin, RTO observado, último dato recuperado, RPO observado y discrepancias. Comprobar pérdida o duplicación de movimientos/IoT/outbox; no reinyectar eventos indiscriminadamente. Eliminar la copia de ensayo solo tras aprobación y respetando retención/seguridad.
8. Para recuperación real: tras validar, aprobar el cambio de conexión de Core y reiniciar de forma coordinada; verificar seeds/configuración antes de iniciar, reanudar escritores gradualmente, vigilar y mantener la base afectada aislada para investigación. No borrar el original para «limpiar» el incidente.

**Alternativa SQL plano (solo si se eligió ese formato):** producir con `pg_dump --format=plain --no-owner --no-acl --file="$PLAIN_BACKUP"` y cargar en destino vacío mediante `psql --no-psqlrc -v ON_ERROR_STOP=1 --single-transaction --file="$PLAIN_BACKUP"`. No combinarlo con `pg_restore` ni restaurarlo sobre tablas ya creadas. Cifrar/proteger igual que el custom.

## 5. Checklist Render / Netlify

### Antes de promover

- [ ] Tarjeta/PR, responsable de cambio/BD, ventana, rollback y aprobación identificados.
- [ ] SHA Core/UI, revisión Alembic origen/objetivo y dependencias registradas; CI requerido correcto (`pytest --require-database`, informe JUnit y migración desde cero).
- [ ] Variables Render/Netlify revisadas sin revelar valores; destinos, TLS, CORS, secreto JWT y `API_BASE_URL` correctos. Nunca compartir DB entre tests y producción.
- [ ] Backup correcto + referencia protegida + restauración ensayada; RPO/RTO acordados. Coordinar todos los escritores y una sola ejecución de migración.
- [ ] Migración en copia real validada, compatibilidad de código viejo/nuevo revisada. No confundir `health=200` con esquema actualizado.
- [ ] Revisar que el arranque puede reconciliar dispositivos y Edge; guardar/configurar los valores autorizados y prever resync de Edge/Kafka.

### Después de promover

- [ ] `alembic current` coincide con `heads` del release; `python -m scripts.check_database` sale 0 con la conexión del destino.
- [ ] `GET <Render>/health` = 200 y `checks.database=ok`; `/` muestra versión esperada. Netlify carga y apunta a Core esperado.
- [ ] Ejecutar workflow manual **Post-deploy smoke check** o `python scripts/smoke_check.py --backend-url https://<core> --frontend-url https://<ui>`. Es smoke público, no valida login/datos/Kafka.
- [ ] Con usuario/espacio sintético: login por formulario, aislamiento tenant, inventario/salida sin stock negativo, histórico/analítica/CSV. Limpiar solo esos datos autorizados. No mutar inventario real como smoke.
- [ ] IoT: confirmar snapshot/última comunicación y procesamiento real de eventos/alertas si está habilitado; revisar backlog, consumidor/outbox y Edge. `/health` no prueba Kafka ni frescura de sensores.
- [ ] IA: configuración y degradación controlada; preferir staging/mocks para errores. Una llamada real requiere autorización de coste; no es necesaria para el smoke público. DeepSeek/Gemini se comprueban por separado.
- [ ] Revisar eventos JSON (`request_id`, código, latencia, `database.unavailable`, `internal.error`, `deepseek.assistant.failed`, rechazos IoT) durante la ventana de observación acordada. No buscar stacktraces ni copiar cuerpos/secretos. Ver [operación y observabilidad](docs/operations-observability.md).
- [ ] Adjuntar evidencias sanitizadas, IDs de deploy, tiempos, responsable y resultado al PR/tarjeta. Cerrar solo tras aceptación y periodo de observación.

Configurar fuera del repo el check **Core CI / test** como obligatorio y la condición de deploy tras CI/approval. El YAML no impone por sí solo protección de ramas ni controla auto-deploy de Render/Netlify.

### Smoke de release con identidad de despliegue

`python scripts/smoke_check.py --backend-url https://<core> --expected-environment production --expected-revision <SHA-completo-de-40-hex>` valida HTTP 200, JSON `status=ok`, DB `ok` y coincidencia exacta del entorno/SHA solicitado. Se admiten también `EXPECTED_ENVIRONMENT` y `EXPECTED_REVISION`; argumentos CLI prevalecen. Puede añadirse `--frontend-url https://<ui>` y ajustar `--timeout` para un diagnóstico autorizado. El workflow manual ofrece los mismos inputs; no interpola sus valores como código shell.

Sin expectativas comprueba salud DB, pero **no acredita identidad del release**. Revisión ausente, entorno distinto, JSON inválido o DB degradada fallan. El estado Gemini sigue siendo configuración, no una llamada facturable al proveedor. No reemplaza pruebas autenticadas ni se ejecuta automáticamente tras Render.

### Política de calidad y seguridad de merge — 2026-11-30 UTC

- Checks requeridos a configurar por administrador: **Core CI / test**, **Core CI / security**, **UI CI / build-and-test**, **UI CI / security**, según repo. Los jobs de seguridad son independientes: una vulnerabilidad no impide obtener el reporte de pruebas.
- Mínimo operativo implementado: cero tests fallidos/errores; Core exige DB explícita y adjunta JUnit/duraciones; compilación Python y migración/check de esquema deben pasar. UI exige scripts, i18n, tests headless y build productivo (compilador/plantillas/budgets); adjunta JUnit. No existe lint dedicado y no se presenta como ejecutado.
- Cobertura mínima funcional: cada cambio de comportamiento/seguridad necesita regresión del caso válido y del rechazo/fallo relevante; ejecutar la suite completa, no solo la selección. **No existe un porcentaje de cobertura instrumentado/acordado**; no se inventa 80/90 %. Cualquier umbral numérico requiere medición y aprobación del equipo antes de incorporarlo como gate.
- `python scripts/security_check.py` bloquea nombres sensibles rastreados o nuevos no ignorados (`.env*` salvo `.env.example`, claves, dumps/SQL y respaldos) y firmas de tokens conocidos/llaves privadas/JWT incrustados. Core permite SQL versionado bajo migrations, pero también inspecciona su contenido. Solo imprime ruta/tipo, no coincidencias. No analiza el historial ni garantiza detectar contraseñas arbitrarias: complementar con revisión y secret scanning administrativo.
- CI instala `pip-audit==2.9.0` y audita requirements.txt con transitivas: **cualquier vulnerabilidad no exceptuada o fallo de auditoría bloquea**. La única excepción explícita es la lista temporal de nueve IDs descrita abajo, autorizada el 2026-11-30 y con caducidad. UI audita lockfile productivo con `npm audit --package-lock-only --omit=dev --audit-level=high`: altos/críticos bloquean; moderados requieren seguimiento. Se publican reportes JSON incluso cuando fallan. Auditorías necesitan red; no usar `continue-on-error`, exclusiones genéricas o fixes forzados para fingir verde.
- Medición 2026-11-30 UTC: auditoría Core inicial **19 vulnerabilidades en 5 paquetes** (`python-dotenv`, `python-jose`, `python-multipart`, `starlette`, `ecdsa`); UI producción **7 (4 altas, 3 moderadas)**. Son bloqueos existentes detectados por el nuevo gate, **no excepciones aprobadas**. Actualizar dependencias y validar compatibilidad en un cambio revisado antes de merge/release; no se migró framework/JWT automáticamente en este ajuste local.

Actualización posterior del **2026-11-30 UTC**: dotenv **1.2.2**, python-multipart **0.0.34** y python-jose **3.5.0** instalados/probados; audit Core baja **19→9**, todavía bloqueante. FastAPI 0.115.6 requiere Starlette <0.42 y no admite sus fixes sin actualización conjunta; jose/ecdsa mantienen avisos sin fix seguro. Angular 21.2 actualizado, audit UI productivo **7→0**. Core **311 passed en 72.47 s**, Angular **703 passed**, build correcto con aviso de tamaño. Diagnóstico de los 19 registros, versiones/severidades, regresiones y seguimiento exacto en [cierre operativo, sección 9](docs/operational-closeout-20261130.md). No interpretar esta corrección parcial como aceptación de riesgo ni gate Core verde.

### Excepción temporal explícita de dependencias — autorizada 2026-11-30

Estado posterior a la medición anterior: por solicitud explícita del mantenedor en esta intervención se acepta **solo para el gate de dependencias Core** el riesgo de los nueve registros siguientes. No significa vulnerabilidades corregidas, ausencia de riesgo ni aprobación de producción.

| Paquete evaluado | IDs exactos exceptuados |
| --- | --- |
| python-jose 3.5.0 | `PYSEC-2026-4298` |
| ecdsa 0.19.2 | `PYSEC-2026-1325` |
| starlette 0.41.3 | `PYSEC-2026-161`, `PYSEC-2026-249`, `PYSEC-2026-248`, `PYSEC-2026-1942`, `PYSEC-2026-1941`, `PYSEC-2026-2281`, `PYSEC-2026-2280` |

- **Vigencia:** desde 2026-11-30 hasta antes de **2026-12-14T00:00:00Z**. Revisión prevista antes de 2026-12-07; el workflow bloquea al caducar, sin renovación automática. Ampliar IDs o plazo requiere nueva revisión/autorización explícita.
- **Alcance técnico:** nueve `--ignore-vuln` explícitos en `.github/workflows/ci.yml`, sin ignorar paquetes completos, severidades ni desactivar transitivas. Los IDs/aliases del mismo aviso se tratan conforme a pip-audit. Todo aviso distinto, error de red/resolución o fallo del guard sigue bloqueando. El JSON conserva los avisos ignorados; audit sin flags sigue mostrando los nueve.
- **Justificación:** FastAPI 0.115.6 impone Starlette <0.42; corregir todos los avisos requiere actualizar el par coordinadamente. python-jose 3.5.0 mantiene confusión DER sin fix y sigue arrastrando ecdsa sin fix previsto. El uso actual de algoritmo explícito/HMAC por defecto no justifica ocultar el riesgo de una configuración distinta. Hay formularios/uploads expuestos: la excepción no afirma falta de impacto.
- **Seguimiento obligatorio:** evaluar en rama separada `chore/security-framework-jwt` (nombre propuesto, no creada) FastAPI/Starlette compatible con Starlette >=1.3.1 y migración de python-jose a proveedor mantenido o versión corregida. Verificar compatibilidad access/refresh/exp/sub, algoritmos, tenant/auth, forms/uploads, middleware/SSE, suite completa y build. Retirar los nueve flags y el guard de caducidad al obtener auditoría sin excepciones en verde.
- **Responsabilidad:** revisión técnica a cargo del equipo Core; responsable nominal, tarjeta real y PR de remediación pendientes de registrar, no inventados. Registrar decisión antes de la fecha de revisión. Los controles Render/Neon, rotación, ramas y aceptación operativa siguen pendientes fuera de esta excepción.

Reproducir exactamente el comando del paso `Audit runtime dependencies (blocking)` del workflow, incluyendo sus nueve flags. No usar `|| true`, `continue-on-error`, ni una lista dinámica tomada del reporte. La evidencia pre-commit y prueba negativa están en la sección 10 del cierre operativo.

## 6. Rollback y recuperación ante un incidente

1. Abrir incidente y registrar hora UTC, alcance, último deploy sano, Core/UI SHA/deploy IDs, esquema y request IDs. Congelar promociones; si hay corrupción, detener escritores y consumidores inmediatamente. Preservar logs sanitizados y snapshot del estado afectado antes de intervenir.
2. **Código, sin daño de datos y esquema compatible:** volver al deploy estable en Render y publicar el deploy estable de Netlify desde sus consolas. Validar variables/build de esa versión. Revertir después mediante PR/commit `revert` (sin reescribir historial compartido) para que la siguiente promoción no reintroduzca el fallo.
3. **Esquema incompatible con código anterior:** un rollback de Render no revierte PostgreSQL. Preferir un fix forward/migración nueva revisada. No ejecutar `alembic downgrade` destructivo (bloqueado), `stamp`, SQL improvisado ni borrar tablas. Mantener modo mantenimiento si no hay versión compatible.
4. **Datos afectados:** aprobar punto de recuperación y pérdida aceptable; restaurar a destino nuevo según sección 4. Conciliar cambios legítimos posteriores al backup (stock/salidas/membresías/suscripciones), Kafka/outbox y caché Edge. No reproducir todo el tráfico a ciegas. Conservar el origen para análisis.
5. Validar esquema, `/health`, login/roles, datos y flujos; autorizar cambio de conexión y reanudación gradual. Registrar RPO/RTO reales, divergencias, workaround y evidencia. Rotar secretos si hubo exposición, sin publicarlos.
6. Abrir seguimiento de causa raíz y prueba que reproduzca el fallo, con dueño/fecha y criterio de aceptación. Cerrar incidente solo después de recuperación validada y enlazar el PR de corrección/mejora.

## 7. Trazabilidad: tablero, PR y ciclo de mejora

Todo PR Core/UI exige ID/URL real de tarjeta **o** `Mantenimiento interno: <justificación concreta>`; un N/A vacío no permite aprobar. El revisor comprueba el vínculo y criterio de aceptación. El repo no define un prefijo obligatorio ni acredita aceptación en tablero. Para emergencias sin tarjeta previa, abrirla antes de cerrar y enlazar retrospectivamente. No inventar IDs.

- Ramas sugeridas: `feat/<id>-descripcion`, `fix/<id>-descripcion`, `chore/<id>-descripcion`, desde `develop`; hotfix según política acordada. `main` representa promoción estable, no editar historia compartida. Estas son convenciones propuestas, no reglas técnicas ya instaladas.
- Commits consistentes con historial: `feat(db): ...`, `fix(iot): ...`, `test(api): ...`, `chore(devops): ...`; añadir `Refs <ID-o-URL>` en el cuerpo. Solo usar `Closes #N` para una issue real y cuando corresponda su cierre automático.
- `.github/pull_request_template.md`: vínculo, alcance, esquema, pruebas, riesgo, backup/rollback y evidencia de despliegue. `.github/ISSUE_TEMPLATE/operational_incident.yml`: registro sanitizado de incidentes.

**Registro mínimo por fallo:** fecha/ventana UTC, ambiente, severidad/impacto y usuarios/función afectada (sin PII), historia/tarjeta, SHA y deploy/run CI, revisión de esquema, endpoint o componente, `request_id`/eventos/códigos, pasos seguros de reproducción, resultado esperado/real, mitigación y responsable. Enlaces a evidencia con acceso restringido; nunca DSNs, dumps, cabeceras Authorization, claves, contraseñas, prompts o payloads reales.

| Fallo | Evidencia y seguimiento específico |
| --- | --- |
| Deploy/migración | ID deploy, paso y revisión anterior/objetivo, primer instante de fallo, backup seguro, decisión rollback/forward y comprobación posterior. |
| CI | URL run/job/test/JUnit, commit, si DB se requirió y si hubo omisiones/timeouts; comando/reproducción con datos sintéticos y PR con test de regresión. |
| IoT | Evento/reason, intervalo y frescura/backlog, ID interno pseudonimizado si necesario, canal REST/Kafka, cambio de umbral y resultado esperado; sin API key ni payload crudo. |
| IA | Proveedor/endpoint, código/reason (`timeout`, `invalid_response`, cuota/red), latencia/ventana, impacto/coste potencial y fallback; sin mensajes de usuario ni respuesta cruda del modelo. |
| BD/backup | Clase/código sanitizado, revisión, estado del backup/restore, RPO/RTO, pérdida posible y autorización; no texto de SQL/driver con parámetros. |

Ciclo: **detectar → contener → registrar/enlazar → reproducir → priorizar en tablero → corregir + test → CI/revisión → desplegar/verificar → observar → cerrar**. Cada mejora necesita dueño, prioridad, criterio de aceptación verificable, evidencia y vínculo al incidente/historia. Separar restauración inmediata de la investigación y del trabajo preventivo; no cerrar una tarjeta solo porque `/health` volvió a 200.

## 8. Cierre y evidencia pendiente

Informe ejecutado: [cierre operativo 2026-11-30 UTC](docs/operational-closeout-20261130.md). Incluye comprobaciones públicas reales, 49 pruebas Core seleccionadas, ensayo local sintético de dump/restore y pendientes de producción/tablero. Dictamen: **cierre no aprobado**, sin certificar backups ni RPO/RTO productivos.

Actualización técnica posterior: suite completa **284 passed, sin skips, en 60.09 s**, con PostgreSQL 15 descartable en tmpfs y dos workers; una ejecución previa de 283 casos completó en 74.90 s. `python -B -m pytest --require-database -q --durations=15` es el comando de CI/perfil. Se preservan pruebas de migración/carreras y bcrypt productivo 12; ver [testing](docs/testing.md) para reproducir, opciones de diagnóstico y aislamiento. No extrapolar los tiempos a hardware distinto ni confundirlos con RTO. `/health` ahora hace explícitos entorno, SHA y contingencia Gemini; todavía hay que desplegarlo y validar consola/Neon según sección 2/4.

El repo aporta migraciones, comprobación de esquema, pruebas, CI y plantillas. **No certifica** backups automáticos, permisos externos, PITR, restauración de producción, protección de ramas o despliegues reales. Completar y enlazar evidencia de cada checkbox antes del cierre DevOps.

Verificación local del cambio: `python -B -m pytest tests/test_database_operations.py --require-database -q` prueba bootstrap Alembic desde esquema vacío, segunda ejecución sin pérdida de una fila, detección de columna faltante aun con head marcado, chequeo de solo lectura sin crear tablas y salida de error sanitizada. Las pruebas usan esquemas temporales; no se respaldó/restauró ni migró la base habitual/producción.

Resultado realizado: **20 passed** con `tests/test_database_operations.py tests/test_space_tenancy.py --require-database` (incluye regresión de migraciones/tenancy existentes); YAML de workflow/formulario, compilación Python y `git diff --check` correctos. No equivale a un ensayo de `pg_restore` ni a un despliegue real.
