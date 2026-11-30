# Cierre operativo · evidencia y pendientes

**Dictamen: NO APROBADO para cierre final.** Disponibilidad pública y ensayo integrado correctos; faltan controles de producción, recuperación representativa y aceptación del responsable. Actualización técnica posterior: suite completa optimizada y contrato de health/entorno/Gemini verificados localmente; ver sección 7. No modifica retroactivamente las observaciones de producción.

Fecha de las mediciones: **2026-11-30 UTC** (29 de noviembre por la noche en la zona local). Ventana de comprobaciones públicas: 02:13–02:23 UTC; ensayo de restauración: 02:20:19–02:20:32 UTC. Son observaciones puntuales, no un SLA ni un periodo de observación de larga duración.

## 1. Alcance y seguridad

- Se inspeccionaron DEVOPS Core/UI, scripts, CI/smoke, migraciones, configuración por nombres, plantillas PR/incidente y estado Git antes de ejecutar verificaciones.
- Producción: solo peticiones HTTP públicas de lectura y preflight CORS. No se crearon usuarios, movimientos ni inventario real; no se invocó IA facturable ni se ejecutaron migraciones/restauraciones productivas.
- Configuración local: DB por componentes, destino loopback, TLS local desactivado; sin `TEST_DATABASE_URL` inicial. No se reutilizaron credenciales compartidas anteriormente en conversación.
- No hay sesión autenticada de Render/Netlify/Neon, cliente `gh`, URL de tablero ni usuarios sintéticos productivos autorizados. Se consultó la API **pública** de GitHub. Estos límites no se sustituyen con mocks.
- `pg_dump`, `pg_restore` y `psql` no están en el PATH de Windows; el ensayo utilizó las herramientas del contenedor local PostgreSQL 15, sin arrancar la aplicación ni sus seeds.

## 2. Versiones y entrega — observación histórica 2026-11-30, 02:13–02:23 UTC

| Proyecto | HEAD local en `develop` | `develop` remoto consultado | `main` remoto consultado |
| --- | --- | --- | --- |
| Core | `d3ee7e9e9ef66c8d7b34d04c1943630ba1181ca9` | `cefcb9b3165e18f927cb97be85ed966a7d551d29` | `612655bde5b82500000ea4494a8c9c22929b99ac` |
| UI | `76a3900300ae42d35edef68965d9fcc4cbfdb71f` | `40ec4482829397b4f1eb96c169b9b38be4baee76` | `82c24f3d81db33927d7617add8c97ce6a9d78f8d` |

En esa observación, `git ls-remote --heads origin main develop` confirmó los remotos; Core tenía 3 commits locales de avance y UI 2 respecto de sus `origin/develop`. No se hizo push, merge ni deploy durante aquella comprobación. **No describe el estado Git actual**: la nueva revisión del 2026-11-30 parte de Core `65dd4ac` y UI `6fd503e`, ambos inicialmente limpios y alineados con su origin/develop local (sin fetch nuevo); los ajustes posteriores requieren nuevos commits/PR.

Evidencia CI pública existente, **de SHAs anteriores**, no de los HEAD locales:

- Core `main`: [run 46148734207](https://github.com/WineSoftTeam/vinevault-core/actions/runs/46148734207), success.
- Core `develop`: [run 46148707875](https://github.com/WineSoftTeam/vinevault-core/actions/runs/46148707875), success.
- UI `main`: [run 46151904668](https://github.com/WineSoftTeam/vinevault-ui/actions/runs/46151904668), success.
- UI `develop`: [run 46151884590](https://github.com/WineSoftTeam/vinevault-ui/actions/runs/46151884590), success.

**SHA/ID de deploy real de Render y Netlify: pendientes.** La versión pública `2.0.0` y el nombre del bundle no demuestran qué commit se desplegó.

## 3. Comprobaciones en vivo — históricas, 2026-11-30, 02:13–02:23 UTC

Destinos observados: `https://vinevault-core.onrender.com` y `https://vinevaultui.netlify.app`.

| Comprobación | Resultado observado | Qué no demuestra |
| --- | --- | --- |
| Core `/health` | 200, `status=ok`, `checks.database=ok`; primera solicitud 41 904 ms (02:14:31 UTC); segunda 200 en 708 ms (02:22:48 UTC) | No certifica Alembic, constraints, recuperación ni SLA; causa de la latencia inicial no confirmada |
| Core `/` | 200; `service=vinevault-core`, `version=2.0.0`, **`environment=development`** | No permite acreditar configuración productiva ni SHA |
| Configuración IA en health | `deepseek_configured=true`, `gemini_configured=false` | Presencia no implica clave válida/cuota/respuesta; análisis Gemini no se acepta como operativo |
| Core `/openapi.json` | 200; presentes health, login, analítica de inventario, histórico ambiental, CSV y chat | No se ejercieron operaciones autenticadas reales |
| Analítica sin sesión, UUID sintético | 401 esperado | No acredita aislamiento tenant autenticado en producción |
| CORS | GET health y OPTIONS de analítica con Origin Netlify: origen permitido exacto; preflight 200 | No reemplaza una sesión real en el navegador |
| Smoke Core (`scripts/smoke_check.py`, timeout 60 s) | Backend y frontend 200; salida 0 | Smoke HTTP público, no flujo de negocio |
| Smoke UI (`npm run smoke`) | `/`, `/analytics` y entrada JS válidos; salida 0 | No ejecuta Angular en navegador ni autentica |
| Bundle Netlify | `main-S3SGUIBR.js`; contiene origen HTTPS esperado de Core, sin coincidencia `apiBaseUrl: http://localhost` en el patrón inspeccionado | No es un análisis completo de secretos ni prueba e2e de consumo |
| Correlación | No se recibió `X-Request-ID` en las respuestas Core inspeccionadas | No se certificó despliegue del refuerzo local de observabilidad |

El primer health lento es compatible con un servicio suspendido/arranque en frío, pero no hay logs del proveedor para confirmarlo. El timeout habitual de 15 s podría fallar en esa condición; acordar disponibilidad/plan y política de observación, no ocultar el hallazgo con una afirmación de SLA.

### Esquema

Ejecutado en **DB local habitual, solo lectura**:

```text
python -B -m scripts.check_database
status=ok; expected=current=20261128_environment_analytics
missing_tables=[]; missing_columns={}; exit=0
```

Producción: conexión viva comprobada por health, pero **check_database NO ejecutado** porque no hay conexión productiva segura disponible. El responsable debe ejecutar el checker desde el checkout aprobado con variables de producción cargadas por un canal seguro y adjuntar solo el JSON sanitizado y salida. No copiar el DSN al tablero; no usar `stamp head` ni aplicar migraciones como sustituto de una inspección.

## 4. Flujos integrados ejecutados — históricos, 2026-11-30 UTC

Comando selectivo sobre PostgreSQL real local, con `TEST_DATABASE_URL` loopback explícita y esquemas temporales por test:

```text
python -B -m pytest tests/integration tests/test_analytics.py tests/test_database_operations.py --require-database -q --tb=no
49 passed, 3 warnings in 98.80s; exit=0
```

| Flujo | Evidencia integrada | Estado en vivo autenticado |
| --- | --- | --- |
| Auth/tenancy | Registro/login JWT reales, otro tenant rechazado, contexto espacio/cava, rutas sin sesión | Pendiente de cuenta/ámbito sintético autorizado |
| Inventario/descorche | Crear/editar/listar/borrar, salida 5→3 botellas; exceso 409, cantidad cero 422, sin movimientos extra | Pendiente; no se tocó inventario real |
| Analítica/CSV | 2 referencias vs 12 botellas, valoración parcial, estancamiento, CSV parseable y aislamiento | Pendiente de sesión productiva; rutas sí existen |
| Ambiental | Umbrales, cruces e incidentes, deadband, heartbeat estrictamente después de 6 h, snapshot fresco y límites desconocidos; reasignación sin fuga | Kafka/Edge/dispositivo físico y frescura real pendientes |
| Asistente | CHAT/SOMMELIER con adaptador DeepSeek y HTTP simulado; respuesta válida, vacío, timeout, red, JSON inválido, cuota/upstream y permisos | DeepSeek vivo pendiente de autorización de coste; Gemini no configurado |
| Esquema/migraciones | Bootstrap en esquema vacío, repetición sin pérdida y detección de drift | Esquema de producción pendiente |

La suite Core completa también se intentó y superó el timeout local de **240 s**, sin informe final completo. No se declara aprobada. Al terminar no quedaron procesos pytest observados; queda repetir la suite completa en CI del SHA nuevo con su timeout y evidencia.

Inspección posterior de la DB local: existen **5 esquemas con prefijo `test_`**. No se tomó inventario previo que permita atribuirlos a esta ejecución frente a ensayos anteriores; no se eliminaron esquemas desconocidos. Revisar sus propietarios/origen con el responsable antes de limpiarlos. Esto es independiente de las dos bases `vv_closeout_` del ensayo, cuya eliminación sí se verificó.

UI: `npm run test:config` pasó **7 tests** y `npm run test:ci` pasó **683 tests en 71 archivos** en el workspace local (Vitest 4.1.12 observado). No se reinstaló el lockfile ni se recompiló producción en este cierre; la instalación limpia/build previa está documentada en `vinevault-ui/DEVOPS.md`. Ejecutar CI del SHA nuevo para acreditar versiones bloqueadas. Las pruebas UI son jsdom/mocks, no navegación e2e de producción.

## 5. Ensayo real de herramientas, datos sintéticos — histórico, 2026-11-30 UTC

Ensayo **local**, no un dump de Neon ni de la DB habitual. Se crearon dos bases nuevas con prefijo único `vv_closeout_`, en el contenedor local existente PostgreSQL 15. Se aplicó Alembic a la fuente descartable, sin lifespan, y se añadió una tabla de prueba con 2 filas y existencias 5/7. El destino empezó vacío.

1. `pg_dump --format=custom --no-owner --no-acl --file=<ruta-temporal-del-contenedor>` sobre la fuente nueva.
2. Archivo no vacío, `pg_restore --list` correcto, tamaño y SHA-256 calculados.
3. `pg_restore --no-owner --no-acl --exit-on-error --single-transaction` al destino nuevo.
4. Comparación de la sonda: **2 referencias/12 botellas antes y después**. Checker del destino: revisión `20261128_environment_analytics`, sin tablas/columnas faltantes, salida 0.
5. Ambas bases descartables eliminadas y archivo temporal eliminado. Verificación posterior: **0 bases `vv_closeout_%`** y ningún dump del ensayo en `/tmp`. No se borró la base habitual ni un contenedor/volumen existente.

| Medida | Observado |
| --- | --- |
| Herramienta | PostgreSQL `pg_dump` 15.18 |
| Inicio ensayo UTC | 2026-11-30T02:20:19.407153Z |
| Inicio snapshot/dump UTC | 2026-11-30T02:20:22.751266Z |
| Duración dump | 0.266 s |
| Tamaño archivo sintético | 56 030 bytes |
| SHA-256 sintético | `8730035e80c56317fa3d7d23d0b7d4eb0204f52319949902b10f91564985ea5e` |
| Restauración sola | **0.875 s** |
| Restauración + validación técnica | **2.266 s** |
| Fin ensayo/limpieza UTC | 2026-11-30T02:20:32.393612Z |

### RPO / RTO y política real

- **RPO de producción: desconocido/no aprobado.** Proveedor declarado previamente: Neon; proyecto, plan, retención, último backup terminado y ventana PITR no se han confirmado en consola. No se puede deducir la política del `/health`.
- La sonda recuperó todos los datos sintéticos del corte (0 filas perdidas), sin escritores posteriores; esto no mide una ventana temporal de pérdida productiva.
- **RTO de producción: no medido y no estimable con esta muestra.** Los 2.266 s son tiempo técnico sobre 56 KB y no incluyen detección, aprovisionamiento remoto, descarga, corte de escritores, switch de conexión, arranque, conciliación IoT o aceptación funcional.
- Objetivos RPO/RTO del equipo: **pendientes de aprobación por el responsable de datos/producto**. No convertir el resultado local en compromiso de recuperación.
- Referencia para estimar RPO: antigüedad del último punto realmente recuperable respecto al incidente. Con dumps cada 24 h exitosos, sería hasta 24 h solo bajo esas condiciones; fallos de backup aumentan la ventana. **No hay evidencia de que exista ese cron ni esa frecuencia aquí.**
- Procedimiento seguro `pg_dump`/restauración y variables libpq: sección 4 de `DEVOPS.md`. Antes del cierre, ensayar un respaldo representativo autorizado en destino aislado del proveedor, registrar volumen, duración de todas las fases y conciliación de datos, sin modificar producción.

No se encontraron `.sql`, `.dump`, `.backup` ni archivos SQL comprimidos fuera de dependencias/cachés en los dos repositorios inspeccionados, ni respaldos/credenciales con esos patrones en `git ls-files`. Es una inspección del árbol actual, no una auditoría completa del historial Git. Se reforzaron reglas de ignore; no sustituyen cifrado ni control de acceso.

## 6. Gobernanza y tablero: condiciones de aceptación

En la consulta histórica del **2026-11-30, 02:13–02:23 UTC**, la API pública `GET /repos/WineSoftTeam/<repo>/branches` devolvió **`protected=false` para `main` y `develop` en ambos repositorios**. Falta revisión administrativa actual de rulesets y configuración de deploys. No se cambió ninguna regla externa.

- [ ] Publicar los commits locales mediante el flujo PR autorizado; CI de ambos SHA objetivo verde y aprobado, sin sustituirlo por runs antiguos.
- [ ] Reglas para ramas principales: PR, revisiones, checks Core/UI requeridos, permisos mínimos y prevención de force-push/bypass según política.
- [ ] Render/Netlify: rama y SHA efectivos, deploy IDs, gates/aprobaciones y comportamiento de auto-deploy acreditados por el administrador.
- [ ] Corregir `ENVIRONMENT=production` y verificar secreto JWT fuerte por canal seguro **antes** de activar validación estricta. No cambiarlo a ciegas: podría impedir arranque si el secreto aún es placeholder.
- [ ] Confirmar TLS real/configuración Render/Neon y checker productivo de solo lectura. Confirmar rotación de credenciales expuestas anteriormente, sin registrar valores.
- [ ] Registrar backups/retención/PITR y ensayo representativo, RPO/RTO acordados y responsables.
- [ ] Ejecutar pruebas autenticadas con dos usuarios de distinto tenant y datos sintéticos autorizados, y consumo real desde navegador Netlify.
- [ ] Probar IA real solo con aprobación de coste; configurar Gemini o aceptar explícitamente su exclusión funcional.
- [ ] Acordar ventana de observación, monitorización/alertas y aceptación de latencia inicial; verificar request IDs tras desplegar observabilidad.
- [ ] Adjuntar tarjeta real, PR, CI, deploys, evidencia sanitizada y aprobación de producto/operación.

### Seguimientos listos para transcribir al tablero

No se proporcionó tablero/credenciales ni se crearon issues externas. **URL de tarjeta y responsable: pendientes en todas las filas.** Las siguientes referencias son títulos de seguimiento, no IDs inventados de tickets. Prioridades propuestas, sujetas a aceptación del equipo.

| Prioridad | Título / hallazgo | Criterio de cierre |
| --- | --- | --- |
| P1 | Configuración productiva Render | `/` informa production; secreto fuerte/TLS acreditados; esquema productivo conforme |
| P1 | Promoción y gobernanza pendientes | PR + CI de SHA objetivo, reglas de ramas y evidencia de deploy aprobadas |
| P1 | Recuperación de datos no certificada | Política real, último backup, retención, restore representativo y RPO/RTO aceptados |
| P1 | Credenciales compartidas anteriormente | Responsable confirma revocación/rotación de DB/IA/JWT sin publicar secretos |
| P2 | Validación funcional en vivo pendiente | Prueba sintética autenticada/aislamiento y navegador real, evidencia y aceptación |
| P2 | Gemini ausente | Contrato de contingencia implementado/probado localmente (sección 7); falta deploy y configuración/verificación autorizadas, o exclusión explícita aceptada |
| P2 | Latencia inicial y correlación | Investigar 41.9 s y ausencia de request ID; desplegar observabilidad y definir alertas/expectativas |
| P2 | Auditoría dependencias UI | Revisar hallazgos previos del lockfile, corregir o aceptar riesgo formalmente; no auto-fix forzado |
| P2 | Suite completa Core excedió tiempo local | Resuelto localmente: 284 passed en 60.09 s (sección 7); falta CI completo del SHA promovido y enlace al reporte |
| P3 | Esquemas temporales locales por revisar | Atribuir los 5 esquemas `test_` y limpiar solo los descartables autorizados; no borrar por patrón sin revisión |

Usar `.github/ISSUE_TEMPLATE/operational_incident.yml` y `.github/pull_request_template.md`. Cada tarjeta debe enlazar este informe y su evidencia, asignar dueño/fecha y decisión. No adjuntar tokens, DSNs, dumps, prompts ni respuestas IA reales.

**Decisión final pendiente:** aprobación de release/operaciones y del responsable de datos. La disponibilidad actual y las pruebas locales no bastan para cerrar esos puntos.

## 7. Actualización técnica histórica — 2026-11-30 UTC: rendimiento y contrato operativo

### Perfil y resultado completo, sin omisiones

Se intentó la referencia original con `pytest --require-database -q --durations=15`, contra PostgreSQL local persistente: **timeout a 600.02 s**, sin resumen completo. No se inventa un tiempo final ni un top 15 de esa ejecución. Un perfil focalizado de exportación permitió aislar el coste de asyncio debug: **8 passed en 19.57 s** antes de hacerlo optativo, **8 passed en 6.60 s** después, con la misma DB descartable.

Cambios finales:

- Un esquema UUID por proceso/worker para casos API, vaciado y con secuencias reiniciadas antes de cada caso. Commits, constraints, sesiones independientes y bloqueos siguen siendo reales.
- Pruebas DDL/migraciones conservan esquemas nuevos y la cadena completa. No se sustituyeron por mocks ni se eliminaron tests.
- Engine/caché de SQL reutilizado, cerrando pools en el loop de cada caso; no conexiones asyncpg entre loops distintos. Se descartó la alternativa de NullPool puro por su coste de reconexión por request.
- Bcrypt real de coste 4 solo en fixtures pytest; coste 12 de producción intacto, probado en intérprete independiente. Asyncio debug optativo, manteniendo loops/contextos separados.
- Dos procesos xdist (`--dist=loadfile`), sin tests simultáneos dentro del mismo worker. PostgreSQL 15 en tmpfs solo para CI/desarrollo descartable; sin cambiar durabilidad/configuración de la DB habitual ni producción.

Comando final (tras levantar `docker-compose-ci.yml` y configurar su URL local ficticia según `docs/testing.md`):

```text
python -B -m pytest --require-database -q --durations=15 --tb=short --junitxml=test-results/pytest-performance.xml
284 passed, 6 warnings in 60.09s; exit=0; skipped=0
```

Windows, Python 3.11.9, pytest 8.3.5, xdist 3.8.0, PostgreSQL 15 descartable, 2 workers. Las 6 advertencias son las 3 deprecaciones Pydantic existentes repetidas por proceso. La ejecución anterior, con 283 casos antes de añadir la comprobación del bcrypt productivo, completó en **74.90 s**; variantes secuenciales optimizadas completaron en 82.69/87.31 s. Los resultados varían por CPU/I/O/carga: el objetivo <90 s se cumplió localmente con margen en la configuración final, no se promete para cualquier máquina. La referencia persistente y la ejecución final tmpfs no son un benchmark de fixtures a igualdad de almacenamiento.

Top 15 de la ejecución final, tiempos por caso (no sumar como wall time al haber dos workers):

| s | Caso |
| --- | --- |
| 4.58 | `WineAutocompleteTests::test_autocomplete_inherits_configured_model_without_override` (primera carga SDK/configuración; sin llamada real) |
| 2.09 | `WineItemMigrationTests::test_upgrade_preserves_legacy_inventory_name_and_stock` |
| 1.88 | `SpaceMigrationTests::test_fresh_database_can_be_initialized_through_alembic` |
| 1.76 | `PlanEnforcementTests::test_both_free_plans_deny_paid_features_then_immediately_allow_after_activation` |
| 1.68 | `SubscriptionAPITests::test_migration_preserves_accounts_spaces_and_inventory` |
| 1.57 | `SpaceMigrationTests::test_legacy_upgrade_preserves_data_and_backfills_owner_memberships` |
| 1.46 | `ResourceQuotaTests::test_business_counts_each_item_including_zero_stock_and_repeated_names` |
| 1.34 | `AnalyticsAPITests::test_migration_preserves_legacy_points_without_inventing_thresholds` |
| 1.28 | `WineItemMigrationTests::test_simplified_tasting_migration_preserves_legacy_metrics_and_allows_nulls` |
| 1.27 | `AnalyticsAPITests::test_assistant_receives_exact_analytics_environment_and_strict_prompt` |
| 1.21 | `AssistantTenantTests::test_empty_scope_validation_and_controlled_provider_http_error` |
| 1.17 | `DatabaseMigrationOperationsTests::test_full_upgrade_is_repeatable_and_check_detects_drift` |
| 1.13 | `AnalyticsAPITests::test_cellar_move_keeps_historical_scope_and_requires_a_new_current_reading` |
| 1.09 | `ProfileAPITests::test_migration_adds_preferred_language_with_default_and_constraint` |
| 1.08 | `ResourceQuotaTests::test_migration_preserves_data_and_normalizes_legacy_paid_plan` |

JUnit local en `test-results/pytest-performance.xml` (ignorado); CI también genera/publica JUnit y duraciones. No se publica como evidencia una clave o una URL DB. `-n 0 --fresh-api-schema` permite comprobar el modo original de aislamiento, sin ejecutar tests sobre producción.

Verificación adicional de ese modo: **10 passed en 7.96 s** con selección explícita de pruebas de aislamiento, coste bcrypt, migraciones y concurrencia de cuotas (`-n 0 --fresh-api-schema`; 14 casos no seleccionados por el filtro). Es un complemento diagnóstico, no un sustituto de los 284 casos completos.

### Health, producción e IA

Pruebas incluidas en los 284 casos verifican precedencia de variables de proceso sobre `.env`, normalización de `Production`/espacios, rechazo de entorno mal escrito y secreto JWT inseguro; health con DB sana/fallida, entorno production, SHA válido y Gemini configurado/no configurado/deshabilitado. La clave no aparece en respuestas. Los clientes Gemini respetan deshabilitación aun con clave presente, sin construir el SDK.

Ejemplo **del contrato esperado**, no una nueva observación en Render:

```json
{
  "status": "ok",
  "environment": "production",
  "revision": "<SHA completo del deploy o null fuera de Render>",
  "checks": {
    "database": "ok",
    "ai": {
      "gemini_configured": false,
      "gemini": {
        "enabled": true,
        "status": "not_configured",
        "mode": "contingency",
        "provider_checked": false
      }
    }
  }
}
```

La guía exacta de operación está ahora en `DEVOPS.md`: **sección 2, Render: entorno, Gemini y SHA tras el push**, y **sección 4, Neon: completar evidencia PITR/RPO sin restaurar producción**. Incluye la ficha de proyecto/rama/base/plan/history window/puntos recuperables, objetivos aprobados, ensayos y diferencia entre retención y RPO.

Para cerrar esas filas, el responsable debe cargar `ENVIRONMENT=production` y secreto fuerte en Render; elegir Gemini habilitado con clave/modelo válidos o exclusión deliberada; desplegar el SHA aprobado; comparar `/health.revision` con el SHA/ID de Render y CI; completar la ficha Neon y adjuntar aceptación. **No se hizo push/deploy, no se configuró Neon ni se certificó un proveedor IA real en este cambio.** Backups/RPO/RTO productivos y aceptación siguen pendientes.

## 8. Subsanación local de auditoría — 2026-11-30 UTC

Nueva validación local de la tarde UTC (Angular build terminado a **17:29:57 UTC**). Los apartados 2–7 son evidencia histórica con sus fechas, no resultados de este candidato. Se partió de Core `65dd4ac` y UI `6fd503e`; estos ajustes son un **árbol candidato sin commit nuevo**, no un SHA desplegado ni un CI remoto acreditado.

### Cambios locales

- JWT Angular limitado a origen exacto/configuración API y rutas internas `/api/v1`; rechaza terceros, esquemas/puertos distintos, credenciales y URLs ambiguas. IAM se compara por pathname, no substring del query. Se añadieron 20 regresiones.
- `/` sigue siendo metadatos (service/version/environment/enlaces), **sin DB ni revision**. `/health` conserva status/environment/version/revision/DB/configuración IA; revision es RENDER_GIT_COMMIT de 40 hex o null. IA sigue con provider_checked=false, sin llamada real.
- Smoke Core valida JSON saludable/DB y admite `--expected-environment`, `--expected-revision` o EXPECTED_ENVIRONMENT/EXPECTED_REVISION; falla ante diferencias o SHA ausente. Workflow manual ofrece esos inputs. Sin expectativas no certifica identidad de release.
- Checker directo `python scripts/check_database.py` resuelve imports/migraciones desde checkout, equivalente al módulo. No depende de contener scripts dentro de la imagen API. No se alteraron migraciones ni se inició lifespan.
- Jobs de seguridad independientes en ambos CI: guard de archivos sensibles/firmas y auditoría de dependencias bloqueante, reportes JSON; pruebas reportan JUnit y siguen siendo obligatorias aunque seguridad falle. Reglas de ramas requeridas siguen pendientes de configuración externa.
- Plantillas PR Core/UI exigen tarjeta o justificación concreta de mantenimiento interno, con SHA/CI/deploy y aprobación. Porcentaje de cobertura no instrumentado/acordado: no se inventa un umbral; política funcional y gates explícitos en ambos DEVOPS.md.

### Resultados del árbol actualizado

| Comprobación local | Resultado real |
| --- | --- |
| Pytest completo, DB obligatoria, 2 workers, PostgreSQL 15 tmpfs | **308 passed, 0 skipped, 6 warnings, 59.06 s**; wall del comando **60.314 s**, exit 0; JUnit `test-results/candidate-pytest.xml` |
| Checker directo y módulo, contra DB descartable migrada | Ambos exit 0; revisión `20261128_environment_analytics`, sin tablas/columnas requeridas faltantes |
| `npm ci` | Instalación limpia correcta, 486 paquetes añadidos; 42 avisos totales de auditoría, no equivalentes a producción |
| `npm run test:config` | **7 passed**, 0 fallos/omitidos; duración Node **211.9284 ms**, wall npm **1.156 s** |
| `npm run i18n:check` | Correcto, **60 templates / 1111 keys**; wall **1.678 s** |
| `npm run test:ci -- --reporters=junit --output-file=test-results/angular.xml` | **703 passed / 72 archivos**, 0 fallos/errores/omitidos; wall npm **55.928 s** (incluye compilación) |
| `npm run build`, API_BASE_URL pública HTTPS | Exit 0; compilador **26.416 s**, wall npm **31.695 s**; advertencia de initial budget: **1.51 MB**, excede aviso de 1.50 MB por **11.17 kB**; no se relajaron budgets |
| Guard de secretos/archivos, Core y UI | **0 hallazgos** en el árbol actual; no certifica historial ni credenciales arbitrarias |
| `pip-audit -r requirements.txt` | **Exit 1**, 19 vulnerabilidades en 5 paquetes; bloqueo real del nuevo gate |
| `npm audit --package-lock-only --omit=dev --audit-level=high` | **Exit 1**, 7 vulnerabilidades productivas: 4 altas / 3 moderadas; bloqueo real del nuevo gate |

Entorno: Windows, Python 3.11.9, Node 24.17.0/npm 11.13.0 locales; CI/Netlify seleccionan Node 22. Vitest JUnit suma tiempos de suites paralelas: ese agregado **no** es wall time. Reportes/logs locales en test-results ignorado, no contienen dumps ni credenciales. Los totales de suites completas incluyen casos existentes fuera del alcance de esta corrección; no se atribuyen todos a funcionalidades no-IoT.

**Estado de entrega:** cambios funcionales verificados y preparados para revisión/commit, **no candidato con CI de seguridad verde**. No se añadieron excepciones a vulnerabilidades ni actualizaciones mayores no revisadas de framework/JWT; resolver deuda y repetir ambos gates antes del merge/release. No se hizo commit, push ni deploy por el asistente.

### Datos a rellenar después del push — no inventar ni reutilizar runs anteriores

| Destino | Campos pendientes y aceptación |
| --- | --- |
| GitHub Core/UI | **PENDIENTE TRAS PUSH:** SHA completo de cada commit/merge, URL PR/tarjeta, runs test/security, artefactos, resolución de vulnerabilidades, aprobación y reglas requeridas |
| Render | **PENDIENTE TRAS DEPLOY:** SHA/ID/hora UTC, environment=production, health JSON sanitizado y smoke con expectativas, DB/TLS y decisión Gemini |
| Netlify | **PENDIENTE TRAS DEPLOY:** SHA/ID/hora UTC, contexto/rama, API_BASE_URL pública, smoke SPA/JS y flujo autenticado autorizado |
| Neon | **PENDIENTE EXTERNO:** proyecto/rama/base autorizados, plan/history window, último punto recuperable, backup/restore representativo y RPO/RTO aprobados |
| Tablero | **PENDIENTE:** tarjeta real o justificación de mantenimiento, responsable, fechas y aceptación funcional/operativa |

No se revalidaron endpoints públicos ni consolas en esta subsanación. Continúa **NO APROBADO para cierre operativo productivo**.

## 9. Corrección controlada de dependencias — 2026-11-30 UTC

Esta sección actualiza el estado de dependencias de la sección 8, sin sustituir sus mediciones históricas. Se inspeccionaron workflows y JSON locales generados con los mismos comandos que CI; **no se descargaron artefactos de un run remoto autenticado**. Core usa requirements.txt/requirements-dev.txt, sin pyproject ni lockfile Python; UI usa package.json/package-lock.json v3. No se alteraron los gates ni se agregaron ignores/excepciones.

### Diagnóstico Core: los 19 registros iniciales

`pip-audit` no incluye severidad en este JSON: se complementó con [OSV](https://api.osv.dev/v1/vulns/PYSEC-2026-2270) y advisories públicos GitHub consultados el 2026-11-30 UTC. Severidades de la tabla son **etiquetas GHSA** cuando existen (media = medium); PYSEC-2025-185 usa CVSS 3.1 OSV, 5.3/media. En PYSEC-2024-232, GitHub etiqueta crítico aunque publica CVSS 7.4; se conserva la discrepancia, no se recalifica silenciosamente. Los 19 son registros del auditor: algunos aliases/CVE se solapan, no necesariamente 19 causas independientes.

| Paquete inicial / relación | Registro PYSEC (CVE) | Severidad | Versión corregida según reporte / decisión |
| --- | --- | --- | --- |
| python-dotenv 1.0.0 / directa | 2026-2270 (2026-28684) | Media | 1.2.2; actualizado a 1.2.2 |
| python-jose 3.3.0 / directa | 2024-232 (2024-33663; aliases también solapan 2026-85394) | Crítica GHSA / CVSS 7.4 | 3.4.0; actualizado a 3.5.0 |
| python-jose / directa | 2024-233 (2024-33664) | Media | 3.4.0; actualizado a 3.5.0 |
| python-jose / directa | 2025-185 (2024-29370) | Media | fix_versions vacío, rango OSV termina en 3.3.0; 3.5.0 ya no figura afectada por este registro |
| python-jose / directa | 2026-4298 (2026-85394) | Crítica | Sin fix publicado, afecta hasta 3.5.0; **permanece** |
| python-multipart 0.0.20 / directa | 2026-1852 (2026-24486) | Alta | 0.0.22; actualizado a 0.0.34 |
| python-multipart / directa | 2026-3038 (2026-40347) | Media | 0.0.26; actualizado a 0.0.34 |
| python-multipart / directa | 2026-3037 (2026-53538) | Baja | 0.0.30; actualizado a 0.0.34 |
| python-multipart / directa | 2026-3036 (2026-53539) | Alta | 0.0.30; actualizado a 0.0.34 |
| python-multipart / directa | 2026-3040 (2026-53540) | Baja | 0.0.31; actualizado a 0.0.34 |
| python-multipart / directa | 2026-3039 (2026-42561) | Alta | 0.0.27; actualizado a 0.0.34 |
| starlette 0.41.3 / transitiva de FastAPI 0.115.6 | 2026-161 (2026-48710) | Media | 1.0.1; **pendiente** |
| starlette / transitiva | 2026-249 (2026-54283) | Alta | 1.3.1; **pendiente** |
| starlette / transitiva | 2026-248 (2026-54282) | Baja | 1.3.0; **pendiente** |
| starlette / transitiva | 2026-1942 (2025-62727) | Alta | 0.49.1; **pendiente** |
| starlette / transitiva | 2026-1941 (2025-54121) | Media | 0.47.2; **pendiente** |
| starlette / transitiva | 2026-2281 (2026-48818) | Alta | 1.1.0; **pendiente** |
| starlette / transitiva | 2026-2280 (2026-48817) | Media | 1.1.0; **pendiente** |
| ecdsa 0.19.2 / transitiva de python-jose, incluso con extra cryptography | 2026-1325 (2024-23342) | Alta | Sin fix previsto por upstream; **permanece** |

Fuentes GHSA (identificadores estables, consultables en `https://github.com/advisories/<ID>`): dotenv `GHSA-mf9w-mj56-hr94`; jose `GHSA-6c5p-j8vq-pqhj`, `GHSA-cjwg-qfpm-7377`, `GHSA-3qf3-8w2g-rqmx`; multipart `GHSA-wp53-j4wj-2cfg`, `GHSA-mj87-hwqh-73pj`, `GHSA-6jv3-5f52-599m`, `GHSA-5rvq-cxj2-64vf`, `GHSA-v9pg-7xvm-68hf`, `GHSA-pp6c-gr5w-3c5g`; Starlette `GHSA-86qp-5c8j-p5mr`, `GHSA-82w8-qh3p-5jfq`, `GHSA-jp82-jpqv-5vv3`, `GHSA-7f5h-v6xp-fcq8`, `GHSA-2c2j-9gv5-cj73`, `GHSA-wqp7-x3pw-xc5r`, `GHSA-x746-7m8f-x49c`; ecdsa `GHSA-wj6h-64fc-37mp`.

### UI productiva: 7 paquetes, de ellos 4 clasificados altos

Los siete son **dependencias directas declaradas**, inicialmente 21.2.18. `via` muestra también propagación entre paquetes Angular: los 4 paquetes altos **no equivalen a cuatro CVE distintos**.

| Paquete | Severidad inicial npm | Hallazgo / fix mínimo conocido | Instalado tras ajuste |
| --- | --- | --- | --- |
| @angular/common | Alta | TransferCache ambiguity `GHSA-jhpw-976m-542j`, 21.2.19; bypass disclosure `GHSA-p297-fm68-3q8c`, 21.2.20 | 21.2.26 |
| @angular/compiler | Alta | i18n XSS `GHSA-jj27-h5hq-8x99`, 21.2.19; host-binding sanitization `GHSA-hh8m-fm6v-7cvg`, 21.2.20 | 21.2.26 |
| @angular/core | Alta | Mismos advisories XSS/sanitización y propagación desde compiler; 21.2.20 cubre ambos | 21.2.26 |
| @angular/router | Alta | SSR DoS: numeric matrix `GHSA-ff3f-86qr-9cv3`, 21.2.24; empty outlet `GHSA-62vg-58rm-qff7` y RouterLink query retention `GHSA-57xq-rjx2-v5xh`, 21.2.25; propagación common/core | 21.2.26 |
| @angular/animations | Moderada | Propagada desde core; sin advisory independiente en via | 21.2.26 |
| @angular/forms | Moderada | Propagada desde common/core/platform-browser | 21.2.26 |
| @angular/platform-browser | Moderada | Propagada desde animations/common/core | 21.2.26 |

Cambios de manifiesto limitan framework/compiler a `~21.2.26` y CLI/build a la misma línea 21.2, sin salto Angular 22. Lockfile generado por npm resuelve CLI/build **21.2.31**, compiler-cli/framework **21.2.26**; CDK/Material permanecen **21.2.14**. npm rechazó el lock incremental por peers antiguos; se resolvió en copia temporal del manifiesto sin lock antiguo, **sin --force, --legacy-peer-deps ni audit fix**. Se revisó el diff y se instaló con npm ci. Al resolver, se refrescaron otras dependencias dentro de rangos ya declarados (p. ej. marked 18.0.5→18.4.0, onesignal-ngx 2.4.3→2.4.4, material 1.0.3→1.0.4, Vitest 4.1.9→4.1.12, Tailwind 4.3.1→4.3.5); no se atribuye todo el lockfile a solo siete paquetes. También hay cambios transitivos del tooling permitidos por sus padres; requieren la validación completa, no solo el audit.

### Pendientes técnicos exactos — no son excepciones aprobadas

| Seguimiento propuesto (sin ID de tarjeta inventado) | Motivo, impacto y criterio de cierre |
| --- | --- |
| **P1: actualizar conjuntamente FastAPI/Starlette** | FastAPI 0.115.6 declara `starlette>=0.40.0,<0.42.0`; ningún fix de los 7 cabe en ese rango. No se fuerza Starlette 1.x con un framework que no la admite. Planificar par compatible que incluya Starlette >=1.3.1, revisar cambios de ASGI/middleware/forms/SSE y probar contratos, carga de archivos, auth/tenant y migraciones en DB aislada. Hay exposición relevante: login usa formularios y Excel usa UploadFile; `space_security.py` usa request.url.path, por lo que el aviso Host/path no se descarta como ajeno. El despliegue Linux y ausencia actual de StaticFiles reducen aplicabilidad de UNC/Windows; tampoco se encontraron FileResponse ni HTTPEndpoint en app, pero eso no elimina los avisos de la dependencia. **Gate sigue bloqueando los siete**. |
| **P1: sustituir o corregir biblioteca JWT** | python-jose 3.5.0 retiene CVE-2026-85394 sin versión corregida. Código actual fija algorithms=[settings.ALGORITHM] y usa secreto compartido con HS256 predeterminado, no selecciona algoritmo desde el token ni llama JWE. Esa configuración reduce la aplicabilidad de confusión DER, pero no se certificó configuración productiva y no es una exención del gate. Evaluar biblioteca mantenida, compatibilidad de tokens access/refresh, exp/sub, firmas inválidas y rechazo de algoritmos; o verificar futura release corregida. |
| **P2 ligado al JWT: retirar ecdsa transitiva** | El extra cryptography no elimina ecdsa de los requisitos de python-jose. Minerva afecta firma/generación ECDSA; no se encontró sign_digest ni operación ECDSA en app y el modo predeterminado es HMAC, pero ALGORITHM es configurable. Upstream no prevé fix: resolver al cambiar proveedor JWT y confirmar árbol limpio, no desinstalar manualmente algo que el resolver requiere. |
| **P2: tooling UI / minimatch** | Audit completo conserva **16 entradas moderadas, cero altas/críticas**, todas en desarrollo: `GHSA-g3hv-75wg-m249`, minimatch >=7,<11.0.1 (DoS por globparts), propagado por glob/cadena de empaquetado/firma de CLI. npm propone **@angular/cli 22.3.0 (major)**; no se fuerza un override minimatch 11 sobre padres que piden 10 ni salto CLI 22 a ciegas. Planificar actualización del tooling con Node/Angular compatibles y repetir npm ci/tests/build. No se distribuye esa cadena en dependencias productivas según audit --omit=dev; sigue siendo riesgo de build/CI. |

Los seguimientos requieren tarjeta real, responsable y fecha objetivo **pendientes de asignar por el equipo**. Ninguna menor aplicabilidad convierte un audit rojo en verde. No se modificó producción ni se hicieron commits/push.

### Revalidación tras las actualizaciones — 2026-11-30 UTC

| Control | Antes | Después / resultado real |
| --- | --- | --- |
| Core `pip-audit -r requirements.txt --format json --output test-results/dependencies.json` | 19 registros / 5 paquetes, exit 1 | **9 registros / 3 paquetes, exit 1**: jose 1, Starlette 7, ecdsa 1. Se corrigieron 10 registros, sin exenciones |
| UI `npm audit --package-lock-only --omit=dev --audit-level=high --json` | 7 paquetes (4 altos/3 moderados), exit 1 | **0 vulnerabilidades, exit 0** |
| UI audit completo, incluyendo desarrollo | Instalación anterior reportaba 42 entradas | **16 moderadas, 0 altas/críticas, exit 1**; no confundirlo con el gate productivo |
| Core instalación `pip install -r requirements-dev.txt` y `pip check` | Versiones antiguas | Actualización correcta y **No broken requirements found**, sin omitir dependencias |
| UI `npm ci` | Lock anterior | Instalación limpia correcta: **490 paquetes añadidos / 497 auditados**, peers válidos; `npm ls --depth=0` exit 0 |
| Core pytest completo con PostgreSQL 15 tmpfs y 2 workers | 308 casos en sección 8 | **311 passed, 0 errores/fallos/skips, 6 warnings, 72.47 s**; wall **73.774 s**, exit 0 |
| Regresiones nuevas Core | No existentes | JWT roundtrip, expiración, firma ajena/algoritmo no configurado; parser form conserva `;role=admin` como dato, sin campo adicional. Incluidas en los 311 |
| Core compilación Python, Alembic y checker directo | — | Exit 0; revisión esperada/current **20261128_environment_analytics**, sin tablas/columnas requeridas faltantes; solo DB descartable, sin lifespan |
| UI scripts | 7 casos | **7 passed**, 0 omitidos/fallos; Node **167.486 ms**, wall npm **0.960 s** |
| UI i18n | — | **60 templates / 1111 keys**, exit 0; wall **1.586 s** |
| Angular headless + JUnit | 703 casos | **703 passed / 72 archivos**, 0 errores/fallos/skips; wall npm **51.122 s**, exit 0 |
| UI build productivo con API_BASE_URL HTTPS | Aviso initial 1.51 MB | Exit 0; compilador **29.696 s**, wall npm **34.503 s**; initial **1.53 MB**, aviso de **29.27 kB** sobre 1.50 MB. Budgets sin relajar |
| Guards básicos Core/UI | 0 hallazgos | **0 hallazgos**, exit 0; no certifican historial ni secretos arbitrarios |
| Core Docker build Linux | — | `docker build -t vinevault-core:dependency-audit-20261130 .`: **exit 0, 88.136 s**; imagen `sha256:467ef83394e5fd7c1a0ef23459fd8cb76cc85c0cbcb527210fc319e02d8ff972`. `docker run --rm --network none --entrypoint python ... -m pip check`: exit 0, sin dependencias rotas; **sin arrancar app/migraciones/lifespan** |

Build UI terminado **2026-11-30T17:49:30 UTC**. Windows, Python 3.11.9, Node 24.17.0/npm 11.13.0; CI/Netlify usan Node 22 y deben repetir sobre el commit publicado. Las suites completas Core/UI se lanzaron en paralelo entre repositorios; son wall times locales con carga compartida, no un SLA. Se eliminaron solo el contenedor/red tmpfs creados para esta validación; la DB habitual no se alteró.

Evidencia local ignorada: `test-results/dependencies-before.json`, `dependencies-after.json`, `dependencies.json`, detalles OSV/GHSA y `dependency-update-*` (logs, tiempos y JUnit). Reportes npm en Windows se guardaron como UTF-16 por la redirección PowerShell; CI Linux genera JSON UTF-8. No se versionan reportes de dependencias como secretos/dumps ni se confunden con artefactos remotos. `environment.generated.ts` se produjo mediante el hook de build, no manualmente.

**Estado final de gates de dependencias: UI productiva verde; Core rojo por 9 avisos documentados. No aprobado para merge/release bajo la política vigente.** No se añadió `continue-on-error`, ignore de CVE, override incompatible ni cambio del umbral de CI.

## 10. Excepción temporal y revisión pre-commit — 2026-11-30 UTC

Esta decisión **posterior** actualiza el estado del gate descrito en la sección 9; sus resultados sin excepción siguen siendo históricos válidos. Autorización: solicitud explícita del mantenedor en esta intervención para exceptuar únicamente los nueve IDs conocidos mientras se prepara la remediación. No se atribuye aprobación a una persona/tarjeta no identificada ni se autoriza por ello un despliegue productivo.

### Registro formal de excepción

- **Fecha de decisión:** 2026-11-30. **Fin automático:** 2026-12-14T00:00:00Z; revisión antes de 2026-12-07. El workflow comprueba fecha UTC y bloquea al expirar; no hay renovación automática.
- **Lista cerrada:** python-jose 3.5.0: `PYSEC-2026-4298`; ecdsa 0.19.2: `PYSEC-2026-1325`; Starlette 0.41.3: `PYSEC-2026-161`, `PYSEC-2026-249`, `PYSEC-2026-248`, `PYSEC-2026-1942`, `PYSEC-2026-1941`, `PYSEC-2026-2281`, `PYSEC-2026-2280`.
- **Implementación:** nueve `--ignore-vuln` explícitos en el paso pip-audit de `.github/workflows/ci.yml`. No se ignoran paquetes, severidades ni todo el exit code; se conservan JSON/artefactos e IDs ignorados visibles. Avisos distintos y fallos de herramienta/red/resolución continúan bloqueando. pip-audit puede reconocer aliases del mismo aviso, no se considera una autorización para causas distintas.
- **Justificación y límites:** FastAPI 0.115.6 exige Starlette <0.42, incompatible con los fixes; actualización conjunta y pruebas ASGI necesarias. python-jose y ecdsa no tienen fix disponible para los avisos restantes. HS256/algoritmo explícito actual reduce aplicabilidad de algunos ataques JWT, pero no se certificó configuración productiva. Formularios/uploads y path-based guards siguen requiriendo remediación: no se declara riesgo inexistente.
- **Plan separado:** evaluar FastAPI/Starlette con Starlette >=1.3.1 y migración de python-jose en rama separada propuesta `chore/security-framework-jwt`, sin crearla en este paso. Probar preservación de tokens access/refresh/exp/sub, firma/algoritmos inválidos, tenancy, forms/uploads, middleware/SSE y suite/build completos. Quitar ignores y guard de caducidad al lograr audit sin excepciones en verde.
- **Seguimiento:** equipo técnico Core; tarjeta/PR, responsable nominal y fecha de entrega concretos **pendientes de asignación** antes de la revisión. No se inventaron tickets externos. La excepción no cubre deuda de desarrollo UI, nuevas vulnerabilidades, secretos ni controles productivos pendientes.

### Alcance de esta comprobación

Git inspeccionado en develop de ambos repositorios; índices inicialmente vacíos. Cambios previos de interceptor, dependencias, scripts, pruebas, plantillas y docs revisados y conservados. `.env.example` es el único archivo con nombre de entorno rastreado; `.env`, dumps y reportes locales no se incluyen en los commits. La URL pública de environment.generated.ts fue generada por build y no es un secreto.

La validación rápida no sustituye las suites completas medidas en la sección 9 (311 Core y 703 Angular). Los únicos cambios de comportamiento de esta intervención son la política CI y su caducidad; no se arrancó la app, migró una DB ni modificó producción.

### Resultado rápido previo a los commits — 2026-11-30 UTC

| Control | Evidencia / resultado |
| --- | --- |
| Workflows YAML Core/UI | Cuatro archivos parseados correctamente; jobs presentes; security sin continue-on-error |
| Alcance de excepción | Comando extraído del workflow y comparado con la lista autorizada: **exactamente 9 IDs**, sin exclusiones adicionales ni `|| true` |
| Caducidad | Fecha actual permitida; simulación de vencimiento hace fallar el control; fin real 2026-12-14T00:00Z |
| Core, comando pip-audit exacto del workflow | **Exit 0: No known vulnerabilities found, 9 ignored**. Los nueve continúan como riesgo aceptado temporalmente, no corregidos |
| Control negativo | Misma allowlist con requirement sintético externo al repo `python-dotenv==1.0.0`: **exit 1**, aparece `PYSEC-2026-2270` no autorizado. Demuestra bloqueo de un aviso diferente; no se cambió requirements.txt |
| UI, audit productivo exacto del workflow | **Exit 0, total 0** |
| Guards Core/UI | **Exit 0, 0 hallazgos** en ambos; inspección de nombres rastreados solo muestra .env.example entre patrones sensibles; reportes/backups/env locales ignorados |
| Regresiones Core focalizadas (CLI DB, JWT/form, smoke y guard) | **27 passed, 1 warning en 2.02 s**, sin ejecutar lifespan ni requerir DB; complemento a los 311 casos completos anteriores |

Mantenimiento interno: consolidación de las correcciones de seguridad/DevOps auditadas y excepción temporal solicitada, sin tarjeta proporcionada. Commits separados Core/UI preparados sobre develop; identificar sus SHA definitivos con git log tras commit, **no se atribuye todavía push/CI remoto/deploy**. El estado local es apto para commit bajo esta excepción, no un cierre de producción: GitHub/rulesets, Render/Netlify, Neon/PITR y aceptación operativa siguen pendientes.
