# Configuración y Procedimiento de Despliegue (`DEPLOYMENT.md`)

> **Estado actual:** La rama `fix/monetization-readiness-2026-11-22` existe únicamente en local. **No** se ha desplegado a staging ni a producción (`main`).

## Arquitectura de Despliegue (`Dockerfile` + `render.yaml`)
- **Imagen base:** `python:3.11-slim` con usuario no-root `praetoruser` y `ENV HOME=/tmp`.
- **Servidor WSGI:** `gunicorn seo_server:app --workers 1 --threads 4 --timeout 120 --bind 0.0.0.0:${PORT:-8080}`.
- **Healthcheck:** `GET /status`.

## Variables Requeridas para Entorno de Staging (Aislado)
Nunca reutilizar credenciales ni base de datos de producción en staging:

| Variable | Valor / Propósito en Staging |
| :--- | :--- |
| `REQUIRE_DATABASE` | `true` (obliga PostgreSQL; bloquea con `503` si falta `DATABASE_URL`) |
| `DATABASE_URL` | Cadena de conexión PostgreSQL independiente de staging |
| `NO_INDEX` | `true` (inyecta `X-Robots-Tag: noindex, nofollow`) |
| `BASE_URL` | URL pública del servicio staging (`https://praetor-backend-staging.onrender.com`) |
| `CORS_ORIGINS` | URL pública del servicio staging |
| `STRIPE_SECRET_KEY` | Clave de **Stripe Test** (`sk_test_...`) |
| `STRIPE_WEBHOOK_SECRET` | Secreto de firma del webhook de **Stripe Test** apuntando a staging |
| `STRIPE_CURRENCY` | `mxn` |
| `GMAIL_USER` / `GMAIL_APP_PASSWORD` | Credenciales SMTP de pruebas (solo envíos controlados) |
| `ADMIN_TOKEN` / `CRON_SECRET` | Tokens independientes de staging |

## Procedimiento de Validación Post-Despliegue (Staging)
1. Verificar `autoDeploy: false` en el servicio `praetor-backend-staging` apuntando a `fix/monetization-readiness-2026-11-22`.
2. Consultar `GET /status`: confirmar `storage: "postgres"` y `config_checks` en `true` (`require_database`, `database_persistent`, `stripe_secret_configured`, `stripe_webhook_configured`).
3. Consultar `GET /runtime-check`: confirmar `scan_endpoint: "/scan"`.
4. Confirmar en logs de Render ausencia de `[Errno 13] Permission denied: '/nonexistent'`.
5. Ejecutar flujo E2E de **Express ($2,999 MXN)** con **Stripe Test** y validar persistencia tras reinicio.
