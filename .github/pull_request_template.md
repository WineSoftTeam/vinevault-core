## Historia / tarjeta

- Tarjeta (ID/URL real, obligatorio) o `Mantenimiento interno: <justificación concreta>`:
- [ ] Referencia cumplimentada; N/A vacío no permite aprobar el PR.
- Incidente relacionado, si aplica:

## Cambio y riesgo

- Qué cambia / criterio de aceptación:
- Contextos, contratos Core/Edge/UI y compatibilidad:
- Riesgo y responsable de validación:

## Verificación

- [ ] CI / pytest con DB requerida correcto; enlazar run y evidencia sanitizada.
- [ ] Test de regresión del fallo o justificación de N/A.
- [ ] Sin secretos, dumps, PII ni payloads reales en código, logs o adjuntos.
- [ ] Security guard y auditoría de dependencias sin bloqueos; regresiones del cambio incluidas.

## Base de datos / despliegue

- [ ] Migración nueva revisada o N/A; origen/head objetivo y ensayo en copia aislada registrados.
- [ ] Si afecta datos: backup verificado, referencia **protegida**, ensayo de recuperación y RPO/RTO acordados.
- [ ] Compatibilidad/ventana/escritores coordinados y rollback o fix forward documentados.
- [ ] Variables/servicios externos/contratos y documentación actualizados o N/A.

## Evidencia de promoción (completar tras deploy autorizado)

- Core/UI SHA y deploy IDs; esquema antes/después:
- `/health`, check de esquema, smoke y flujos sintéticos:
- Ventana de observación / request IDs sanitizados / resultado:
- Seguimientos, responsable y aceptación:

Runbook: `DEVOPS.md` en la raíz del repositorio. No adjuntar respaldos ni valores de secretos.
