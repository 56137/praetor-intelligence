# PROJECT_STATE — PRAETOR Intelligence

**Última actualización:** `2026-11-17`  
**Checkpoint activo:** [CP-001-2026-11-17.md](CHECKPOINTS/CP-001-2026-11-17.md) · **Disponibilidad:** [CP-DISPONIBILIDAD-2026-11-17.md](CHECKPOINTS/CP-DISPONIBILIDAD-2026-11-17.md)  
**Repositorio:** `C:\Users\maxes\.gemini\antigravity\scratch\praetor-intelligence-main`  
**Remoto:** `https://github.com/56137/praetor-intelligence.git`  
**Rama local activa:** `consolidacion/fase1-blindaje-2026-11-17`  
**Commit base (`HEAD` y `origin/main`):** `f848c49024aa0177b98f1299e8bb51e0c4d65d89` (`2026-10-22`)

---

## 1. Estado General del Ecosistema

| Componente | Estado | Evidencia / Detalle | Clasificación |
| :--- | :--- | :--- | :---: |
| **Código local consolidado (`consolidacion/fase1-blindaje-2026-11-17`)** | **Preparado pre-commit** | `54` archivos modificados/añadidos/eliminados vs. `origin/main` (`8 A`, `20 M`, `26 D`). Sin commits locales aún por restricción expresa. | `FACT` |
| **Compilación Python** | **OK (`Exit 0`)** | `compileall -q app.py seo_server.py scan_target.py monitor.py startup.py report_generator.py pricing_patch.py`. | `FACT` |
| **Suite de pruebas PRAETOR (`pytest`)** | **31 / 31 PASSED** | Ejecutado en `.venv` con Python `3.11.9` y secretos vacíos (`1.81s`). | `FACT` |
| **Suite Asset Intelligence (`praetor-asset-audit-demo`)** | **4 / 4 PASSED** | Ejecutado en `.venv` propio (`0.25s`). Motor `praetor_asset_engine.py` v2.2 operativo. | `FACT` |
| **Producción `praetor.lat` (Actual)** | **DEGRADADO / SPLIT-BRAIN** | DNS resuelve a 2 IPs de GCP Cloud Run (`216.239.32.21`, `216.239.34.21` — imagen ago-2026, `/status` = `500`) y 1 IP de Render (`216.24.57.1` — commit `f848c49`, `plan: free`, `storage: file`). | `FACT` |
| **Stripe Test Mode (Transacción real)** | **PENDING VALIDATION** | Probado con mocks E2E en `test_checkout_session.py`; pendiente ejecutar cobro/webhook real con `sk_test_` y `whsec_` de prueba. | `PENDING` |
| **PostgreSQL / Supabase en Producción** | **PENDING VALIDATION** | Código híbrido `PostgreSQL / JSON` implementado en `app.py` + migración RLS en `supabase/migrations/`; Render reporta actualmente `"storage": "file"`. | `FACT` |
| **Google Search Console / GTM en Navegador** | **UNKNOWN / PENDING** | `GTM-T8ZJBWL8` deduplicado e instrumentado en código local; pendiente validación en GTM Preview y exportación de métricas de GSC. | `UNKNOWN` |

---

## 2. Integraciones Externas Activas y Configuradas

| Servicio | Propósito en PRAETOR | Estado |
| :--- | :--- | :--- |
| **Stripe (`stripe==17.0.0`)** | Checkout Sessions dinámicas (`MXN`), suscripción `monitoring` y Webhook HMAC | Código blindado (`503` si falta clave); pendiente prueba Test Mode real |
| **PostgreSQL (`psycopg2-binary==2.9.13`)** | Persistencia de `leads`, bytes PDF (`BYTEA`) y `scan_history` | Probado con mocks; pendiente `DATABASE_URL` en Render |
| **Supabase** | Migración multi-tenant RLS (`organizations`, `organization_members`, `leads`, `reports`) | SQL versionado en `supabase/migrations/`; compatibilidad parcial (`organization_id`) |
| **Render (`praetor-backend`)** | Web Service Docker (`gunicorn seo_server:app`), región `us-west1`, `plan: free` | Activo en `f848c49` (`216.24.57.1`); presenta cold starts |
| **Google Cloud Run** | Revisión heredada de agosto 2026 (`216.239.32.21`, `216.239.34.21`) | Causa Split-Brain DNS; pendiente retiro de registros `A` |
| **Google Tag Manager (`GTM-T8ZJBWL8`)** | Medición de `page_view`, `scan_started`, `scan_completed`, `checkout_started`, `purchase` | Deduplicado en código local; pendiente verificación en navegador |
| **SMTP (Gmail)** | Envío de PDF adjunto al cliente tras pago (`email_sender.py`) | Fail-closed (`False` sin credenciales); requiere variables `SMTP_*` / `GMAIL_*` |
| **OpenAI (`openai==3.52.0`)** | Resumen ejecutivo opcional (`openai_service_v2.py`) | Módulo presente; no conectado al flujo principal de `report_generator.py` |

---

## 3. Protocolo Diario Permanente (SCDIT)

Toda jornada futura de trabajo sobre PRAETOR Intelligence debe cumplir exactamente esta secuencia:
1. Leer el último checkpoint en `docs/development/CHECKPOINTS/`.
2. Verificar `git status --short`, rama activa y `HEAD`.
3. Registrar el objetivo del día en `docs/development/DAILY_LOG/YYYY-MM-DD.md`.
4. Documentar cambios aplicados y actualizar `docs/development/CHANGELOG.md`.
5. Registrar o actualizar incidentes en `docs/development/INCIDENTS/INCIDENT_LOG.md`.
6. Ejecutar la suite de pruebas (`pytest`) y registrar la salida real.
7. Actualizar `docs/development/PROJECT_STATE.md` y `docs/development/DEVELOPMENT_METRICS.md`.
8. Crear un nuevo checkpoint incremental (`CP-00X-YYYY-MM-DD.md`) sin sobrescribir checkpoints anteriores.
