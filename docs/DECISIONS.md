# Decisiones Técnicas y Arquitectónicas (`DECISIONS.md`)

Registro de decisiones tomadas en la rama `fix/monetization-readiness-2026-11-22` (autorizadas por el propietario del proyecto; sin despliegue a producción).

## ADR-001: Estado `pending` en `GET /success/<report_id>` con descarga bloqueada
- **Problema:** Si Stripe redirigía al comprador antes de que `POST /webhook/stripe` terminara el escaneo síncrono, `GET /success/<report_id>` devolvía `404`.
- **Decisión:** Permitir que `GET /success/<report_id>` renderice pantalla de espera (`200`) cuando el pedido existe en estado `pending`, manteniendo `GET /download/<report_id>` estrictamente bloqueado (`404`) hasta que `status == 'paid'` y exista PDF válido.
- **Justificación:** Elimina la condición de carrera sin cambiar la arquitectura síncrona de Flask/Gunicorn ni permitir descargas gratuitas.

## ADR-002: Habilitación controlada de `express` y cuarentena persistente en webhook
- **Problema:** `pro`, `corporate` y `monitoring` aún no están validados de extremo a extremo (y `monitoring` no estaba mapeado en `scan_target.py`), pero devolver `403` en el webhook provocaba reintentos de Stripe y devolver `200` sin guardar descartaría sesiones antiguas ya pagadas.
- **Decisión:** Bloquear `pro`, `corporate` y `monitoring` con `HTTP 403` en `POST /create-checkout-session` sin modificar `landing.html` ni los precios, y en `POST /webhook/stripe` almacenar eventos de planes deshabilitados en `webhook_quarantine` (con idempotencia por `event_id` y `session_id`) devolviendo `HTTP 200` solo tras persistencia confirmada (`HTTP 500` si falla).
- **Justificación:** Protege ingresos y clientes con sesiones previas sin ejecutar escaneos no validados ni reembolsos automáticos.

## ADR-003: `REQUIRE_DATABASE=true` obligatorio para Staging
- **Decisión:** Agregar bandera `REQUIRE_DATABASE` en `app.py` para fallar cerrado (`HTTP 503`) en checkout y webhook si falta `DATABASE_URL` o `psycopg2`.
- **Justificación:** En contenedores Docker (Render), el fallback JSON es efímero entre reinicios; staging debe operar obligatoriamente contra PostgreSQL real e independiente.

## ADR-004: Aislamiento SEO explícito mediante `NO_INDEX=true`
- **Decisión:** Usar la variable explícita `NO_INDEX=true` en `@app.after_request` para inyectar `X-Robots-Tag: noindex, nofollow`, en lugar de inferirlo únicamente por `BASE_URL`.
- **Justificación:** Evita alterar accidentalmente el comportamiento SEO de producción (`praetor.lat`).

## ADR-005: `ENV HOME=/tmp` en `Dockerfile`
- **Decisión:** Definir `HOME=/tmp` en `Dockerfile` para el usuario sin privilegios `praetoruser`.
- **Justificación:** `adduser --system` en Debian asigna `/nonexistent`, provocando `[Errno 13] Permission denied: '/nonexistent'` en logs de Gunicorn/Render.

## ADR-006: Evaluación separada `apex` / `www` y manejo pasivo de `403`/WAF
- **Decisión:** Mantener `User-Agent: PRAETOR-Scanner/1.0` sin evasión de WAF, registrar `403` como limitación de acceso en lugar de título del sitio, y evaluar `www.<dominio>` por separado en `report["www"]`.
- **Justificación:** Evita falsos positivos/negativos y garantiza reportes reproducibles en español corporativo.
