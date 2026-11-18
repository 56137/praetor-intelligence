# DEVELOPMENT_METRICS — PRAETOR Intelligence

**Fecha de corte:** `2026-11-17`  
**Rama:** `consolidacion/fase1-blindaje-2026-11-17`

---

## 1. Métricas de Código y Control de Versiones (`FACT`)

| Métrica | Valor Medido | Fuente |
| :--- | :---: | :--- |
| **Archivos modificados/añadidos/eliminados vs. `origin/main`** | `54` (`8 A`, `20 M`, `26 D`) | `git diff --name-status origin/main` |
| **Errores de formato (`git diff --check` / `--cached --check`)** | `0` (`Exit 0`) | Git CLI |
| **Compilación Python (`compileall`)** | `Exit 0` (7 módulos principales) | Python `3.11.9` |
| **Documentos SCDIT creados** | `8` (incluye `CP-DISPONIBILIDAD-2026-11-17.md`) | `docs/development/` |
| **Respaldos locales verificados** | `3` directorios (`77`, `76`, `12` archivos) | SHA-256 verificados |

---

## 2. Cobertura de Pruebas Automatizadas (Ejecutadas en Fase 1.5 — `FACT`)

*(Nota: Las 35 pruebas listadas abajo corresponden a la ejecución completa realizada al cierre de la **Fase 1.5**, antes de la creación de los documentos SCDIT. Durante la creación y corrección de `CP-001` no se modificó código fuente).*

| Suite de Pruebas | Pruebas | Estado | Tiempo | Notas |
| :--- | :---: | :---: | :---: | :--- |
| `tests/test_auth_security.py` | `10` | `10 PASSED` | — | Fail-closed, `/status` limpio, `/download` y `/success` |
| `tests/test_checkout_session.py` | `5` | `5 PASSED` | — | Checkout dinámico, planes, SSRF pre-Stripe, E2E mock |
| `tests/test_security_and_persistence.py` | `10` | `10 PASSED` | — | SSRF DNS/redirects, SMTP, PDF íntegro, PostgreSQL |
| `tests/test_seo_and_analytics.py` | `6` | `6 PASSED` | — | Canonical, hreflang, sitemap, GTM único, JSON-LD, eventos |
| **Total PRAETOR Intelligence (`pytest`)** | **`31`** | **`31 PASSED`** | **`1.81s`** | Ejecutado con secretos vacíos en `.venv` |
| **PRAETOR Asset Intelligence v2.2 (`pytest`)** | **`4`** | **`4 PASSED`** | **`0.25s`** | Repo hermano `praetor-asset-audit-demo` |
| **Total Ecosistema PRAETOR** | **`35`** | **`35 PASSED`** | **`2.06s`** | **100% reproducible localmente** |

---

## 3. Línea Base de Rendimiento en Producción (`FACT` — `N = 7` repeticiones, `2026-11-17`)

| Origen | Endpoint | TTFB Mediana (`P50`) | TTFB `P90` | Total Mediana (`P50`) | HTTP Status |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Render (`216.24.57.1`)** | `GET /` | `0.568s` | `0.822s` | `0.577s` | `200` *(Cold start >30s si inactivo)* |
| **Render (`216.24.57.1`)** | `GET /en/` | `0.202s` | `0.954s` | `0.204s` | `200` |
| **Render (`216.24.57.1`)** | `GET /status` | `0.176s` | `2.004s` | `0.176s` | `200` |
| **GCP Cloud Run (`216.239.34.21`)** | `GET /` | `0.180s` | `0.569s` | `0.199s` | `200` *(Imagen obsoleta ago-2026)* |
| **GCP Cloud Run (`216.239.34.21`)** | `GET /en/` | `0.193s` | `0.651s` | `0.198s` | `200` *(Precio viejo `$1,900`)* |
| **GCP Cloud Run (`216.239.34.21`)** | `GET /status` | `0.207s` | `0.566s` | `0.208s` | **`500 Internal Server Error`** |

---

## 4. Registro de Incidentes (`INCIDENT_LOG.md`)

| Estado | Cantidad | IDs |
| :--- | :---: | :--- |
| `OPEN` | `6` | `INC-001`, `INC-002`, `INC-003`, `INC-004`, `INC-008`, `INC-009` |
| `MITIGATED` | `2` | `INC-005`, `INC-010` |
| `PENDING VALIDATION` | `1` | `INC-007` |
| `RESOLVED` | `2` | `INC-006`, `INC-011` |
| **Total Incidentes Rastreados** | **`11`** | **Consistente 1:1 con `INCIDENT_LOG.md`** |

---

### Historial de Correcciones Documentales
- **`2026-11-17` (Revisión CP-001):** Corregido el conteo de incidentes (`OPEN=6`, `MITIGATED=2`, `PENDING VALIDATION=1`, `RESOLVED=2`, `Total=11`) y aclarada la atribución de las 35 pruebas a la Fase 1.5.
