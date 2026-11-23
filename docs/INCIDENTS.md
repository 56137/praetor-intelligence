# Registro de Incidentes y Medidas Correctivas (`INCIDENTS.md`)

Registro de incidencias detectadas durante la auditoría y preparación comercial de PRAETOR Intelligence en la rama `fix/monetization-readiness-2026-11-22`.

## INC-001: Error de permisos `[Errno 13] Permission denied: '/nonexistent'` en Render
- **Detección:** Logs de Render sobre `praetor-backend` (`main`).
- **Causa raíz:** En `Dockerfile`, `adduser --system --group praetoruser` en Debian crea usuario sin carpeta `HOME` (`/nonexistent`).
- **Medida correctiva:** Se añadió `ENV HOME=/tmp` en `Dockerfile` y prueba de regresión `test_dockerfile_sets_writable_home_tmp_for_nonroot_user`.
- **Estado:** Corregido en rama local; pendiente de despliegue en staging.

## INC-002: Condición de carrera `404` en `GET /success/<report_id>`
- **Detección:** Auditoría técnica de flujo pospago (`app.py` + `TEMPLATES.html`).
- **Causa raíz:** `GET /success/<report_id>` devolvía `404` si el navegador llegaba antes de que `POST /webhook/stripe` marcara `status='paid'`.
- **Medida correctiva:** `GET /success/<report_id>` muestra estado de espera (`200`) para pedidos `pending` y `TEMPLATES.html` realiza polling sobre `HEAD /download/<report_id>`, manteniendo la descarga bloqueada (`404`) hasta confirmación de pago y PDF.
- **Estado:** Corregido en rama local y cubierto por pruebas; pendiente de staging.

## INC-003: Riesgo de pérdida de sesiones antiguas en planes deshabilitados por webhook
- **Detección:** Revisión de seguridad comercial del bloqueo de `pro`/`corporate`/`monitoring`.
- **Causa raíz:** Responder `403` en el webhook provoca reintentos de Stripe; responder `200` sin guardar descartaría pagos de sesiones previas.
- **Medida correctiva:** Se implementó `webhook_quarantine` persistente e idempotente (`event_id` y `session_id`) devolviendo `200` solo tras persistencia confirmada (`500` si falla), sin ejecutar escaneos ni reembolsos automáticos.
- **Estado:** Corregido en rama local y cubierto por pruebas; pendiente de validación SQL real en staging.

## INC-004: Ajustes en pruebas existentes durante endurecimiento
- **Detección:** Al activar el bloqueo de planes (`403`), `test_es_and_en_share_scan_and_checkout_endpoints` falló por usar `plan="pro"`, y `test_conversion_events_and_no_pii_leakage` esperaba `404` en `/success/<id>` para estado `pending`.
- **Medida correctiva:** Se actualizó la prueba bilingüe para usar `plan="express"` y la prueba de conversión para verificar estado de espera `200` sin evento `purchase` ni descarga permitida (`404`).
- **Estado:** Resuelto.
