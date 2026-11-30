# Cierre operativo · evidencia y pendientes

**Dictamen: NO APROBADO para cierre final.** Disponibilidad pública y ensayo integrado correctos; faltan controles de producción, recuperación representativa y aceptación del responsable. Actualización técnica posterior: suite completa optimizada y contrato de health/entorno/Gemini verificados localmente; ver sección 7. No modifica retroactivamente las observaciones de producción.

Fecha de las mediciones: **2026-11-30 UTC** (29 de noviembre por la noche en la zona local). Ventana de comprobaciones públicas: 02:13–02:23 UTC; ensayo de restauración: 02:20:19–02:20:32 UTC. Son observaciones puntuales, no un SLA ni un periodo de observación de larga duración.

## 1. Alcance y seguridad

- Se inspeccionaron DEVOPS Core/UI, scripts, CI/smoke, migraciones, configuración por nombres, plantillas PR/incidente y estado Git antes de ejecutar verificaciones.
- Producción: solo peticiones HTTP públicas de lectura y preflight CORS. No se crearon usuarios, movimientos ni inventario real; no se invocó IA facturable ni se ejecutaron migraciones/restauraciones productivas.
- Configuración local: DB por componentes, destino loopback, TLS local desactivado; sin `TEST_DATABASE_URL` inicial. No se reutilizaron credenciales compartidas anteriormente en conversación.
- No hay sesión autenticada de Render/Netlify/Neon, cliente `gh`, URL de tablero ni usuarios sintéticos productivos autorizados. Se consultó la API **pública** de GitHub. Estos límites no se sustituyen con mocks.
- `pg_dump`, `pg_restore` y `psql` no están en el PATH de Windows; el ensayo utilizó las herramientas del contenedor local PostgreSQL 15, sin arrancar la aplicación ni sus seeds.

## 2. Versiones y entrega

| Proyecto | HEAD local en `develop` | `develop` remoto consultado | `main` remoto consultado |
| --- | --- | --- | --- |
| Core | `d3ee7e9e9ef66c8d7b34d04c1943630ba1181ca9` | `cefcb9b3165e18f927cb97be85ed966a7d551d29` | `612655bde5b82500000ea4494a8c9c22929b99ac` |
| UI | `76a3900300ae42d35edef68965d9fcc4cbfdb71f` | `40ec4482829397b4f1eb96c169b9b38be4baee76` | `82c24f3d81db33927d7617add8c97ce6a9d78f8d` |

`git ls-remote --heads origin main develop` confirmó los remotos; Core tiene 3 commits locales de avance y UI 2 respecto de sus `origin/develop`. No se hizo push, merge ni deploy. Los cambios de este informe aún requieren commit/PR.

Evidencia CI pública existente, **de SHAs anteriores**, no de los HEAD locales:

- Core `main`: [run 46148734207](https://github.com/WineSoftTeam/vinevault-core/actions/runs/46148734207), success.
- Core `develop`: [run 46148707875](https://github.com/WineSoftTeam/vinevault-core/actions/runs/46148707875), success.
- UI `main`: [run 46151904668](https://github.com/WineSoftTeam/vinevault-ui/actions/runs/46151904668), success.
- UI `develop`: [run 46151884590](https://github.com/WineSoftTeam/vinevault-ui/actions/runs/46151884590), success.

**SHA/ID de deploy real de Render y Netlify: pendientes.** La versión pública `2.0.0` y el nombre del bundle no demuestran qué commit se desplegó.

## 3. Comprobaciones en vivo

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

## 4. Flujos integrados ejecutados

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

## 5. Ensayo real de herramientas, datos sintéticos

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

La API pública `GET /repos/WineSoftTeam/<repo>/branches` devolvió **`protected=false` para `main` y `develop` en ambos repositorios**. Falta revisión administrativa de rulesets y configuración de deploys. No se cambió ninguna regla externa.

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

## 7. Actualización técnica: rendimiento y contrato operativo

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
