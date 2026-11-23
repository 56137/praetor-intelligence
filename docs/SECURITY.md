# Seguridad, Privacidad y Controles (`SECURITY.md`)

> Documentación de controles implementados y verificados en la rama `fix/monetization-readiness-2026-11-22` (complementa `docs/SECURITY_AUTHENTICATION.md`).

## 1. Controles de Pago y Webhooks (Stripe)
- **Precios autoritativos en servidor:** `PLAN_PRICES_MXN_CENTS` en `app.py` (`express: 299900`, `pro: 699900`, `corporate: 1099900`, `monitoring: 399900`); el cliente nunca define importes.
- **Habilitación controlada de paquetes:** Solo `express` está habilitado en `ENABLED_CHECKOUT_PLANS`. `pro`, `corporate` y `monitoring` devuelven `HTTP 403` en `/create-checkout-session`.
- **Verificación de firma e idempotencia:** `POST /webhook/stripe` valida `Stripe-Signature` (`400` si es inválida), rechaza `payment_status` distinto de `paid`/`no_payment_required`, deduplica sesiones ya procesadas y guarda eventos de planes deshabilitados en `webhook_quarantine` (idempotente por `event_id` y `session_id`, devolviendo `200` solo tras persistencia confirmada y `500` si falla el almacenamiento).
- **Entrega condicionada:** `GET /download/<report_id>` exige `status == 'paid'` y PDF válido. `GET /success/<report_id>` muestra espera cuando `status == 'pending'` sin permitir descargas gratuitas.

## 2. Protección SSRF y Escaneo Pasivo (`scan_target.py`)
- `resolve_and_validate_domain()` e `_is_public_ip()` bloquean IPs privadas, loopback, link-local, metadatos (`169.254.169.254`) y TLDs reservados antes de consultar DNS, TLS o HTTP y en cada salto de redirección (`_validate_http_target_url()`).
- El escáner usa `User-Agent: PRAETOR-Scanner/1.0` de forma transparente, sin evadir controles WAF (`403` se registra como limitación de acceso).

## 3. Autenticación, Secretos y Privacidad (PII)
- `/leads` (`Authorization: Bearer <ADMIN_TOKEN>`) y `/cron/monitor` (`X-Cron-Secret`) operan en modo *fail-closed* (`503` si no están configurados) usando `hmac.compare_digest()`.
- `GET /status` expone únicamente booleanos en `config_checks`, nunca valores de secretos.
- `webhook_quarantine` almacena `customer_email`, `domain` y metadatos de pago sin datos de tarjeta y **sin** endpoints HTTP de lectura pública.
- `NO_INDEX=true` aísla entornos de staging con `X-Robots-Tag: noindex, nofollow`.
