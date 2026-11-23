# Estrategia y Resultados de Pruebas (`TESTING.md`)

> **Entorno ejecutado:** Local (`fix/monetization-readiness-2026-11-22`) con `.venv\Scripts\python.exe`.  
> **Nota:** Todas las pruebas automatizadas actuales usan mocks locales de Stripe, DNS/HTTP, SMTP y almacenamiento temporal JSON (0 pruebas ejecutadas aún contra PostgreSQL real o Render Staging).

## Última Ejecución Verificada

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

- **Resultado:** Todas las pruebas de la suite ejecutadas tras el último cambio aprobaron sin fallos ni omisiones (ver salida de ejecución en la sesión actual).

## Cobertura por Módulo de Pruebas

### 1. `tests/test_checkout_session.py`
- **Checkout Express y precios:** Verifica `express` (`299900` MXN), rechazo de planes desconocidos (`400`) y bloqueo SSRF antes de Stripe.
- **Bloqueo controlado de planes:** Verifica que `PLAN_PRICES_MXN_CENTS` conserva los 4 precios intactos, `express` opera normal (`200`) y `pro`, `corporate`, `monitoring` son rechazados con `403` en `/create-checkout-session` sin llamar a Stripe.
- **Cuarentena en webhook (`webhook_quarantine`):**
  - Eventos de `pro`, `corporate` y `monitoring` (incluso con `payment_status='paid'`) se guardan con `event_id`, `session_id`, `plan`, `amount_total`, `currency`, `created_at` y `review_status='pending_manual_review'`, devolviendo `HTTP 200` sin marcar `paid`, sin escanear, sin PDF y sin email.
  - Firma inválida devuelve `400` sin guardar en cuarentena.
  - Evento duplicado (`event_id` idéntico o `event_id` distinto compartiendo `session_id`) devuelve `200` `already_quarantined` manteniendo 1 solo registro.
  - Fallo de persistencia devuelve `500` (`quarantine_persistence_failed`), nunca `200`.
- **`REQUIRE_DATABASE=true`:** Sin `DATABASE_URL`, `/create-checkout-session` y `/webhook/stripe` devuelven `503`.
- **Ciclo completo Express:** `pending` en `/success/<id>` (`200` con espera, `/download/<id>` en `404`) → webhook firmado (`200`) → idempotencia (`already_processed`) → descarga PDF (`200`, `%PDF-`) → persistencia tras reinicio simulado → fallo SMTP (`email_status='failed'` sin bloquear descarga).
- **`/status` `config_checks` y `Dockerfile`:** Confirma booleanos seguros sin fuga de secretos y `HOME=/tmp` en `Dockerfile`.

### 2. `tests/test_security_and_persistence.py`
- **Seguridad SSRF y Auth fail-closed:** Bloqueo de IPs privadas/metadatos y protección de `/leads` y `/cron/monitor`.
- **Interpretación HTTP/TLS/MX y PDF:** `403`/WAF registrado como `access_limited=True` sin cambiar `User-Agent`, distinción entre fallo TLS y SSL expirado, uso de proveedor MX (`Alestra`), ausencia de `(_ssl.c:...)` y generación de PDF Express en 1 página (`/Count 1`).

### 3. `tests/test_seo_and_analytics.py`
- **SEO bilingüe (`/` y `/en/`) y `NO_INDEX`:** Verifica `canonical`, `hreflang`, JSON-LD, evento `purchase` condicionado a `paid`, y cabecera `X-Robots-Tag: noindex, nofollow` presente únicamente cuando `NO_INDEX=true`.

## Pruebas Pendientes (Fase Staging)
- Ejecución real contra PostgreSQL independiente de staging (`init_db`, `leads`, `webhook_quarantine`).
- Compra de prueba de **Express ($2,999 MXN)** en modo **Stripe Test** sobre dominio autorizado, con verificación de webhook, PDF, SMTP y persistencia tras reinicio en Render Staging.
