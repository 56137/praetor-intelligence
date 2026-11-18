import os
import re

from pathlib import Path

# Production entrypoint: register all runtime patches and routes here.
from pricing_patch import patch_landing, patch_backend

BASE_DIR = Path(__file__).resolve().parent
patch_landing(BASE_DIR / "landing.html")
patch_landing(BASE_DIR / "en" / "index.html")
patch_backend(BASE_DIR / "app.py")

from flask import Response, redirect, send_file, jsonify, request
from datetime import datetime
import uuid
from app import app, db_upsert_lead, find_lead_by_email
from scan_target import SSRFBlockedError, _is_valid_domain, scan_target

CANONICAL_HOST = "https://praetor.lat"
RUNTIME_VERSION = "2026-11-17-seo-v6"


def seo_home():
    path = BASE_DIR / "landing.html"
    with path.open("r", encoding="utf-8") as f:
        html = f.read()
    if 'rel="canonical"' not in html:
        tags = (
            f'\n<link rel="canonical" href="{CANONICAL_HOST}/">\n'
            f'<link rel="alternate" hreflang="es-MX" href="{CANONICAL_HOST}/">\n'
            f'<link rel="alternate" hreflang="en" href="{CANONICAL_HOST}/en/">\n'
            f'<link rel="alternate" hreflang="x-default" href="{CANONICAL_HOST}/">\n'
            f'<meta property="og:locale" content="es_MX">\n'
            f'<meta property="og:locale:alternate" content="en_US">\n'
        )
        html = html.replace("</head>", tags + "</head>", 1)
    if 'name="praetor-runtime"' not in html:
        html = html.replace(
            "</head>",
            f'<meta name="praetor-runtime" content="{RUNTIME_VERSION}">\n</head>',
            1,
        )
    resp = Response(html, status=200, mimetype="text/html")
    resp.headers["Content-Language"] = "es-MX"
    return resp


if "home" in app.view_functions:
    app.view_functions["home"] = seo_home


def _valid_domain(domain: str) -> bool:
    return _is_valid_domain(domain)


@app.route("/scan", methods=["POST"])
def landing_scan():
    payload = request.get_json(silent=True) or {}
    raw_domain = str(payload.get("domain", "")).strip().lower()
    domain = re.sub(r"^https?://", "", raw_domain).split("/", 1)[0].split(":", 1)[0]
    email = str(payload.get("email", "")).strip()
    if not re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", email):
        email = ""

    if not _valid_domain(domain):
        return jsonify({"error": "Dominio no válido. Usa un formato como empresa.com"}), 400

    try:
        report = scan_target(
            domain,
            resolver_timeout=3.0,
            fast_mode=True,
            depth="express",
        )
        if not report.get("ip"):
            return jsonify({"error": "No se pudo resolver el dominio solicitado.", "runtime_version": RUNTIME_VERSION}), 422
        report["ssl_ok"] = not bool((report.get("ssl") or {}).get("error"))
        report["spf_configured"] = bool(report.get("spf"))
        report["dmarc_configured"] = bool(report.get("dmarc"))
        findings = []
        for item in report.get("risk_components", []):
            issue = item.get("issue")
            if issue:
                findings.append(issue)
        for error in report.get("errors", []):
            if error and error not in findings:
                findings.append(error)
        report["key_findings"] = findings
        report["runtime_version"] = RUNTIME_VERSION

        if email:
            try:
                _, existing = find_lead_by_email(email)
                if not existing or existing.get("status") != "paid":
                    db_upsert_lead({
                        "email": email,
                        "domain": domain,
                        "report_id": (existing or {}).get("report_id") or uuid.uuid4().hex,
                        "plan": "express",
                        "status": "scanned",
                        "created_at": datetime.now().isoformat(),
                    })
            except Exception:
                pass

        return jsonify(report), 200
    except SSRFBlockedError as exc:
        return jsonify({"error": f"Dominio bloqueado por política de seguridad: {exc}", "runtime_version": RUNTIME_VERSION}), 400
    except Exception as exc:
        app.logger.exception("Landing scan failed for %s", domain)
        return jsonify({"error": f"El escaneo falló: {exc}", "runtime_version": RUNTIME_VERSION}), 500


@app.route("/runtime-check", methods=["GET"])
def runtime_check():
    return jsonify({
        "status": "online",
        "runtime_version": RUNTIME_VERSION,
        "scan_endpoint": "/scan",
    }), 200


@app.route("/en")
def english_redirect():
    return redirect("/en/", code=308)


@app.route("/en/")
def english_home():
    resp = send_file(str(BASE_DIR / "en" / "index.html"), mimetype="text/html")
    resp.headers["Content-Language"] = "en"
    return resp


@app.route("/robots.txt")
def robots():
    return send_file(str(BASE_DIR / "robots.txt"), mimetype="text/plain")


@app.route("/sitemap.xml")
def sitemap():
    return send_file(str(BASE_DIR / "sitemap.xml"), mimetype="application/xml")
