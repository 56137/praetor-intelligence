# Changelog — PRAETOR Intelligence

Todos los cambios relevantes de la rama `fix/monetization-readiness-2026-11-22` se registran aquí. No se incluyen credenciales, secretos ni datos reales de clientes.

## [Unreleased — `fix/monetization-readiness-2026-11-22`] - 2026-11-22

### Autorización y Alcance
- **Autorizado por:** Propietario del proyecto PRAETOR Intelligence.
- **Alcance:** Correcciones mínimas para comercialización de **PRAETOR External Exposure Audit Express ($2,999 MXN)** y preparación local para **staging**.
- **Estado de despliegue:** Solo rama local `fix/monetization-readiness-2026-11-22`. Sin cambios en `main`, staging ni producción.

### Cambiado / Agregado
- **Entrega pospago (`app.py`, `TEMPLATES.html`):** Se corrigió la condición de carrera en `GET /success/<report_id>` mostrando estado de espera mientras `status == 'pending'`, manteniendo `GET /download/<report_id>` estrictamente condicionado a `status == 'paid'` y PDF disponible.
- **Control de paquetes (`app.py`):** Se habilitó únicamente `express` en `POST /create-checkout-session` (`403` controlado para `pro`, `corporate` y `monitoring` sin alterar el catálogo de precios `PLAN_PRICES_MXN_CENTS`).
- **Cuarentena persistente de webhooks (`app.py`):** Se agregó la tabla `webhook_quarantine` (PostgreSQL) y respaldo `webhook_quarantine.json` para registrar de forma idempotente (`event_id` y `session_id`) los eventos de planes deshabilitados tras validar la firma de Stripe. Devuelve `HTTP 200` solo tras confirmar persistencia y `HTTP 500` si falla el almacenamiento.
- **Modo estricto de base de datos (`app.py`):** Se agregó `REQUIRE_DATABASE=true` para rechazar (`HTTP 503`) `create-checkout-session` y `webhook/stripe` cuando falte `DATABASE_URL` o `psycopg2`.
- **Aislamiento SEO (`app.py`):** Se agregó `NO_INDEX=true` para emitir `X-Robots-Tag: noindex, nofollow` exclusivamente en entornos de prueba/staging.
- **Contenedor Render (`Dockerfile`):** Se agregó `ENV HOME=/tmp` para evitar `[Errno 13] Permission denied: '/nonexistent'` bajo `USER praetoruser`.
- **Calidad de escaneo y PDF (`scan_target.py`, `report_generator.py`):** Reporte PDF unificado en español corporativo de 1 página para Express, diferenciación entre fallo de handshake TLS y certificado SSL vencido, traducción ejecutiva de excepciones conservando evidencia técnica, evaluación separada de dominio raíz y `www`, registro de `HTTP 403`/WAF como limitación de acceso sin alterar `User-Agent`, y recomendaciones basadas en el proveedor MX detectado.
- **Pruebas y documentación (`tests/`, `CHANGELOG.md`, `docs/`):** Se añadieron pruebas de regresión en `tests/test_checkout_session.py`, `tests/test_security_and_persistence.py` y `tests/test_seo_and_analytics.py`, junto con documentación permanente en `docs/`.
