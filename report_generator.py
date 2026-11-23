from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib import colors
from datetime import datetime
import os
from xml.sax.saxutils import escape

from scan_target import format_ssl_error_executive


_TEAL = colors.HexColor('#00838f')
_RED = colors.HexColor('#cc0000')
_ORANGE = colors.HexColor('#ff6600')
_GREEN = colors.HexColor('#007700')
_GREY = colors.HexColor('#666666')
_LIGHT_GREY = colors.HexColor('#888888')


_RISK_LEVEL_ES = {
    "CRITICAL": "Crítico",
    "HIGH": "Alto",
    "MEDIUM": "Medio",
    "LOW": "Bajo",
}

_LEGACY_ISSUE_ES = {
    "Missing SPF": "Registro SPF no configurado",
    "Missing DMARC": "Política DMARC no configurada",
    "SSL expired or soon expiring": "Certificado SSL vencido o próximo a vencer",
    "Obsolete technologies detected": "Tecnologías heredadas o expuestas detectadas",
}

_REC_TYPE_ES = {
    "CRITICAL": "Crítica",
    "HIGH": "Alta",
    "MEDIUM": "Media",
    "LOW": "Baja",
    "INFO": "Informativa",
}


def _severity_color(severity: str):
    s = (severity or "").upper()
    if s in ("CRITICAL", "CRÍTICA"):
        return _RED
    if s in ("HIGH", "ALTA"):
        return _ORANGE
    if s in ("MEDIUM", "LOW", "MEDIA", "BAJA"):
        return _GREEN
    return _LIGHT_GREY


def _format_http_summary(http_info: dict) -> str:
    if not http_info:
        return "Sin datos HTTP."
    if http_info.get("error"):
        return f"No disponible ({escape(str(http_info['error']))})"
    code = http_info.get("status_code")
    code_str = f"HTTP {code}" if code is not None else "HTTP N/D"
    if http_info.get("access_limited") or code in (401, 403, 429, 451):
        return f"{code_str} — Acceso restringido por servidor o WAF; no se capturó el título real del sitio."
    title = http_info.get("title")
    if title:
        return f"{code_str} — Título: {escape(str(title)[:120])}"
    return f"{code_str} — Sin título HTML público"


def generate_report(report: dict, output_path: str | None = None) -> str:
    """
    Generate a PDF from a scan_target() result dict in corporate Spanish.
    Returns the path to the generated PDF.
    """
    domain = report.get("domain", "desconocido")
    depth = (report.get("depth") or "express").lower()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    if output_path is None:
        output_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pdf_reports")
        os.makedirs(output_dir, exist_ok=True)
        output_path = os.path.join(output_dir, f"REPORT_{domain}_{timestamp}.pdf")

    doc = SimpleDocTemplate(
        output_path, pagesize=letter,
        topMargin=0.45 * inch, bottomMargin=0.45 * inch,
        leftMargin=0.70 * inch, rightMargin=0.70 * inch,
    )

    styles = getSampleStyleSheet()
    title_s = ParagraphStyle("title", parent=styles["Heading1"], fontSize=20,
        textColor=_TEAL, spaceAfter=2, alignment=TA_CENTER, fontName="Helvetica-Bold")
    subtitle_s = ParagraphStyle("subtitle", parent=styles["Normal"], fontSize=10,
        textColor=_GREY, spaceAfter=6, alignment=TA_CENTER)
    h2_s = ParagraphStyle("h2", parent=styles["Heading2"], fontSize=12,
        textColor=_TEAL, spaceAfter=4, spaceBefore=8, fontName="Helvetica-Bold")
    body_s = ParagraphStyle("body", parent=styles["Normal"], fontSize=9,
        textColor=colors.black, spaceAfter=3, leading=12)
    mono_s = ParagraphStyle("mono", parent=styles["Normal"], fontSize=8,
        textColor=colors.HexColor("#333333"), spaceAfter=3, fontName="Courier", leading=10.5)
    warn_s = ParagraphStyle("warn", parent=styles["Normal"], fontSize=8.5,
        textColor=_ORANGE, spaceAfter=3, leading=11)
    footer_s = ParagraphStyle("footer", parent=styles["Normal"], fontSize=7,
        textColor=_GREY, alignment=TA_CENTER)

    def h2(text):
        return [HRFlowable(width="100%", thickness=0.5, color=_TEAL, spaceAfter=2),
                Paragraph(text, h2_s)]

    def row(label, value, style=body_s, raw_html=False):
        rendered = value if raw_html else (escape(str(value)) if value else "—")
        return Paragraph(f"<b>{escape(label)}:</b> {rendered}", style)

    elements = []

    # ── Encabezado ──────────────────────────────────────────────────────────
    elements.append(Paragraph("PRAETOR INTELLIGENCE", title_s))
    elements.append(Paragraph(f"Reporte Ejecutivo de Exposición Externa — {escape(domain)}", subtitle_s))
    scanned_at = str(report.get("scanned_at") or "N/D")[:19].replace("T", " ")
    elements.append(Paragraph(
        f"Fecha de análisis: {escape(scanned_at)} UTC &nbsp;|&nbsp; Nivel: {escape(depth.upper())}",
        subtitle_s))

    # ── Índice de exposición ────────────────────────────────────────────────
    score = report.get("risk_score")
    raw_level = str(report.get("risk_level") or "Desconocido")
    level_es = _RISK_LEVEL_ES.get(raw_level.upper(), raw_level)
    if isinstance(score, (int, float)):
        if score < 30:
            sc, sc_color = f"{score}/100", _GREEN
        elif score < 60:
            sc, sc_color = f"{score}/100", _ORANGE
        else:
            sc, sc_color = f"{score}/100", _RED
    else:
        sc, sc_color = "N/D", _LIGHT_GREY

    score_s = ParagraphStyle("score", parent=styles["Normal"], fontSize=16,
        textColor=sc_color, fontName="Helvetica-Bold", alignment=TA_CENTER, spaceAfter=4)
    elements.append(Spacer(1, 0.05 * inch))
    elements.append(Paragraph(f"Índice de Exposición: {sc} — Riesgo {escape(level_es)}", score_s))

    components = report.get("risk_components") or []
    for comp in components:
        issue_raw = str(comp.get("issue") or "")
        issue_es = _LEGACY_ISSUE_ES.get(issue_raw, issue_raw)
        elements.append(Paragraph(
            f"  ▸ {escape(issue_es)} (+{comp.get('points', 0)} pts)", warn_s))

    # ── Seguridad DNS y Correo Electrónico ──────────────────────────────────
    elements += h2("Seguridad DNS y Correo Electrónico")
    elements.append(row("Dirección IP (dominio raíz)", report.get("ip")))
    mx_list = report.get("mx") or []
    mx_str = ", ".join(r.get("exchange", "") for r in mx_list if r.get("exchange")) if mx_list else "No detectados"
    elements.append(row("Servidores de correo (MX)", mx_str))
    spf_val = report.get("spf")
    elements.append(row(
        "Registro SPF",
        escape(spf_val) if spf_val else "<font color='#cc0000'><b>NO CONFIGURADO</b></font>",
        raw_html=True,
    ))
    dmarc_val = report.get("dmarc")
    elements.append(row(
        "Política DMARC",
        escape(dmarc_val) if dmarc_val else "<font color='#cc0000'><b>NO CONFIGURADO</b></font>",
        raw_html=True,
    ))

    # ── Certificado SSL / TLS ───────────────────────────────────────────────
    elements += h2("Certificado SSL / TLS")
    ssl_info = report.get("ssl") or {}
    if ssl_info.get("error"):
        exec_msg, clean_evidence = format_ssl_error_executive(ssl_info["error"])
        elements.append(Paragraph(f"<b>Dominio raíz ({escape(domain)}):</b> {escape(exec_msg)}", warn_s))
        if clean_evidence:
            elements.append(Paragraph(f"Evidencia técnica: {escape(clean_evidence)}", mono_s))
    else:
        elements.append(row("Emisor (dominio raíz)", ssl_info.get("issuer")))
        elements.append(row("Válido hasta", ssl_info.get("not_after")))
        elements.append(row("Protocolo / Cifrado", f"{ssl_info.get('protocol') or '—'} / {ssl_info.get('cipher') or '—'}"))

    www_info = report.get("www")
    if isinstance(www_info, dict):
        www_domain = www_info.get("domain") or f"www.{domain}"
        if not www_info.get("resolved"):
            elements.append(row(f"Subdominio {www_domain}", www_info.get("error") or "No resuelve en DNS"))
        else:
            www_ssl = www_info.get("ssl") or {}
            if www_ssl.get("error"):
                exec_w, ev_w = format_ssl_error_executive(www_ssl["error"])
                elements.append(Paragraph(f"<b>Subdominio {escape(www_domain)}:</b> {escape(exec_w)}", warn_s))
                if ev_w:
                    elements.append(Paragraph(f"Evidencia técnica ({escape(www_domain)}): {escape(ev_w)}", mono_s))
            else:
                elements.append(row(
                    f"Subdominio {www_domain}",
                    f"Operativo — Emisor: {www_ssl.get('issuer') or '—'} | Válido hasta: {www_ssl.get('not_after') or '—'} | {www_ssl.get('protocol') or '—'}",
                ))

    # ── Superficie HTTP y Tecnologías ───────────────────────────────────────
    elements += h2("Superficie HTTP y Tecnologías")
    http_info = report.get("http") or {}
    elements.append(row(f"Dominio raíz ({domain})", _format_http_summary(http_info), raw_html=True))
    if isinstance(www_info, dict) and www_info.get("resolved"):
        www_http = www_info.get("http") or {}
        elements.append(row(f"Subdominio {www_info.get('domain') or 'www'}", _format_http_summary(www_http), raw_html=True))
    elements.append(row("Servidor web (Server)", http_info.get("server") or "No expuesto"))
    if http_info.get("x_powered_by"):
        elements.append(row("Cabecera X-Powered-By", http_info.get("x_powered_by")))
    techs = [t for t in (report.get("technologies") or []) if t != "Unknown/Not detected"]
    elements.append(row("Tecnologías detectadas", ", ".join(techs) if techs else "No identificadas en cabeceras/HTML público"))

    # ── Subdominios (Pro / Corporate) ───────────────────────────────────────
    if depth in ("pro", "corporate"):
        elements += h2("Subdominios Identificados")

        ct_subs = report.get("ct_subdomains") or []
        if ct_subs:
            elements.append(Paragraph(
                f"<b>Registros Certificate Transparency ({len(ct_subs)} encontrados):</b>", body_s))
            for sub in ct_subs[:30]:
                elements.append(Paragraph(f"  • {escape(str(sub))}", mono_s))
            if len(ct_subs) > 30:
                elements.append(Paragraph(f"  … y {len(ct_subs) - 30} más", body_s))
        else:
            elements.append(Paragraph("No se identificaron subdominios en registros CT.", body_s))

        dns_subs = report.get("subdomains") or []
        dns_subs = [s for s in dns_subs if isinstance(s, dict) and "subdomain" in s]
        if dns_subs:
            elements.append(Spacer(1, 0.08 * inch))
            elements.append(Paragraph(
                f"<b>Resolución DNS activa ({len(dns_subs)} resueltos):</b>", body_s))
            for s in dns_subs[:20]:
                elements.append(Paragraph(f"  • {escape(str(s['subdomain']))} → {escape(str(s['ip']))}", mono_s))

    # ── Candidatos CVE (Pro / Corporate) ────────────────────────────────────
    if depth in ("pro", "corporate"):
        cve_data = report.get("cves") or {}
        elements += h2("Candidatos CVE")
        if cve_data.get("note"):
            elements.append(Paragraph(escape(str(cve_data["note"])), warn_s))
        cve_list = cve_data.get("cves") or []
        if cve_list:
            for cve in cve_list:
                sev_color = _severity_color(cve.get("severity", ""))
                sev_s = ParagraphStyle(f"sev_{cve['id']}", parent=body_s, textColor=sev_color)
                score_str = f" (CVSS {cve['score']})" if cve.get("score") else ""
                elements.append(Paragraph(
                    f"<b>{escape(str(cve['id']))}</b> — {escape(str(cve.get('severity', '?')))}{escape(score_str)}", sev_s))
                if cve.get("description"):
                    elements.append(Paragraph(escape(str(cve["description"])), mono_s))
        else:
            elements.append(Paragraph("No se encontraron coincidencias CVE para la cabecera detectada.", body_s))

    # ── Recomendaciones Priorizadas ─────────────────────────────────────────
    elements += h2("Recomendaciones Priorizadas")
    recs = report.get("recommendations") or []
    for rec in recs:
        if isinstance(rec, dict):
            rtype_raw = str(rec.get("type", "Info"))
            rtype_es = _REC_TYPE_ES.get(rtype_raw.upper(), rtype_raw)
            rc = _severity_color(rtype_raw) if rtype_raw.upper() in ("CRITICAL", "HIGH") else _TEAL
            rs = ParagraphStyle(f"rec_{rtype_raw}", parent=body_s, textColor=rc)
            elements.append(Paragraph(f"<b>[{escape(rtype_es)}] {escape(str(rec.get('title', '')))}</b>", rs))
            if rec.get("description"):
                elements.append(Paragraph(escape(str(rec["description"])), body_s))
            if rec.get("action"):
                elements.append(Paragraph(f"Acción recomendada: {escape(str(rec['action']))}", mono_s))
        else:
            elements.append(Paragraph(f"• {escape(str(rec))}", body_s))

    # ── Notas del Análisis ──────────────────────────────────────────────────
    errs = report.get("errors") or []
    if errs:
        elements += h2("Notas del Análisis")
        for err in errs:
            _, clean_err = format_ssl_error_executive(str(err)) if "ssl" in str(err).lower() else ("", str(err))
            elements.append(Paragraph(f"• {escape(clean_err)}", warn_s))

    # ── Pie de página ───────────────────────────────────────────────────────
    elements.append(Spacer(1, 0.12 * inch))
    elements.append(HRFlowable(width="100%", thickness=0.5, color=_GREY))
    elements.append(Paragraph(
        "Este reporte es confidencial. Los hallazgos técnicos deben validarse en su contexto operativo antes de aplicar cambios en producción.",
        footer_s))
    elements.append(Paragraph("PRAETOR Intelligence — praetor.lat", footer_s))

    doc.build(elements)
    return output_path
