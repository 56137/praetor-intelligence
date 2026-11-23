import argparse
import ipaddress
import json
import re
import socket
import ssl
import sys
from datetime import datetime, timezone, timedelta
from urllib.parse import urljoin, urlparse

import dns.exception
import dns.resolver
import requests
import whois
import urllib3
from dateutil.parser import parse as parse_date

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ── crt.sh Certificate Transparency lookup ─────────────────────────────────

def enumerate_subdomains_ct(domain: str, timeout: float = 15.0, retries: int = 2) -> dict:
    """
    Queries crt.sh for subdomains registered via Certificate Transparency logs.
    Returns {"subdomains": [...], "error": None|str}
    Only reads public certificate records — never touches the target server.

    crt.sh is notoriously slow/flaky, so we retry on timeout. DNS-based
    enumerate_subdomains() remains the always-available fallback.
    """
    result = {"subdomains": [], "error": None}
    url = f"https://crt.sh/?q=%.{domain}&output=json"
    last_error = None
    for attempt in range(retries):
        try:
            resp = requests.get(url, timeout=timeout, headers={"User-Agent": "PRAETOR-Scanner/1.0"})
            resp.raise_for_status()
            entries = resp.json()
            seen = set()
            for entry in entries:
                name = entry.get("name_value", "")
                for sub in name.splitlines():
                    sub = sub.strip().lower().lstrip("*.")
                    if sub and sub != domain and sub.endswith(f".{domain}") and sub not in seen:
                        seen.add(sub)
            result["subdomains"] = sorted(seen)
            return result
        except Exception as exc:
            last_error = str(exc)
            continue
    result["error"] = f"crt.sh unavailable after {retries} attempts: {last_error}"
    return result


# ── CVE lookup via NVD API ──────────────────────────────────────────────────

_VERSION_RE = re.compile(r"(\d+\.\d+(?:\.\d+)*)")
_SKIP_BANNERS = {"cloudflare", "github.com", "fastly", "amazonaws"}

def _extract_version_from_banner(server_header: str | None, powered_header: str | None) -> dict | None:
    """Returns {"product": ..., "version": ...} or None if no actionable banner."""
    for header in [server_header, powered_header]:
        if not header:
            continue
        lower = header.lower()
        if any(skip in lower for skip in _SKIP_BANNERS):
            return None
        m = _VERSION_RE.search(header)
        if m:
            product = re.split(r"[/\s]", header)[0]
            return {"product": product, "version": m.group(1)}
    return None


def lookup_cves(server_header: str | None, powered_header: str | None,
                nvd_api_key: str | None = None, timeout: float = 8.0) -> dict:
    """
    Queries NVD for CVEs matching the detected server software version.
    Returns {"banner": ..., "cves": [...], "note": ..., "error": None|str}

    IMPORTANT: Banner-based CVE matching is indicative, not conclusive.
    A server may expose an old version string yet have backported patches.
    The caller MUST surface the "REQUIRES MANUAL VERIFICATION" disclaimer in reports.
    """
    result = {"banner": None, "cves": [], "note": None, "error": None}

    info = _extract_version_from_banner(server_header, powered_header)
    if not info:
        result["note"] = "Server does not expose a version string — CVE matching not possible."
        return result

    result["banner"] = f"{info['product']}/{info['version']}"
    keyword = f"{info['product']} {info['version']}"

    try:
        headers = {"User-Agent": "PRAETOR-Scanner/1.0"}
        if nvd_api_key:
            headers["apiKey"] = nvd_api_key
        url = "https://services.nvd.nist.gov/rest/json/cves/2.0"
        params = {"keywordSearch": keyword, "resultsPerPage": 10}
        resp = requests.get(url, params=params, headers=headers, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        cves = []
        for item in data.get("vulnerabilities", []):
            cve = item.get("cve", {})
            cve_id = cve.get("id", "")
            descriptions = cve.get("descriptions", [])
            desc = next((d["value"] for d in descriptions if d.get("lang") == "en"), "")
            metrics = cve.get("metrics", {})
            severity = "UNKNOWN"
            cvss_score = None
            for key in ["cvssMetricV31", "cvssMetricV30", "cvssMetricV2"]:
                metric_list = metrics.get(key, [])
                if metric_list:
                    cvss_data = metric_list[0].get("cvssData", {})
                    severity = cvss_data.get("baseSeverity", "UNKNOWN")
                    cvss_score = cvss_data.get("baseScore")
                    break
            cves.append({"id": cve_id, "severity": severity, "score": cvss_score, "description": desc[:200]})
        severity_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "UNKNOWN": 4}
        cves.sort(key=lambda c: (severity_order.get(c["severity"], 4), -(c["score"] or 0)))
        result["cves"] = cves
        result["note"] = (
            "REQUIRES MANUAL VERIFICATION — version detected from HTTP banner. "
            "Backported patches may fix these CVEs even if the version string matches."
        )
    except Exception as exc:
        result["error"] = str(exc)

    return result

DEFAULT_SUBDOMAINS = [
    "www", "mail", "smtp", "api", "admin", "portal", "secure", "vpn",
    "webmail", "blog", "dev", "test", "beta", "m", "cdn", "ns1", "ns2",
    "ftp", "shop", "support", "docs", "status", "gateway", "services"
]

TECH_PATTERNS = [
    (r"wordpress|wp-content|wp-includes", "WordPress"),
    (r"shopify", "Shopify"),
    (r"woocommerce", "WooCommerce"),
    (r"drupal", "Drupal"),
    (r"joomla", "Joomla"),
    (r"wix.com|wixstatic.com", "Wix"),
    (r"squarespace", "Squarespace"),
    (r"cloudflare", "Cloudflare"),
    (r"google-analytics|gtag\(|ga\(", "Google Analytics"),
    (r"hubspot", "HubSpot"),
    (r"next\.js|nextjs|nextstatic", "Next.js"),
    (r"react", "React"),
    (r"angular", "Angular"),
    (r"vue\.js|vue", "Vue.js"),
    (r"django", "Django"),
    (r"flask", "Flask"),
    (r"express", "Express.js"),
    (r"asp\.net|microsoft-iis", "ASP.NET / IIS"),
    (r"nginx", "NGINX"),
    (r"apache", "Apache"),
    (r"php", "PHP"),
    (r"ruby on rails|rails", "Ruby on Rails"),
    (r"square\.site", "Square"),
    (r"geniuslink|tawk\.to|zendesk|intercom", "Third-party widget")
]

OBSOLETE_TECHS = {
    "WordPress",
    "Drupal",
    "Joomla",
    "ASP.NET / IIS",
    "PHP",
    "Apache"
}


class SSRFBlockedError(ValueError):
    """Raised when a target domain or redirect resolves to a non-public IP or reserved host."""


_RESERVED_TLDS = {"localhost", "local", "internal", "lan", "arpa", "invalid", "test", "onion"}


def _is_valid_domain(domain: str) -> bool:
    if not domain or not isinstance(domain, str):
        return False
    domain = domain.strip().lower().rstrip(".")
    if len(domain) > 253:
        return False
    try:
        ipaddress.ip_address(domain)
        return False
    except ValueError:
        pass
    pattern = r"^(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[A-Za-z]{2,}$"
    if re.match(pattern, domain) is None:
        return False
    tld = domain.rsplit(".", 1)[-1].lower()
    if tld in _RESERVED_TLDS:
        return False
    return True


def _is_public_ip(ip_str: str) -> bool:
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return bool(
        ip_obj.is_global
        and not (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        )
    )


def resolve_and_validate_domain(domain: str) -> list[str]:
    """
    Validate domain syntax and verify that every DNS-resolved IP address is public/global.
    Raises SSRFBlockedError if the domain is invalid, reserved, or resolves to any non-public IP.
    Raises socket.gaierror if DNS resolution fails.
    """
    clean_domain = (domain or "").strip().lower().rstrip(".")
    if not _is_valid_domain(clean_domain):
        raise SSRFBlockedError(f"Invalid or reserved domain blocked: {domain}")

    ips: list[str] = []
    try:
        infos = socket.getaddrinfo(clean_domain, None)
        for entry in infos:
            sockaddr = entry[4]
            if sockaddr and sockaddr[0]:
                ip_candidate = sockaddr[0].split("%", 1)[0]
                if ip_candidate not in ips:
                    ips.append(ip_candidate)
    except socket.gaierror:
        # Fall back to gethostbyname in case unit tests only patched gethostbyname
        fallback_ip = socket.gethostbyname(clean_domain)
        if fallback_ip:
            ips.append(fallback_ip)

    if not ips:
        fallback_ip = socket.gethostbyname(clean_domain)
        if fallback_ip:
            ips.append(fallback_ip)

    if not ips:
        raise socket.gaierror(f"No IP addresses resolved for {clean_domain}")

    for ip_str in ips:
        if not _is_public_ip(ip_str):
            raise SSRFBlockedError(
                f"SSRF protection: {clean_domain} resolves to non-public IP {ip_str}"
            )

    return ips


def _normalize_whois_value(value):
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if v]
    if value is None:
        return None
    return str(value)


def query_whois(domain: str, timeout: float = 5.0) -> dict:
    result = {
        "domain_name": None,
        "registrar": None,
        "creation_date": None,
        "expiration_date": None,
        "name_servers": [],
        "emails": [],
        "status": None,
        "raw": None,
        "error": None
    }
    try:
        record = whois.whois(domain, timeout=timeout)
        result["domain_name"] = _normalize_whois_value(record.domain_name)
        result["registrar"] = _normalize_whois_value(record.registrar)
        result["creation_date"] = _normalize_whois_value(record.creation_date)
        result["expiration_date"] = _normalize_whois_value(record.expiration_date)
        result["name_servers"] = _normalize_whois_value(record.name_servers) or []
        result["emails"] = _normalize_whois_value(record.emails) or []
        result["status"] = _normalize_whois_value(record.status)
        result["raw"] = str(record.text)[:4000] if hasattr(record, "text") else None
    except Exception as exc:
        result["error"] = str(exc)
    return result


def query_ssl(domain: str, timeout: float = 5.0) -> dict:
    result = {
        "subject": None,
        "issuer": None,
        "not_before": None,
        "not_after": None,
        "subject_alt_names": [],
        "protocol": None,
        "cipher": None,
        "error": None
    }
    try:
        resolve_and_validate_domain(domain)
        context = ssl.create_default_context()
        with socket.create_connection((domain, 443), timeout=timeout) as sock:
            with context.wrap_socket(sock, server_hostname=domain) as ssock:
                cert = ssock.getpeercert()
                result["protocol"] = ssock.version()
                result["cipher"] = ssock.cipher()[0]
                subject = cert.get("subject", [])
                issuer = cert.get("issuer", [])
                result["subject"] = ", ".join([item[0][1] for item in subject if item and item[0][0] == "commonName"])
                result["issuer"] = ", ".join([item[0][1] for item in issuer if item and item[0][0] == "commonName"])
                result["not_before"] = cert.get("notBefore")
                result["not_after"] = cert.get("notAfter")
                san = cert.get("subjectAltName", [])
                result["subject_alt_names"] = [value for _, value in san]
    except SSRFBlockedError:
        raise
    except Exception as exc:
        result["error"] = str(exc)
    return result


def _validate_http_target_url(target_url: str) -> None:
    """Validate that a target or redirect URL uses http/https and resolves only to public IPs."""
    parsed = urlparse(target_url)
    if parsed.scheme not in ("http", "https"):
        raise SSRFBlockedError(f"Unsupported URL scheme blocked: {parsed.scheme}")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise SSRFBlockedError("Missing hostname in URL")
    resolve_and_validate_domain(host)


def format_ssl_error_executive(raw_error: str) -> tuple[str, str]:
    """Translate raw Python/OpenSSL exceptions into executive Spanish while keeping clean evidence."""
    raw = (raw_error or "").strip()
    # Strip internal CPython source location suffixes like "(_ssl.c:1006)"
    clean_evidence = re.sub(r"\s*\(_ssl\.c:\d+\)", "", raw).strip()
    lower = clean_evidence.lower()

    if "handshake" in lower or "sslv3_alert" in lower or "tlsv1_alert" in lower:
        summary = (
            "El servidor en el puerto 443 rechazó la negociación segura SSL/TLS "
            "(fallo de handshake TLS). Esto impide conexiones HTTPS directas hacia este nombre de host."
        )
    elif "timed out" in lower or "timeout" in lower:
        summary = "Tiempo de espera agotado al intentar establecer la conexión SSL/TLS en el puerto 443."
    elif "refused" in lower:
        summary = "El puerto 443 rechazó la conexión entrante (servicio HTTPS no disponible en este host)."
    elif "expired" in lower or "certificate_verify_failed" in lower or "hostname mismatch" in lower:
        summary = "El certificado SSL/TLS presentado no superó la verificación de vigencia, cadena de confianza o nombre de host."
    else:
        summary = "No fue posible completar la negociación SSL/TLS en el puerto 443."

    return summary, clean_evidence


def _detect_mx_provider(mx_list: list) -> dict | None:
    """Identify the email provider from MX hostnames without guessing unverified records."""
    exchanges = [
        (r.get("exchange") or "").strip().lower()
        for r in (mx_list or [])
        if isinstance(r, dict) and r.get("exchange")
    ]
    if not exchanges:
        return None

    joined = " ".join(exchanges)
    if "google.com" in joined or "googlemail.com" in joined:
        return {
            "name": "Google Workspace",
            "action": "Publique un registro TXT SPF en su DNS autorizando a Google Workspace (p. ej. include:_spf.google.com) según su consola de administración.",
        }
    if "outlook.com" in joined or "protection.outlook.com" in joined:
        return {
            "name": "Microsoft 365",
            "action": "Publique un registro TXT SPF en su DNS autorizando a Microsoft 365 (include:spf.protection.outlook.com) y valide sus remitentes.",
        }
    if "carrierzone.com" in joined:
        return {
            "name": "CarrierZone",
            "action": f"Se detectaron servidores MX en CarrierZone ({', '.join(exchanges[:2])}). Solicite a su proveedor CarrierZone el parámetro include exacto de su clúster para publicarlo en el registro TXT SPF.",
        }
    if "alestra.net.mx" in joined:
        return {
            "name": "Alestra",
            "action": f"Se detectaron servidores MX en Alestra ({', '.join(exchanges[:2])}). Solicite a Alestra las direcciones IP o el registro include autorizado para integrarlo en su registro TXT SPF.",
        }
    if "zoho.com" in joined or "zoho.eu" in joined:
        return {
            "name": "Zoho Mail",
            "action": "Publique un registro TXT SPF en su DNS autorizando los servidores de Zoho Mail (p. ej. include:zoho.com según su región).",
        }
    if "secureserver.net" in joined:
        return {
            "name": "GoDaddy / SecureServer",
            "action": f"Se detectaron servidores MX en GoDaddy/SecureServer ({', '.join(exchanges[:2])}). Publique el registro TXT SPF con los servidores autorizados por su proveedor.",
        }

    return {
        "name": exchanges[0],
        "action": f"Se detectaron servidores MX ({', '.join(exchanges[:2])}). Publique un registro TXT SPF en su DNS autorizando únicamente esos servidores y sus plataformas de envío legítimas.",
    }


def fetch_http_info(domain: str, timeout: float = 5.0, max_redirects: int = 5) -> dict:
    info = {
        "url": None,
        "status_code": None,
        "headers": {},
        "server": None,
        "x_powered_by": None,
        "content_type": None,
        "title": None,
        "title_note": None,
        "access_limited": False,
        "html": None,
        "redirect_chain": [],
        "error": None
    }
    resolve_and_validate_domain(domain)
    headers = {"User-Agent": "PRAETOR-Scanner/1.0"}
    last_error = None
    all_redirects = []
    for scheme in ["https", "http"]:
        try:
            current_url = f"{scheme}://{domain}"
            response = None
            for _hop in range(max_redirects + 1):
                _validate_http_target_url(current_url)
                response = requests.get(
                    current_url,
                    headers=headers,
                    timeout=timeout,
                    allow_redirects=False,
                    verify=False,
                )
                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("Location")
                    all_redirects.append({"url": current_url, "status_code": response.status_code, "location": location})
                    if not location:
                        break
                    current_url = urljoin(current_url, location)
                    continue
                break
            else:
                info["redirect_chain"] = all_redirects
                info["error"] = "Too many HTTP redirects."
                return info

            if response is None:
                continue

            info["redirect_chain"] = all_redirects
            info["url"] = response.url or current_url
            info["status_code"] = response.status_code
            info["headers"] = {k: v for k, v in response.headers.items()}
            info["server"] = response.headers.get("Server")
            info["x_powered_by"] = response.headers.get("X-Powered-By")
            info["content_type"] = response.headers.get("Content-Type")
            text = response.text
            info["html"] = text
            if response.status_code in (401, 403, 429, 451):
                info["access_limited"] = True
                info["title"] = None
                info["title_note"] = (
                    f"Acceso restringido por servidor o WAF (HTTP {response.status_code}); "
                    "no se capturó el título real del sitio."
                )
            else:
                title_match = re.search(r"<title>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
                if title_match:
                    info["title"] = title_match.group(1).strip()
            return info
        except SSRFBlockedError:
            raise
        except requests.RequestException as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            continue
    info["redirect_chain"] = all_redirects
    info["error"] = f"Unable to retrieve HTTP page ({last_error})." if last_error else "Unable to retrieve HTTP page."
    return info


def detect_technologies(headers: dict, html: str) -> list:
    detected = set()
    text = (html or "").lower()
    for pattern, label in TECH_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            detected.add(label)
    server_header = (headers.get("Server", "") or "").lower()
    powered_header = (headers.get("X-Powered-By", "") or "").lower()
    for pattern, label in TECH_PATTERNS:
        if re.search(pattern, server_header, re.IGNORECASE) or re.search(pattern, powered_header, re.IGNORECASE):
            detected.add(label)
    if not detected:
        detected.add("Unknown/Not detected")
    return sorted(detected)


def compute_risk_score(report: dict) -> dict:
    score = 0
    components = []

    if not report.get("spf"):
        score += 20
        components.append({"issue": "Registro SPF no configurado", "points": 20})

    if not report.get("dmarc"):
        score += 20
        components.append({"issue": "Política DMARC no configurada", "points": 20})

    ssl_info = report.get("ssl", {}) or {}
    ssl_error = ssl_info.get("error")
    ssl_issue_label = None
    if ssl_error:
        www_ssl = (report.get("www") or {}).get("ssl") or {}
        if www_ssl and not www_ssl.get("error") and www_ssl.get("not_after"):
            ssl_issue_label = "Fallo de negociación SSL/TLS en dominio raíz (www operativo)"
        else:
            ssl_issue_label = "Fallo de negociación SSL/TLS en el dominio"
    else:
        not_after = ssl_info.get("not_after")
        if not_after:
            try:
                expiration = parse_date(not_after)
                if expiration < datetime.now(timezone.utc):
                    ssl_issue_label = "Certificado SSL vencido"
                elif expiration - datetime.now(timezone.utc) < timedelta(days=30):
                    ssl_issue_label = "Certificado SSL próximo a vencer (< 30 días)"
            except Exception:
                ssl_issue_label = None
    if ssl_issue_label:
        score += 40
        components.append({"issue": ssl_issue_label, "points": 40})

    obsolete = [tech for tech in report.get("technologies", []) if tech in OBSOLETE_TECHS]
    if obsolete:
        score += 15
        components.append({"issue": "Tecnologías heredadas o expuestas detectadas", "points": 15, "technologies": obsolete})

    if score >= 60:
        level = "High"
    elif score >= 30:
        level = "Medium"
    else:
        level = "Low"

    report["risk_score"] = score
    report["risk_level"] = level
    report["risk_components"] = components
    
    # Generate recommendations
    report["recommendations"] = generate_recommendations(report)
    
    return report


def generate_recommendations(report: dict) -> list:
    """Generate actionable recommendations in corporate Spanish based on verified scan findings."""
    recommendations = []
    domain = report.get("domain") or "sudominio.com"
    mx_provider = _detect_mx_provider(report.get("mx") or [])

    if not report.get("spf"):
        spf_action = (
            mx_provider["action"]
            if mx_provider
            else "Agregue un registro TXT SPF en su DNS autorizando exclusivamente sus servidores de correo."
        )
        recommendations.append({
            "type": "High",
            "title": "Configurar registro SPF",
            "description": (
                f"El dominio {domain} no cuenta con un registro SPF publicado. "
                "Esto permite que terceros envíen correos suplantando su identidad corporativa."
            ),
            "action": spf_action,
        })

    if not report.get("dmarc"):
        recommendations.append({
            "type": "High",
            "title": "Implementar política DMARC",
            "description": (
                f"No se detectó política DMARC en _dmarc.{domain}. "
                "Sin DMARC, los servidores receptores no tienen instrucción formal para rechazar correos suplantados."
            ),
            "action": (
                f"Publique un registro TXT en _dmarc.{domain} comenzando con monitoreo "
                "(v=DMARC1; p=none;) y avance progresivamente a p=quarantine o p=reject."
            ),
        })

    ssl_info = report.get("ssl", {}) or {}
    www_ssl = (report.get("www") or {}).get("ssl") or {}
    if ssl_info.get("error"):
        exec_msg, clean_evidence = format_ssl_error_executive(ssl_info.get("error"))
        if www_ssl and not www_ssl.get("error") and www_ssl.get("not_after"):
            desc = (
                f"{exec_msg} En contraste, www.{domain} sí presentó un certificado válido "
                f"(evidencia técnica en dominio raíz: {clean_evidence})."
            )
            action = (
                f"Configure el certificado SSL/TLS y el virtual host HTTPS para el dominio raíz {domain} "
                f"(o habilite redirección HTTPS hacia www.{domain})."
            )
        else:
            desc = f"{exec_msg} (evidencia técnica: {clean_evidence})."
            action = (
                f"Revise la configuración SSL/TLS en el servidor web o balanceador del puerto 443 para {domain} "
                "y verifique que el certificado y los protocolos TLS modernos estén habilitados."
            )
        recommendations.append({
            "type": "High",
            "title": "Corregir negociación SSL/TLS en dominio raíz",
            "description": desc,
            "action": action,
        })
    else:
        not_after = ssl_info.get("not_after")
        if not_after:
            try:
                expiration = parse_date(not_after)
                days_until_exp = (expiration - datetime.now(timezone.utc)).days
                if days_until_exp < 0:
                    recommendations.append({
                        "type": "Critical",
                        "title": "Renovar certificado SSL vencido",
                        "description": f"El certificado SSL venció hace {abs(days_until_exp)} días.",
                        "action": "Renueve e instale un certificado SSL vigente de inmediato."
                    })
                elif days_until_exp < 30:
                    recommendations.append({
                        "type": "High",
                        "title": "Renovar certificado SSL próximo a vencer",
                        "description": f"El certificado SSL vencerá en {days_until_exp} días.",
                        "action": "Programe la renovación automática o manual del certificado SSL antes de su vencimiento."
                    })
            except Exception:
                pass

    # Check for obsolete technologies
    obsolete = [tech for tech in report.get("technologies", []) if tech in OBSOLETE_TECHS]
    if obsolete:
        recommendations.append({
            "type": "Medium",
            "title": "Evaluar tecnologías heredadas detectadas",
            "description": f"Se identificaron componentes en cabeceras o HTML público: {', '.join(obsolete)}.",
            "action": "Verifique que operen en versiones con soporte de seguridad vigente y reduzca cabeceras de versión innecesarias."
        })

    # If no major issues, add positive recommendation
    if not recommendations:
        recommendations.append({
            "type": "Low",
            "title": "Postura externa adecuada",
            "description": "El dominio presenta una configuración base adecuada de correo y cifrado TLS en los controles evaluados.",
            "action": "Mantenga monitoreo periódico para detectar cambios de DNS o vencimientos próximos."
        })

    return recommendations


def has_wildcard_dns(domain: str, resolver: dns.resolver.Resolver) -> bool:
    trial = f"{int(datetime.now(timezone.utc).timestamp())}.wildcard.{domain}"
    try:
        resolver.resolve(trial, "A")
        return True
    except dns.exception.DNSException:
        return False


def enumerate_subdomains(domain: str, resolver: dns.resolver.Resolver) -> list:
    found = []
    wildcard = has_wildcard_dns(domain, resolver)
    for label in DEFAULT_SUBDOMAINS:
        subdomain = f"{label}.{domain}"
        try:
            answers = resolver.resolve(subdomain, "A")
            for answer in answers:
                ip_address = answer.to_text()
                if _is_public_ip(ip_address):
                    found.append({"subdomain": subdomain, "ip": ip_address})
        except dns.exception.DNSException:
            continue
    if wildcard and found:
        return [{"note": "Wildcard DNS detected; subdomain results may be unreliable."}] + found
    return found


def _probe_www_host(domain: str, timeout: float = 3.5) -> dict:
    """Evaluate www.<domain> separately for SSL/TLS and HTTP without altering apex findings."""
    www_domain = f"www.{domain}"
    www_report = {
        "domain": www_domain,
        "resolved": False,
        "ip": None,
        "ssl": {},
        "http": {},
        "error": None,
    }
    try:
        ips = resolve_and_validate_domain(www_domain)
        www_report["resolved"] = True
        www_report["ip"] = ips[0]
        www_report["ssl"] = query_ssl(www_domain, timeout=timeout)
        www_report["http"] = fetch_http_info(www_domain, timeout=timeout)
    except SSRFBlockedError as exc:
        www_report["error"] = str(exc)
    except socket.gaierror:
        www_report["error"] = f"{www_domain} no resuelve en DNS."
    except Exception as exc:
        www_report["error"] = str(exc)
    return www_report


def scan_target(domain: str, resolver_timeout: float = 3.0, fast_mode: bool = True,
                depth: str = "express", nvd_api_key: str | None = None) -> dict:
    """
    depth values:
      "express"   — base scan (SSL, headers, DNS/SPF/DMARC, tech detection)
      "pro"       — express + CT subdomain enumeration + CVE lookup
      "corporate" — pro + WHOIS + subdomain DNS brute-force
    """
    domain = (domain or "").strip().lower().rstrip(".")
    if not _is_valid_domain(domain):
        raise SSRFBlockedError(f"Invalid or reserved domain blocked: {domain}")

    resolver = dns.resolver.Resolver()
    resolver.timeout = resolver_timeout
    resolver.lifetime = resolver_timeout * 2

    depth = depth.lower()

    report = {
        "domain": domain,
        "scanned_at": datetime.now(timezone.utc).isoformat(),
        "depth": depth,
        "ip": None,
        "mx": [],
        "txt": [],
        "spf": None,
        "dmarc": None,
        "whois": {},
        "ssl": {},
        "http": {},
        "technologies": [],
        "subdomains": [],
        "ct_subdomains": [],
        "cves": {},
        "errors": []
    }

    try:
        ips = resolve_and_validate_domain(domain)
        report["ip"] = ips[0]
    except SSRFBlockedError:
        raise
    except socket.gaierror as e:
        report["errors"].append(f"DNS resolution error: {e}")
        return report

    try:
        mx_records = resolver.resolve(domain, "MX")
        for mx in mx_records:
            report["mx"].append({"exchange": str(mx.exchange).rstrip('.'), "preference": int(mx.preference)})
    except dns.exception.DNSException as e:
        report["errors"].append(f"MX lookup error: {e}")

    try:
        txt_records = resolver.resolve(domain, "TXT")
        for txt in txt_records:
            text = "".join(s.decode("utf-8", errors="replace") for s in txt.strings) if hasattr(txt, "strings") else txt.to_text().strip('"')
            report["txt"].append(text)
            if "v=spf1" in text.lower() and report["spf"] is None:
                report["spf"] = text
        if report["spf"] is None:
            report["errors"].append("No SPF record found")
    except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN):
        # NODATA / NXDOMAIN means the domain has no TXT/SPF record, not a DNS failure.
        report["errors"].append("No SPF record found")
    except dns.exception.DNSException as e:
        report["errors"].append(f"TXT lookup failed (DNS resolution error): {e}")

    try:
        dmarc_domain = f"_dmarc.{domain}"
        dmarc_records = resolver.resolve(dmarc_domain, "TXT")
        for txt in dmarc_records:
            text = "".join(s.decode("utf-8", errors="replace") for s in txt.strings) if hasattr(txt, "strings") else txt.to_text().strip('"')
            if "v=dmarc1" in text.lower() and report["dmarc"] is None:
                report["dmarc"] = text
        if report["dmarc"] is None:
            report["errors"].append("No DMARC record found")
    except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN):
        report["errors"].append("No DMARC record found")
    except dns.exception.DNSException as e:
        report["errors"].append(f"DMARC lookup failed (DNS resolution error): {e}")

    # WHOIS: express skips it (slow), corporate always fetches it
    if depth == "corporate" or not fast_mode:
        report["whois"] = query_whois(domain, timeout=3.0)
        if report["whois"].get("error"):
            report["errors"].append(f"WHOIS lookup error: {report['whois']['error']}")

    report["ssl"] = query_ssl(domain, timeout=4.0)
    if report["ssl"].get("error"):
        report["errors"].append(f"SSL lookup error: {report['ssl']['error']}")

    report["http"] = fetch_http_info(domain, timeout=4.0)
    if report["http"].get("error"):
        report["errors"].append(report["http"]["error"])

    report["technologies"] = detect_technologies(
        report["http"].get("headers", {}), report["http"].get("html", "")
    )

    if not domain.startswith("www."):
        report["www"] = _probe_www_host(domain, timeout=3.5)

    # DNS brute-force subdomains: pro and corporate
    if depth in ("pro", "corporate"):
        report["subdomains"] = enumerate_subdomains(domain, resolver)

    # Certificate Transparency subdomains: pro and corporate
    if depth in ("pro", "corporate"):
        ct = enumerate_subdomains_ct(domain)
        if ct.get("error"):
            report["errors"].append(f"CT lookup error: {ct['error']}")
        else:
            report["ct_subdomains"] = ct["subdomains"]

    # CVE lookup: pro and corporate
    if depth in ("pro", "corporate"):
        http_info = report.get("http", {})
        cve_result = lookup_cves(
            server_header=http_info.get("server"),
            powered_header=http_info.get("x_powered_by"),
            nvd_api_key=nvd_api_key,
        )
        if cve_result.get("error"):
            report["errors"].append(f"CVE lookup error: {cve_result['error']}")
        report["cves"] = cve_result

    report = compute_risk_score(report)

    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="PRAETOR — DNS, WHOIS y surface audit")
    parser.add_argument("--domain", "-d", required=False, help="Dominio objetivo (ej. empresa.com)")
    parser.add_argument("--output", "-o", help="Guardar reporte JSON en archivo")
    parser.add_argument("--timeout", "-t", type=float, default=3.0, help="Timeout DNS en segundos")

    args = parser.parse_args(argv)

    if not args.domain:
        try:
            args.domain = input("Ingresa el dominio objetivo (ej. empresa.com): ").strip()
        except (KeyboardInterrupt, EOFError):
            print("Cancelado.")
            sys.exit(1)

    domain = args.domain.lower().strip()
    if not _is_valid_domain(domain):
        print("Dominio no válido. Use un formato como: ejemplo.com")
        sys.exit(2)

    report = scan_target(domain, resolver_timeout=args.timeout)

    print(f"\n[+] REPORTE TÁCTICO - {domain}")
    print("=" * 50)
    print(f"IP: {report.get('ip')}")
    print(f"MX: {len(report.get('mx', []))} registros")
    print(f"SPF: {report.get('spf') or 'none'}")
    print(f"DMARC: {report.get('dmarc') or 'none'}")
    print(f"WHOIS registrar: {report['whois'].get('registrar')}")
    print(f"SSL issuer: {report['ssl'].get('issuer')}")
    print(f"HTTP server: {report['http'].get('server')}")
    print(f"Technologies: {', '.join(report.get('technologies', []))}")
    print(f"Subdomains: {len(report.get('subdomains', []))}")
    print(f"Risk score: {report.get('risk_score', 0)} ({report.get('risk_level', 'Unknown')})")
    if report.get("errors"):
        print("Errors:")
        for e in report["errors"]:
            print(f"  - {e}")
    print("=" * 50)

    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as fh:
                json.dump(report, fh, ensure_ascii=False, indent=2)
            print(f"Reporte guardado en: {args.output}")
        except Exception as e:
            print(f"Error guardando reporte: {e}")


if __name__ == "__main__":
    main()
