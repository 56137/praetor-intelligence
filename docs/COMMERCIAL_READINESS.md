# Estado de Preparación Comercial (`COMMERCIAL_READINESS.md`)

> **Producto prioritario:** `PRAETOR External Exposure Audit — EXPRESS ($2,999 MXN)`  
> **Rama:** `fix/monetization-readiness-2026-11-22` (local, pendiente de staging)

## Control de Salida Comercial (`5 / 8`)

- `[x]` **Auditoría técnica completa:** Arquitectura, módulos, dependencias y riesgos documentados en modo `READ-ONLY`.
- `[ ]` **Stripe y pagos verificados:** Lógica probada con mocks locales (cuarentena, idempotencia, fail-closed); pendiente prueba **Stripe Test** en staging.
- `[x]` **Motor de análisis validado:** Separación `apex`/`www`, registro pasivo de `403`/WAF y distinción fallo TLS vs SSL expirado implementados.
- `[x]` **Reportes profesionales:** PDF en español corporativo de 1 página para Express con recomendaciones por proveedor MX.
- `[x]` **Seguridad revisada:** SSRF, auth *fail-closed*, `HOME=/tmp` en `Dockerfile`, `NO_INDEX=true`, `REQUIRE_DATABASE=true` y cuarentena sin pérdida de eventos.
- `[x]` **Pruebas de regresión:** Suite local aprobada (`unittest discover -s tests -v`), cubriendo `express`, bloqueo de `pro`/`corporate`/`monitoring`, cuarentena, SMTP, `NO_INDEX` y `REQUIRE_DATABASE`.
- `[ ]` **Staging operativo:** Pendiente creación de PostgreSQL independiente y servicio `praetor-backend-staging` en Render.
- `[ ]` **Primer paquete comercial entregable:** `EXPRESS ($2,999 MXN)` listo para venta asistida; pendiente validación E2E en staging para autoservicio web.

## Estado por Paquete
| Paquete | Precio | Estado Comercial Actual |
| :--- | :--- | :--- |
| **EXPRESS** | `$2,999 MXN` | **Habilitado** (prioridad de validación en staging) |
| **PRO** | `$6,999 MXN` | **Bloqueado temporalmente en backend (`403`)** hasta validar Express y profundidad Pro |
| **CORPORATE** | `$10,999 MXN` | **Bloqueado temporalmente en backend (`403`)** |
| **VIGILANCIA (`monitoring`)** | `$3,999 MXN/mes` | **Bloqueado temporalmente en backend (`403`)** |
