# Runbook DevOps de VineVault

## CI

- Cada `pull_request` y `push` a `main` o `develop` ejecuta `.github/workflows/ci.yml`.
- Core instala Python 3.11, valida variables de prueba, compila fuentes y ejecuta la suite `unittest` con PostgreSQL 15.
- El workflow de UI instala con `npm ci`, revisa i18n, ejecuta Vitest mediante Angular CLI y compila producción.

## CD: Render y Netlify

1. Render debe apuntar al repositorio `vinevault-core`. Si el servicio usa Docker, Render construye el `Dockerfile`; el contenedor ejecuta `python -m alembic upgrade head` antes de iniciar Uvicorn. Si usa runtime Python nativo y no dispone de Pre-Deploy Command, usar como **Start Command:** `python -m alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port $PORT`. La migración es idempotente y se ejecuta también en reinicios; este enfoque es adecuado para una sola instancia gratuita, pero debe sustituirse por un pre-deploy dedicado al escalar horizontalmente.
2. Netlify debe apuntar a `vinevault-ui`, usar `npm run build`, publicar `dist/vinevault-ui/browser` y definir `API_BASE_URL` con la URL HTTPS de Core.
3. Después de ambos despliegues, ejecutar manualmente **Post-deploy smoke check** en GitHub Actions. Comprueba `GET <Render>/health` y, si se informa, `GET <Netlify>/`; cualquier respuesta distinta de `200` falla el workflow.

### Aplicar una migración manual en Render

Antes de la primera migración en producción, confirmar un backup o snapshot de Neon. En el plan gratuito no es necesario borrar el servicio ni la base de datos: hacer push de este arranque actualizado provoca un nuevo deploy y la migración se ejecuta antes de que la API acepte tráfico. Si el servicio tiene **Shell**, también se puede ejecutar desde la raíz del proyecto:

```bash
python -m alembic current
python -m alembic heads
python -m alembic upgrade head
```

Después, reiniciar/redeployar el servicio y verificar `/health`. Si la analítica sigue fallando, revisar en Render el código HTTP y traceback de `GET /api/v1/analytics/*`; no ejecutar `create_all` como sustituto de la migración.

## Rollback rápido

1. Pausar la promoción y revisar logs de Render/Netlify y el commit desplegado.
2. Render: seleccionar el deploy estable anterior y hacer **Rollback**. Netlify: publicar el deploy estable anterior desde **Deploys**.
3. Si el fallo proviene del código, revertir el commit en `main`/`develop` y dejar que CI vuelva a validar antes de redeployar.
4. Verificar `/health`, `/docs`, login y una ruta principal autenticada. No considerar Kafka sano solo porque `/health` responda: revisar sus logs por separado.

## PostgreSQL, migraciones e incidentes

- Antes de una migración, confirmar backup reciente y ventana de cambio. Ejecutar `python -m alembic upgrade head` con las instancias detenidas o coordinadas.
- Verificar en el proveedor que el backup más reciente existe, su retención es suficiente y, periódicamente, que una restauración de prueba funciona. No usar `create_all` como sustituto de Alembic.
- Ante conectividad PostgreSQL: comprobar `DATABASE_URL`, SSL, límites/conexiones y logs del proveedor; conservar `/health` como señal de disponibilidad.
- Ante DeepSeek/Gemini: no poner claves en el frontend ni logs. Crear una tarjeta de incidente con proveedor, ventana, endpoint afectado, código HTTP, coste potencial y workaround (funcionalidad degradada sin IA); rotar la clave si aparece expuesta.

### Proveedores de IA

- `POST /api/v1/ai/analyze-stock` usa Gemini y requiere `GEMINI_API_KEY`.
- `POST /api/v1/assistant/chat` usa DeepSeek y requiere `DEEPSEEK_API_KEY`.
- `POST /api/v1/inventory/ai-autocomplete` usa DeepSeek por defecto (`WINE_AUTOCOMPLETE_PROVIDER=deepseek`). Para cambiarlo a Gemini, configurar `WINE_AUTOCOMPLETE_PROVIDER=gemini` en Render.
- Las claves de IA solo deben existir en Render. Netlify nunca debe recibirlas.
- El cliente actual limita `GEMINI_MAX_OUTPUT_TOKENS` a 500 y `GEMINI_TEMPERATURE` a 0.1; valores superiores en Render se recortan.

## Variables y secretos

- GitHub: no se requieren secretos para CI. Si se automatizan deploys, guardar tokens en **Actions secrets**, con mínimo privilegio y ambientes protegidos.
- Render Core: configurar `DATABASE_URL`, `DATABASE_SSL`, `SECRET_KEY`, `CORS_ORIGINS`, `ENVIRONMENT=production`, `SERVICE_VERSION`, `KAFKA_BOOTSTRAP_SERVERS` si aplica, `EDGE_DEVICE_*_API_KEY` si se habilitan seeds de Edge, y las claves de IA solo en Render.
- Netlify: configurar únicamente `API_BASE_URL` y cualquier configuración pública de frontend; nunca `DATABASE_URL`, `SECRET_KEY`, `DEEPSEEK_API_KEY` o `GEMINI_API_KEY`.
- Generar `SECRET_KEY` y API keys fuera del repositorio. Si una clave local fue compartida, revocarla y crear otra antes de producción.
