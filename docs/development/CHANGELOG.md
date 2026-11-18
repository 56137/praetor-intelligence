# CHANGELOG — PRAETOR Intelligence

Registro cronológico de hitos técnicos y cambios arquitectónicos.  
*(Nota: los cambios locales de `2026-11-17` están preparados en la rama `consolidacion/fase1-blindaje-2026-11-17` pendientes de autorización para commit).*

---

## [Unreleased — Rama `consolidacion/fase1-blindaje-2026-11-17`] — 2026-11-17

### Seguridad y Persistencia (Fases 1.1 – 1.2)
- **SSRF (`scan_target.py`, `app.py`, `seo_server.py`, `scan_routes.py`):** Validación de IPs públicas antes de resolver DNS, antes de crear sesión de Stripe y en cada salto de redirección HTTP (`301/302/307/308`), bloqueando RFC1918, loopback y metadata cloud (`169.254.169.254`).
- **Autenticación Fail-Closed (`app.py`):**
  - `/leads` y `/cron/monitor` devuelven `503` si faltan `ADMIN_TOKEN` / `CRON_SECRET`, y `401` / `403` si el token no coincide mediante `hmac.compare_digest`.
  - `/cron/monitor` restringido a `POST` (`405` en `GET`) e incluye soporte para el plan `monitoring`.
  - `/create-checkout-session` y `/webhook/stripe` devuelven `503` si `STRIPE_SECRET_KEY` o `STRIPE_WEBHOOK_SECRET` están vacíos o contienen placeholders.
- **Protección de Reportes (`app.py`, `seo_server.py`):**
  - `report_id` ampliado de 8 a 32 caracteres hexadecimales (`uuid.uuid4().hex`).
  - `/download/<report_id>` y `/success/<report_id>` exigen formato válido y `status == 'paid'` antes de servir PDFs.
  - Eliminada generación de PDFs falsos ante fallo de escaneo (`generate_pdf_with_id` lanza `RuntimeError`).
  - `email_sender.py` devuelve `False` en lugar de `True` cuando faltan credenciales SMTP.
- **Persistencia (`app.py`, `startup.py`, `monitor.py`):**
  - Soporte completo en PostgreSQL para `leads`, `pdf_data` (`BYTEA`) y columna `organization_id UUID`.
  - Eliminado monkey-patch en `startup.py` que forzaba `_use_db = False`.
  - Historial de monitoreo separado en `scan_history.json` / PostgreSQL para evitar corrupción de `leads.json`.
- **Higiene de Repositorio y CI/CD:**
  - Integradas suites `tests/test_auth_security.py`, `tests/test_checkout_session.py`, `tests/test_security_and_persistence.py`.
  - Integrada migración RLS `supabase/migrations/20261111120000_praetor_org_bootstrap_and_role_guard_v1.sql` y documentación `docs/SECURITY_AUTHENTICATION.md`.
  - Removidos 26 archivos obsoletos/sensibles del árbol de Git (resguardados en `backup-pre-cleanup-2026-11-12` y `praetor-commercial-vault`).

### Unificación Bilingüe, SEO Técnico y Analítica (Fases 1.4 – 1.5)
- **Canonical y SEO Multilingüe (`landing.html`, `en/index.html`, `seo_server.py`, `robots.txt`, `sitemap.xml`):**
  - Unificado dominio canónico sin `www` (`https://praetor.lat/` y `https://praetor.lat/en/`).
  - Añadidas etiquetas recíprocas `hreflang` (`es-MX`, `en`, `x-default`), Open Graph y JSON-LD `@graph` (`Organization`, `WebSite`, `Service`) con los 4 planes (`$2,999`, `$6,999`, `$10,999`, `$3,999` MXN).
  - Añadido selector de idioma `ES | EN`, corregido enlace final de `en/index.html` (`#scanner-en`) y alineado grid de 4 columnas en `landing.html`.
- **GTM y Eventos de Conversión (`pricing_patch.py`, `landing.html`, `en/index.html`, `TEMPLATES.html`, `app.py`):**
  - Corregido bug en `pricing_patch.py` que reinyectaba `GTM-T8ZJBWL8` en `<head>` en cada arranque.
  - Instrumentados `page_view`, `scan_started`, `scan_completed`, `checkout_started` sin PII, y `purchase` en `/success/<report_id>` condicionado a `status == 'paid'` usando identificador hash truncado (`analytics_tx_id`).
- **Pruebas SEO/Analítica (`tests/test_seo_and_analytics.py`):** 6 nuevas pruebas unitarias añadidas.

### Documentación SCDIT V1.0 — 2026-11-17
- Creada estructura `docs/development/` con `DAILY_LOG`, `CHECKPOINTS/CP-001`, `INCIDENTS/INCIDENT_LOG.md`, `PROJECT_STATE.md`, `DEVELOPMENT_METRICS.md` y `KNOWLEDGE_BASE/README.md`.

---

## [f848c49] — 2026-10-22 (`origin/main`)
- Refactor de `app.py` y sincronización de precios en producción Render.
