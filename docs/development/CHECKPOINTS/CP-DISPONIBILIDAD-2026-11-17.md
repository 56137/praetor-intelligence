# CHECKPOINT DE DISPONIBILIDAD — 2026-11-17 (`CP-DISPONIBILIDAD`)

**Misión:** Eliminación de la pantalla de espera de Render (*"INCOMING HTTP REQUEST DETECTED / SERVICE WAKING UP"*) y disponibilidad inmediata para `https://praetor.lat/` y `https://praetor.lat/en/`.  
**Estado:** **FASE 1 (DIAGNÓSTICO) COMPLETADA — `PENDING AUTHORIZATION` para ejecutar cambios.**

---

## 1. Evidencia de Diagnóstico (`FACT` vs. `UNKNOWN`)

### DNS Actual (`FACT` — `2026-11-17T04:02-08:00`)
| Host | Tipo | TTL | Valor | Destino |
| :--- | :---: | :---: | :--- | :--- |
| `praetor.lat` | `A` | `1434` | `216.24.57.1` | Render (`praetor-backend`) |
| `praetor.lat` | `A` | `1434` | `216.239.34.21` | GCP Cloud Run (imagen ago-2026) |
| `praetor.lat` | `A` | `1434` | `216.239.32.21` | GCP Cloud Run (imagen ago-2026) |
| `praetor.lat` | `AAAA` / `CNAME` | — | `(none)` | Sin IPv6 ni CNAME apex |
| `www.praetor.lat` | `CNAME` | `60` | `praetor-backend.onrender.com` | Resuelve a `216.24.57.16` / `.18` y redirige `301` $\rightarrow$ `https://praetor.lat/` |

### Servicio Render (`FACT` en `render.yaml` / `Dockerfile` y sondeo en vivo)
- **Servicio:** `praetor-backend` (`type: web`, `runtime: docker`)
- **Plan:** **`free`** (autosuspensión tras 15 minutos sin tráfico)
- **Start Command:** `gunicorn seo_server:app --workers 1 --threads 4 --timeout 120 --bind 0.0.0.0:${PORT:-8080}`
- **Health Check Path:** `/status`
- **Caché:** `cf-cache-status: DYNAMIC` (no hay Static Site ni CDN cacheando HTML)
- **Arquitectura actual:** Frontend (`/` y `/en/`) y Backend API (`/scan`, `/create-checkout-session`, `/webhook/stripe`, `/download/*`, `/success/*`) corren **dentro del mismo servicio Docker**.
- **Medición en vivo (`216.24.57.1`, `12:02:57 GMT`):**
  - Solicitud tras ~69 min sin tráfico: `TTFB = 2.445s | TOTAL = 3.573s` (`HTTP 200`, `15,411 B`).
  - Solicitud en caliente inmediata: `TTFB = 0.652s | TOTAL = 0.670s` (`/`), `0.593s` (`/en/`).
  - En prueba previa (`10:53 UTC`), `GET https://praetor-backend.onrender.com/status` tardó >30s al despertar.
- **Logs internos y consola de Render:** `UNKNOWN` (`RENDER_API_KEY_SET=False`, `RENDER_CLI=NOT_INSTALLED`).

---

## 2. Evaluación Comparativa de Alternativas (Fase 2)

| Criterio | Opción A: Render Web Service `plan: starter` (Sin Static Site) | Opción B: Render Static Site (CDN) + Backend `plan: free` | **Opción C (RECOMENDADA): Render Static Site (CDN) + Backend `plan: starter` (Híbrida)** |
| :--- | :--- | :--- | :--- |
| **Coste mensual** | **$7 USD/mes** | **$0 USD/mes** | **$7 USD/mes** (o **$0** inicialmente en fase B $\rightarrow$ **$7** al lanzar tráfico pago) |
| **Pantalla de espera Render** | **Eliminada** (instancia siempre activa) | **Eliminada en landing** (`/` y `/en/`), pero `/scan` y `/create-checkout-session` pueden tardar 6–30s si el backend está dormido | **Eliminada al 100%** tanto en landing como en `/scan`, `/create-checkout-session` y `/webhook/stripe` |
| **Latencia HTML (`/` y `/en/`)** | `200–650 ms` (viaja hasta `us-west1` Oregon) | **`< 50 ms`** (CDN Cloudflare global de Render) | **`< 50 ms`** (CDN Cloudflare global de Render) |
| **Riesgo de Webhook Stripe** | Cero timeout por cold start | Riesgo si Stripe llama al webhook tras 15 min inactivo | Cero timeout por cold start |
| **Complejidad** | Mínima (1 clic en Render) | Media (Static Site + Rewrites en Render) | Media (Static Site + Rewrites + Starter en Backend) |

---

## 3. Cambios Exactos Pendientes de Autorización (`PENDING AUTHORIZATION`)

1. **En Render (`praetor-backend`):**
   - Subir `plan: free` $\rightarrow$ `plan: starter` ($7 USD/mes) en Render (y en `render.yaml`), configurando `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `DATABASE_URL`, `ADMIN_TOKEN` y `CRON_SECRET`.
2. **En Render Static Site (o Cloudflare CDN en Opción C):**
   - Crear Static Site `praetor-frontend` sirviendo `landing.html` (como `index.html`), `en/index.html`, `robots.txt` y `sitemap.xml` desde CDN, con reglas **Rewrite** para `/scan`, `/create-checkout-session`, `/webhook/stripe`, `/download/*`, `/success/*`, `/status`, `/leads`, `/cron/monitor`, `/runtime-check` hacia `https://praetor-backend.onrender.com/*`.
3. **En DNS de `praetor.lat`:**
   - Retirar las 2 IPs antiguas de Google Cloud Run (`216.239.32.21` y `216.239.34.21`) dejando únicamente el origen de Render (`216.24.57.1`).

---

## 4. Plan de Reversión
- **Render:** Volver de `starter` a `free` o desactivar el Static Site apuntando el dominio directamente a `praetor-backend`.
- **DNS:** Reagregar `216.239.32.21` y `216.239.34.21` (`TTL 1434`, reversión en ~24 minutos).

---

## 5. Revisión Final Aprobada como Propuesta (`Opción A1`, `2026-11-17`)
- **Arquitectura seleccionada:** Opción A1 (`praetor-backend` en Render `Starter` `0.5c-512mb`, `$7 USD/mes`, sin Static Site, sin cambios a rutas API/Stripe/webhooks/CORS/frontend).
- **Correcciones incorporadas:**
  1. Memoria `53.41 MB` es medición local (no demuestra pico real en Render `512 MB` / `0.5 CPU`); se medirá RAM/CPU/reinicios reales en Fase 4.
  2. `render.yaml` usa hoy `plan: free`; el identificador vigente en Render Blueprint es `0.5c-512mb` (legacy: `starter`). No modificar ni sincronizar Blueprint sin revisar efectos en producción.
  3. Render Free Postgres expira a los **30 días** (bases creadas desde mayo 2024). Verificar si existe instancia Supabase activa y compatibilidad de esquema + respaldo recuperable antes de configurar `DATABASE_URL`.
  4. **Rollback DNS:** No restaurar automáticamente las IPs obsoletas de GCP (`216.239.32.21`, `216.239.34.21`); conservar `216.24.57.1` (Render) como origen funcional y separar el cambio de plan (Fase 2) de la limpieza DNS (Fase 6).
  5. **Secretos SMTP:** `GMAIL_USER`/`GMAIL_APP_PASSWORD` son opcionales para arranque y descarga web, necesarios solo para envío por correo; revocar la credencial histórica de `INC-010` antes de configurar cualquier nueva clave en Render.
- **Estado:** Diagnóstico y preparación completados (`PENDING AUTHORIZATION` del propietario para Fase 2).
