# Problemas Conocidos y Riesgos Pendientes (`KNOWN_ISSUES.md`)

Estado actualizado sobre la rama local `fix/monetization-readiness-2026-11-22`.

| Prioridad | ID | Problema / Riesgo | Estado | Mitigación / Siguiente Paso |
| :--- | :--- | :--- | :--- | :--- |
| **`P0`** | `KI-01` | Brecha entre rama local `fix/monetization-readiness-2026-11-22` y producción (`origin/main` del 18 nov 2026). | Abierto | Validar primero en entorno aislado de **staging** antes de autorizar merge a `main`. |
| **`P0`** | `KI-02` | Ausencia de pruebas ejecutadas contra una instancia real de PostgreSQL (`webhook_quarantine` y `leads` probados solo con mocks/JSON). | Abierto | Validar en staging con `REQUIRE_DATABASE=true` y PostgreSQL independiente. |
| **`P0`** | `KI-03` | Variables de entorno reales (`STRIPE_*`, `DATABASE_URL`, `GMAIL_*`) no verificadas en vivo en Render. | `UNKNOWN` en prod | Verificar `GET /status` (`config_checks`) primero en staging y luego en producción tras despliegue autorizado. |
| **`P1`** | `KI-04` | Sin `DATABASE_URL`, el fallback JSON (`webhook_quarantine.json`, `leads.json`) es efímero en contenedores y usa escritura directa sin `os.replace`. | Mitigado en staging (`REQUIRE_DATABASE=true`) | Mantener `DATABASE_URL` obligatorio en staging y producción. |
| **`P2`** | `KI-05` | Colisión simultánea de dos requests con distinto `event_id` y mismo `session_id` en `webhook_quarantine` arroja `UniqueViolation` (`500`) antes de resolverse en el reintento de Stripe (`200`). | Conocido | No genera duplicados; opcionalmente migrar a `INSERT ... ON CONFLICT DO NOTHING` si aumenta concurrencia. |
| **`P2`** | `KI-06` | `plan="monitoring"` no está mapeado en `scan_target.py` (`pro`/`corporate`). | Bloqueado | Mantener `monitoring`, `pro` y `corporate` deshabilitados hasta validar cada nivel en staging. |
| **`P3`** | `KI-07` | Cold-start de `15–30s` en Render `plan: free` y `ResourceWarning` menores de archivos en `unittest`. | Conocido | Evaluar instancia siempre activa antes de tráfico pagado continuo. |
| **`P4`** | `KI-08` | Sin endpoint/notificación administrativa para revisar `webhook_quarantine` desde UI. | Pospuesto | Revisión manual directa vía PostgreSQL mientras se valida Express. |
