# KNOWLEDGE_BASE — Procedimientos Técnicos Reutilizables (SCDIT)

Biblioteca de soluciones comprobadas y patrones de ingeniería extraídos durante el desarrollo de PRAETOR Intelligence.  
Cada entrada separa **procedimientos generales reutilizables** (aplicables a Kiosk Drive-Thru, GODSEYE y nuevos SaaS) de los detalles específicos de PRAETOR.

---

## Índice de Procedimientos

1. [KB-001: Diagnóstico y Resolución de Split-Brain DNS (Multi-Nube)](#kb-001)
2. [KB-002: Idempotencia en Parches HTML/GTM en Arranque](#kb-002)
3. [KB-003: Blindaje Fail-Closed de Endpoints y Descargas Pagadas](#kb-003)
4. [KB-004: Protección SSRF en Escáneres Web (DNS + Redirecciones HTTP)](#kb-004)
5. [KB-005: Medición de Conversiones Sin Fuga de PII ni Capability Tokens](#kb-005)
6. [KB-006: Control de Privacidad en Repositorios Públicos con Activos Comerciales](#kb-006)

---

<a id="kb-001"></a>
### KB-001: Diagnóstico y Resolución de Split-Brain DNS (Multi-Nube)
- **Problema:** Una misma URL responde rápido o lento de forma intermitente, o muestra versiones distintas de contenido/precios según la petición.
- **Contexto:** Migración parcial entre proveedores cloud (ej. GCP Cloud Run $\rightarrow$ Render) donde quedan registros `A` antiguos en el DNS.
- **Diagnóstico:** Ejecutar `Resolve-DnsName <dominio> -Type A` y probar cada IP directamente con `curl.exe --resolve <dominio>:443:<IP> -D - https://<dominio>/status`.
- **Causa:** Múltiples registros `A` apuntando a proveedores distintos provocan DNS Round-Robin entre despliegues desincronizados.
- **Solución:** Identificar qué proveedor sirve el código actualizado y TLS válido, verificar endpoints críticos en esa IP y retirar las IPs obsoletas manteniendo el registro `TXT` de verificación y correo.
- **Verificación:** `Resolve-DnsName` devuelve únicamente la IP objetivo; `N` repeticiones (`curl.exe`) devuelven las mismas cabeceras `Server` y versión.
- **Aplicabilidad:** Universal (cualquier dominio migrado entre Vercel, Render, Cloud Run o Cloudflare).

<a id="kb-002"></a>
### KB-002: Idempotencia en Parches HTML/GTM en Arranque
- **Problema:** Google Tag Manager (`<script>`) aparece inyectado 2 o más veces en `<head>`.
- **Contexto:** Scripts de arranque (`pricing_patch.py`) que modifican plantillas HTML en tiempo de ejecución.
- **Causa:** La condición de guarda buscaba la URL completa (`googletagmanager.com/gtm.js?id=GTM-XXXX`), pero el snippet oficial construye la URL concatenando `'+i+dl'`, por lo que la condición siempre daba verdadero en cada import/reinicio.
- **Solución:** Verificar la presencia del ID de contenedor (`f"'{GTM_ID}'"`) o del dominio base (`googletagmanager.com/gtm.js`), deduplicar bloques repetidos con regex y preferir plantillas estáticas limpias bajo `if __name__ == '__main__':`.
- **Verificación:** Test automatizado que confirma `len(re.findall(r"gtm\.js\?id=", html)) == 1` y que ejecutar el parche por segunda vez retorna `False` (`sin cambios`).
- **Aplicabilidad:** Cualquier app Flask/FastAPI con inyección de scripts de analítica o SEO.

<a id="kb-003"></a>
### KB-003: Blindaje Fail-Closed de Endpoints y Descargas Pagadas
- **Problema:** Endpoints administrativos o de descarga quedan accesibles si falta una variable de entorno o si un usuario conoce el ID antes de pagar.
- **Solución:**
  1. Eliminar placeholders inseguros (`sk_test_placeholder`, `whsec_placeholder`); si falta el secreto, devolver `503 Service Unavailable`.
  2. Comparar tokens con `hmac.compare_digest` y rechazar tokens por query string.
  3. Usar UUID completo (`uuid.uuid4().hex`, 128 bits) para recursos privados y exigir `status == 'paid'` en `/success/<id>` y `/download/<id>`.
- **Verificación:** Ejecutar `pytest` con todas las variables de entorno vacías (`""`) verificando respuestas `503`/`401`/`403`/`404`.
- **Aplicabilidad:** PRAETOR, Kiosk Drive-Thru y cualquier SaaS con Stripe/webhooks.

<a id="kb-004"></a>
### KB-004: Protección SSRF en Escáneres Web (DNS + Redirecciones HTTP)
- **Problema:** Un usuario malicioso introduce `127.0.0.1`, `169.254.169.254` o un dominio con redirección `302` hacia metadata cloud interna.
- **Solución:** Validar sintaxis del dominio, resolver DNS manualmente rechazando cualquier IP donde `not ip.is_global` o sea privada/loopback/link-local/reservada, y desactivar redirecciones automáticas (`allow_redirects=False`) revalidando cada salto `Location`.
- **Verificación:** Tests unitarios con mocks de `socket.getaddrinfo` y respuestas `302` hacia `169.254.169.254`.
- **Aplicabilidad:** Cualquier herramienta OSINT/EASM (PRAETOR, GODSEYE) o webhook saliente.

<a id="kb-005"></a>
### KB-005: Medición de Conversiones Sin Fuga de PII ni Capability Tokens
- **Problema:** Contabilizar compras falsas al visitar `/success` o filtrar emails, dominios o tokens de descarga en Google Analytics vía `dataLayer` o `page_location`.
- **Solución:** Renderizar la página de éxito únicamente cuando el backend confirme `status == 'paid'`; dedup en cliente con `sessionStorage`; no enviar email/dominio en `dataLayer` ni en query params de `success_url`; y evitar exponer capability URLs en `page_location` hacia herramientas de analítica de terceros.
- **Aplicabilidad:** Todos los embudos con Stripe Checkout + GTM/GA4.

<a id="kb-006"></a>
### KB-006: Control de Privacidad en Repositorios Públicos con Activos Comerciales
- **Problema:** Datos de prospectos (PII), contratos o scripts con credenciales quedan en un repositorio público de GitHub.
- **Solución:** Mover activos comerciales a una bóveda local aislada fuera del árbol Git (`praetor-commercial-vault`), reforzar `.gitignore`, revocar inmediatamente cualquier secreto que haya estado en el historial público, y mantener scripts parametrizados leyendo rutas y credenciales desde variables de entorno.
- **Aplicabilidad:** Todos los repositorios públicos del ecosistema.
