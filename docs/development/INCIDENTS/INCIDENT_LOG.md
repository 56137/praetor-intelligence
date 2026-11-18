# INCIDENT_LOG — PRAETOR Intelligence

Registro maestro de incidentes técnicos, de seguridad e infraestructura.  
**Regla:** Ningún incidente se marca `RESOLVED` sin evidencia reproducible. Cero secretos, tokens, contraseñas o PII en este registro.

---

## Resumen Ejecutivo

| ID | Incidente | Severidad | Estado Actual |
| :--- | :--- | :---: | :--- |
| **INC-001** | Split-Brain DNS entre Google Cloud Run y Render | Crítica | `OPEN` |
| **INC-002** | Cold starts de 6–30s+ en Render (`plan: free`) | Alta | `OPEN` |
| **INC-003** | Persistencia en producción usando `storage: file` (`leads.json` efímero) | Crítica | `OPEN` |
| **INC-004** | Variables de entorno productivas pendientes de verificación en Render | Alta | `OPEN` |
| **INC-005** | Doble inyección de `GTM-T8ZJBWL8` en `<head>` de `/en/` | Media | `MITIGATED` *(Local OK; pendiente deploy)* |
| **INC-006** | Falta de protección SSRF en escaneo y checkout en producción | Crítica | `RESOLVED` *(Local en rama; pendiente deploy)* |
| **INC-007** | Webhook de Stripe síncrono y validación en Stripe Test Mode real | Alta | `PENDING VALIDATION` |
| **INC-008** | Exposición potencial de `?domain=` y `report_id` en URLs hacia Analytics/GTM | Alta | `OPEN` |
| **INC-009** | Desalineación entre mención de `DKIM` en copy y capacidades de `scan_target.py` | Media | `OPEN` |
| **INC-010** | Credencial SMTP histórica expuesta en `origin/main:operativa_seguimiento.py` | Crítica | `MITIGATED` *(Removido en rama; falta revocación)* |
| **INC-011** | Entorno Windows sin `python`/`git` y diferencias de runtime (`cpython-313` vs `3.11`) | Baja | `RESOLVED` |

---

## Detalle de Incidentes

### INC-001 — Split-Brain DNS entre Google Cloud Run y Render
- **Estado:** `OPEN`
- **Evidencia (`FACT`):** `Resolve-DnsName praetor.lat -Type A` devuelve 3 registros: `216.239.32.21` y `216.239.34.21` (GCP Cloud Run, imagen `2026-08-22-scan-v4`, `/status` = `HTTP 500`, `/en/` con `$1,900` sin GTM) y `216.24.57.1` (Render, commit `f848c49`, `/status` = `HTTP 200`).
- **Causa raíz:** Se configuró un Domain Mapping en Cloud Run en agosto de 2026 y posteriormente se migró a Render sin retirar los dos registros `A` de Google en el DNS.
- **Solución planificada:** Retirar `216.239.32.21` y `216.239.34.21` del DNS tras validar el despliegue unificado en Render (`216.24.57.1`).

### INC-002 — Cold Starts en Render (`plan: free`) y Pantalla de Espera
- **Estado:** `OPEN`
- **Evidencia (`FACT`):** `render.yaml` declara `plan: free`. En prueba en vivo a las `10:53 UTC` (`2026-11-17`), `GET https://praetor-backend.onrender.com/status` tardó >30s al despertar el contenedor; a las `12:02 UTC` tras ~69 min inactivo, `216.24.57.1` registró `TTFB = 2.445s / TOTAL = 3.573s` frente a `0.652s` en caliente. Cuando el contenedor está suspendido tras 15 min sin tráfico, Render muestra a los navegadores la pantalla *"INCOMING HTTP REQUEST DETECTED / SERVICE WAKING UP"*.
- **Solución planificada:** Opción C híbrida (`CP-DISPONIBILIDAD-2026-11-17.md`): frontend estático en CDN (`<50 ms`) + `praetor-backend` en `plan: starter` ($7 USD/mes) + retiro de IPs de GCP en DNS (`PENDING AUTHORIZATION`).

### INC-003 — Persistencia en Producción en Disco Efímero (`storage: file`)
- **Estado:** `OPEN`
- **Evidencia (`FACT`):** `GET https://praetor-backend.onrender.com/status` devuelve `"storage":"file"`. En Render Free Tier el sistema de archivos se reinicia en cada deploy o reasignación de contenedor, perdiendo `leads.json` y PDFs.
- **Solución aplicada localmente:** `app.py` implementa almacenamiento en PostgreSQL (`leads` + `pdf_data BYTEA`) y `startup.py` ya no fuerza `_use_db = False`. Pendiente configurar `DATABASE_URL` en Render.

### INC-004 — Variables de Entorno Incompletas en Producción
- **Estado:** `OPEN`
- **Evidencia (`FACT`):** Al desplegar la nueva rama con comportamiento fail-closed (`503`), Render requerirá `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `ADMIN_TOKEN`, `CRON_SECRET`, `DATABASE_URL` y credenciales SMTP. Hoy su estado en el dashboard de Render es `UNKNOWN`.

### INC-005 — Doble Inyección de Google Tag Manager (`GTM-T8ZJBWL8`)
- **Estado:** `MITIGATED` *(Corregido localmente y verificado con `test_gtm_is_injected_exactly_once_and_patch_is_idempotent`; pendiente de deploy a producción)*.
- **Causa raíz:** `pricing_patch.py` buscaba literalmente `googletagmanager.com/gtm.js?id=GTM-T8ZJBWL8`, pero el snippet JS construye la URL con `'+i+dl'`. Además, `pricing_patch.py` se ejecutaba al importarse y desde `seo_server.py`.

### INC-006 — Protección SSRF y Autenticación Fail-Closed
- **Estado:** `RESOLVED` *(En rama local `consolidacion/fase1-blindaje-2026-11-17` con `25/25` pruebas de seguridad/checkout; pendiente de deploy a producción)*.
- **Implementación:** `scan_target.py` bloquea IPs privadas/loopback/metadata (`169.254.169.254`) en DNS y redirecciones HTTP; `app.py` valida el dominio antes de Stripe y exige `status == 'paid'` en `/download/<report_id>` y `/success/<report_id>`.

### INC-007 — Manejo de Stripe Webhooks y Validación Test Mode
- **Estado:** `PENDING VALIDATION`
- **Detalle:** En código local se eliminó `payment_method_types=['card']`, se añadió verificación de `payment_status`, idempotencia por `stripe_session` y fallo `503` sin secreto. Sin embargo, el webhook sigue generando el PDF de forma síncrona dentro del request HTTP (riesgo de timeout en planes `pro`/`corporate`) y **falta ejecutar una transacción real en Stripe Test Mode**.

### INC-008 — Exposición Potencial de Datos en URLs hacia Google Analytics / GTM
- **Estado:** `OPEN`
- **Evidencia (`FACT`):** En `app.py`, `success_url` incluye `?domain={domain}&plan={plan}` y el `report_id` está en el path `/success/<report_id>`. Aunque `dataLayer.push` usa `analytics_tx_id` (hash) y omite email/dominio, GTM captura automáticamente `page_location` (`window.location.href`).
- **Acción requerida:** Eliminar `?domain=` de `success_url` y evitar cargar GTM en la URL que contiene `report_id` antes de aprobar commits.

### INC-009 — Desalineación entre Promesa `DKIM` y Motor `scan_target.py`
- **Estado:** `OPEN`
- **Evidencia (`FACT`):** `landing.html` (1x) y `en/index.html` (3x) mencionan `DKIM`, pero `scan_target.py` tiene `0` comprobaciones DKIM implementadas.
- **Acción requerida:** Retirar temporalmente `DKIM` del copy público o implementar y probar la comprobación DKIM real.

### INC-010 — Credencial SMTP Histórica Expuesta en `origin/main`
- **Estado:** `MITIGATED`
- **Evidencia (`FACT`):** `origin/main:operativa_seguimiento.py` contenía una contraseña de aplicación de Gmail en texto plano. El archivo fue eliminado del árbol activo en `consolidacion/fase1-blindaje-2026-11-17` y resguardado sin exposición pública, pero **el secreto sigue en el historial de GitHub**.
- **Acción obligatoria del propietario:** Revocar esa contraseña de aplicación en la cuenta de Google correspondiente.

### INC-011 — Entorno Local Windows y Versiones
- **Estado:** `RESOLVED`
- **Detalle:** La máquina carecía de `python` y `git` (existían bytecodes `.pyc` de Python 3.13 en el backup del 12-nov). Se instaló `Python 3.11.9` y `MinGit 2.56.1` en ámbito de usuario, creando `.venv` aislado con todas las dependencias de `requirements.txt` + `pytest==9.2.0` (`31/31` tests pasando en Fase 1.5).

---

## Conteo Verificado por Estado (`2026-11-17`)
- `OPEN`: **6** (`INC-001`, `INC-002`, `INC-003`, `INC-004`, `INC-008`, `INC-009`)
- `MITIGATED`: **2** (`INC-005`, `INC-010`)
- `PENDING VALIDATION`: **1** (`INC-007`)
- `RESOLVED`: **2** (`INC-006`, `INC-011`)
- **Total:** **11**

### Historial de Correcciones Documentales
- **`2026-11-17` (Revisión CP-001):** Validada la consistencia 1:1 de los 11 estados individuales con la tabla resumen (`OPEN=6`, `MITIGATED=2`, `PENDING VALIDATION=1`, `RESOLVED=2`).
