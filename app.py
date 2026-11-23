# ==========================================
# app.py - PRAETOR Intelligence
# Servidor Flask con Stripe, PDF y descarga
# Storage: PostgreSQL / Local JSON Fallback
# ==========================================

import hashlib
import hmac
import io
import json
import logging
import os
import re
import socket
import sys
import uuid
from datetime import datetime

import stripe
from flask import Flask, jsonify, request, send_file
from flask_cors import CORS

# Windows consoles default to cp1252 and crash on emoji in print().
# Force UTF-8 so local `python app.py` runs the same as Render.
try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

app = Flask(__name__)
CORS(
    app,
    origins=[
        origin.strip()
        for origin in os.getenv(
            'CORS_ORIGINS',
            'http://localhost:5000,http://127.0.0.1:5000,https://praetor.lat,https://www.praetor.lat',
        ).split(',')
        if origin.strip()
    ],
)

# ==========================================
# CONFIGURACIÓN
# ==========================================

BASE_URL = os.getenv('BASE_URL', 'http://localhost:5000')
GMAIL_APP_PASSWORD = os.getenv('GMAIL_APP_PASSWORD', '')
GMAIL_USER = os.getenv('GMAIL_USER', '')
STRIPE_SECRET_KEY = os.getenv('STRIPE_SECRET_KEY', '').strip()
STRIPE_WEBHOOK_SECRET = os.getenv('STRIPE_WEBHOOK_SECRET', '').strip()
DATABASE_URL = os.getenv('DATABASE_URL', '')
ADMIN_TOKEN = os.getenv('ADMIN_TOKEN', '')
CRON_SECRET = os.getenv('CRON_SECRET', '')
stripe.api_key = STRIPE_SECRET_KEY

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PDF_DIR = os.path.join(BASE_DIR, 'pdf_reports')
LOG_DIR = os.path.join(BASE_DIR, 'logs')
TEMPLATE_FILE = os.path.join(BASE_DIR, 'TEMPLATES.html')
LANDING_FILE = os.path.join(BASE_DIR, 'landing.html')

for folder in [PDF_DIR, LOG_DIR]:
    os.makedirs(folder, exist_ok=True)

# ==========================================
# CONFIGURACIÓN DE LOGGING
# ==========================================

try:
    from logger_config import payment_logger, email_logger, download_logger, webhook_logger, scan_logger
except ImportError:
    payment_logger = logging.getLogger('payment')
    email_logger = logging.getLogger('email')
    download_logger = logging.getLogger('download')
    webhook_logger = logging.getLogger('webhook')
    scan_logger = logging.getLogger('scan')
    logging.basicConfig(level=logging.INFO)

logging.basicConfig(
    filename=os.path.join(LOG_DIR, 'app.log'),
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# ==========================================
# CAPA DE PERSISTENCIA (PostgreSQL + Fallback JSON)
# ==========================================

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
    PSYCOPG2_AVAILABLE = True
except ImportError:
    psycopg2 = None
    RealDictCursor = None
    PSYCOPG2_AVAILABLE = False

_DB_INITIALIZED = False


def _effective_database_url() -> str:
    return (DATABASE_URL or os.getenv('DATABASE_URL', '')).strip()


def _use_db() -> bool:
    """Determina si se usa PostgreSQL o almacenamiento local en JSON."""
    return bool(_effective_database_url()) and PSYCOPG2_AVAILABLE


def _is_database_required() -> bool:
    """Cuando REQUIRE_DATABASE=true (ej. staging), prohíbe fallback a JSON si falta PostgreSQL."""
    return os.getenv('REQUIRE_DATABASE', '').strip().lower() in ('1', 'true', 'yes', 'on')


def _get_conn():
    """Abre una conexión a PostgreSQL usando DATABASE_URL."""
    db_url = _effective_database_url()
    if 'sslmode=' in db_url or 'localhost' in db_url or '127.0.0.1' in db_url:
        return psycopg2.connect(db_url)
    return psycopg2.connect(db_url, sslmode='require')


def init_db() -> bool:
    """Crea la tabla leads en PostgreSQL si aún no existe."""
    global _DB_INITIALIZED
    if not _use_db():
        return False
    conn = _get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS leads (
                    id              SERIAL PRIMARY KEY,
                    organization_id UUID,
                    email           TEXT,
                    domain          TEXT NOT NULL,
                    report_id       TEXT UNIQUE NOT NULL,
                    plan            TEXT DEFAULT 'express',
                    status          TEXT DEFAULT 'pending',
                    created_at      TIMESTAMP DEFAULT NOW(),
                    paid_date       TIMESTAMP,
                    stripe_session  TEXT,
                    pdf_file        TEXT,
                    pdf_data        BYTEA,
                    email_status    TEXT,
                    scan_error      TEXT
                );
                ALTER TABLE leads ADD COLUMN IF NOT EXISTS organization_id UUID;
                ALTER TABLE leads ADD COLUMN IF NOT EXISTS pdf_data BYTEA;
                ALTER TABLE leads ADD COLUMN IF NOT EXISTS email_status TEXT;
                ALTER TABLE leads ADD COLUMN IF NOT EXISTS scan_error TEXT;
                CREATE TABLE IF NOT EXISTS webhook_quarantine (
                    id              SERIAL PRIMARY KEY,
                    event_id        TEXT UNIQUE,
                    session_id      TEXT,
                    report_id       TEXT,
                    domain          TEXT,
                    customer_email  TEXT,
                    plan            TEXT NOT NULL,
                    amount_total    INTEGER,
                    currency        TEXT,
                    payment_status  TEXT,
                    created_at      TIMESTAMP DEFAULT NOW(),
                    review_status   TEXT NOT NULL DEFAULT 'pending_manual_review'
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_webhook_quarantine_session_id
                    ON webhook_quarantine (session_id) WHERE session_id IS NOT NULL;
            """)
        conn.commit()
        _DB_INITIALIZED = True
        logger.info("✅ PostgreSQL: tabla leads verificada")
        return True
    except Exception as e:
        logger.error(f"❌ Error inicializando PostgreSQL: {e}")
        raise
    finally:
        conn.close()


def _ensure_db_ready():
    if _use_db() and not _DB_INITIALIZED:
        init_db()


def _serialize_dates(row_dict: dict) -> dict:
    for key in ('created_at', 'paid_date'):
        val = row_dict.get(key)
        if val is not None and hasattr(val, 'isoformat'):
            row_dict[key] = val.isoformat()
    return row_dict


def _leads_file_path() -> str:
    return os.path.join(BASE_DIR, 'leads.json')


def _file_load_leads() -> list:
    leads_file = _leads_file_path()
    if os.path.exists(leads_file):
        try:
            with open(leads_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except Exception:
            return []
    return []


def _file_save_leads(leads: list) -> None:
    leads_file = _leads_file_path()
    with open(leads_file, 'w', encoding='utf-8') as f:
        json.dump(leads, f, indent=2, ensure_ascii=False)


def _quarantine_file_path() -> str:
    return os.path.join(BASE_DIR, 'webhook_quarantine.json')


def _file_load_quarantine() -> list:
    q_file = _quarantine_file_path()
    if not os.path.exists(q_file):
        return []
    with open(q_file, 'r', encoding='utf-8') as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError("webhook_quarantine.json must contain a JSON list")
    return data


def _file_save_quarantine(items: list) -> None:
    q_file = _quarantine_file_path()
    with open(q_file, 'w', encoding='utf-8') as f:
        json.dump(items, f, indent=2, ensure_ascii=False)


def db_quarantine_disabled_plan_event(record: dict) -> tuple[bool, dict]:
    """Persist a disabled-plan Stripe webhook event for manual review with idempotency."""
    event_id = (record.get('event_id') or '').strip() or None
    session_id = (record.get('session_id') or '').strip() or None

    if _use_db():
        _ensure_db_ready()
        conn = _get_conn()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                if event_id:
                    cur.execute(
                        "SELECT * FROM webhook_quarantine WHERE event_id = %s LIMIT 1",
                        (event_id,),
                    )
                    existing = cur.fetchone()
                    if existing:
                        return False, _serialize_dates(dict(existing))
                if session_id:
                    cur.execute(
                        "SELECT * FROM webhook_quarantine WHERE session_id = %s LIMIT 1",
                        (session_id,),
                    )
                    existing = cur.fetchone()
                    if existing:
                        return False, _serialize_dates(dict(existing))

                cur.execute(
                    """
                    INSERT INTO webhook_quarantine (
                        event_id, session_id, report_id, domain, customer_email,
                        plan, amount_total, currency, payment_status, created_at, review_status
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING *
                    """,
                    (
                        event_id,
                        session_id,
                        record.get('report_id'),
                        record.get('domain'),
                        record.get('customer_email'),
                        record.get('plan'),
                        record.get('amount_total'),
                        record.get('currency'),
                        record.get('payment_status'),
                        record.get('created_at') or datetime.now().isoformat(),
                        record.get('review_status') or 'pending_manual_review',
                    ),
                )
                inserted = dict(cur.fetchone())
            conn.commit()
            return True, _serialize_dates(inserted)
        finally:
            conn.close()

    items = _file_load_quarantine()
    for item in items:
        if event_id and item.get('event_id') == event_id:
            return False, item
        if session_id and item.get('session_id') == session_id:
            return False, item

    stored = {
        'event_id': event_id,
        'session_id': session_id,
        'report_id': record.get('report_id'),
        'domain': record.get('domain'),
        'customer_email': record.get('customer_email'),
        'plan': record.get('plan'),
        'amount_total': record.get('amount_total'),
        'currency': record.get('currency'),
        'payment_status': record.get('payment_status'),
        'created_at': record.get('created_at') or datetime.now().isoformat(),
        'review_status': record.get('review_status') or 'pending_manual_review',
    }
    items.append(stored)
    _file_save_quarantine(items)
    return True, stored


def db_get_all_leads() -> list:
    """Obtiene todos los leads desde PostgreSQL o leads.json."""
    if not _use_db():
        return _file_load_leads()
    _ensure_db_ready()
    conn = _get_conn()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT id, email, domain, report_id, plan, status,
                       created_at, paid_date, stripe_session, pdf_file,
                       email_status, scan_error
                FROM leads
                ORDER BY created_at DESC, id DESC
            """)
            rows = [_serialize_dates(dict(r)) for r in cur.fetchall()]
        return rows
    finally:
        conn.close()


def find_lead_by_email(email, leads=None):
    """Busca un lead por correo electrónico."""
    if not email:
        return None, None
    target = email.strip().lower()
    if leads is None and _use_db():
        _ensure_db_ready()
        conn = _get_conn()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT * FROM leads WHERE LOWER(TRIM(COALESCE(email, ''))) = %s ORDER BY created_at DESC, id DESC LIMIT 1",
                    (target,),
                )
                row = cur.fetchone()
            if row:
                d = dict(row)
                d.pop('pdf_data', None)
                return 0, _serialize_dates(d)
            return None, None
        finally:
            conn.close()

    source = leads if leads is not None else _file_load_leads()
    for idx, lead in enumerate(source):
        if (lead.get('email') or '').strip().lower() == target:
            return idx, lead
    return None, None


def find_lead_by_report_id(report_id, leads=None):
    """Busca un lead por su ID de reporte único."""
    if not report_id:
        return None, None
    if leads is None and _use_db():
        _ensure_db_ready()
        conn = _get_conn()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT * FROM leads WHERE report_id = %s OR pdf_file = %s LIMIT 1",
                    (report_id, f"REPORT_{report_id}.pdf"),
                )
                row = cur.fetchone()
            if row:
                d = dict(row)
                d.pop('pdf_data', None)
                return 0, _serialize_dates(d)
            return None, None
        finally:
            conn.close()

    source = leads if leads is not None else db_get_all_leads()
    for idx, lead in enumerate(source):
        if lead.get('report_id') == report_id or lead.get('pdf_file') == f"REPORT_{report_id}.pdf":
            return idx, lead
    return None, None


def db_upsert_lead(lead: dict) -> dict:
    """Inserta o actualiza un lead en PostgreSQL o en leads.json."""
    if _use_db():
        _ensure_db_ready()
        conn = _get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO leads (
                        email, domain, report_id, plan, status,
                        created_at, paid_date, stripe_session, pdf_file,
                        email_status, scan_error
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (report_id) DO UPDATE SET
                        email          = COALESCE(EXCLUDED.email, leads.email),
                        domain         = COALESCE(EXCLUDED.domain, leads.domain),
                        plan           = COALESCE(EXCLUDED.plan, leads.plan),
                        status         = COALESCE(EXCLUDED.status, leads.status),
                        paid_date      = COALESCE(EXCLUDED.paid_date, leads.paid_date),
                        stripe_session = COALESCE(EXCLUDED.stripe_session, leads.stripe_session),
                        pdf_file       = COALESCE(EXCLUDED.pdf_file, leads.pdf_file),
                        email_status   = COALESCE(EXCLUDED.email_status, leads.email_status),
                        scan_error     = EXCLUDED.scan_error
                """, (
                    lead.get('email'),
                    lead.get('domain'),
                    lead.get('report_id'),
                    lead.get('plan', 'express'),
                    lead.get('status', 'pending'),
                    lead.get('created_at', datetime.now().isoformat()),
                    lead.get('paid_date'),
                    lead.get('stripe_session'),
                    lead.get('pdf_file'),
                    lead.get('email_status'),
                    lead.get('scan_error'),
                ))
            conn.commit()
            return lead
        finally:
            conn.close()

    leads = _file_load_leads()
    existing = False
    for item in leads:
        if item.get('report_id') and item.get('report_id') == lead.get('report_id'):
            item.update({k: v for k, v in lead.items() if k != 'pdf_data'})
            existing = True
            break
        if (
            lead.get('status') == 'pending'
            and item.get('email') == lead.get('email')
            and item.get('domain') == lead.get('domain')
        ):
            item.update({k: v for k, v in lead.items() if k != 'pdf_data'})
            existing = True
            break
    if not existing:
        leads.append({k: v for k, v in lead.items() if k != 'pdf_data'})
    _file_save_leads(leads)
    return lead


def db_update_lead(report_id: str, **kwargs) -> None:
    """Actualiza campos específicos de un lead por report_id."""
    if not report_id or not kwargs:
        return
    if _use_db():
        _ensure_db_ready()
        pdf_data = kwargs.pop('pdf_data', None)
        allowed_cols = {
            'email', 'domain', 'plan', 'status', 'paid_date',
            'stripe_session', 'pdf_file', 'email_status', 'scan_error'
        }
        set_clauses = []
        values = []
        for k, v in kwargs.items():
            if k in allowed_cols:
                set_clauses.append(f"{k} = %s")
                values.append(v)
        conn = _get_conn()
        try:
            with conn.cursor() as cur:
                if set_clauses:
                    values.append(report_id)
                    cur.execute(
                        f"UPDATE leads SET {', '.join(set_clauses)} WHERE report_id = %s",
                        values,
                    )
                if pdf_data is not None:
                    cur.execute(
                        "UPDATE leads SET pdf_data = %s WHERE report_id = %s",
                        (psycopg2.Binary(pdf_data), report_id),
                    )
            conn.commit()
            return
        finally:
            conn.close()

    leads = _file_load_leads()
    for item in leads:
        if item.get('report_id') == report_id:
            for k, v in kwargs.items():
                if k != 'pdf_data':
                    item[k] = v
            break
    _file_save_leads(leads)


def db_get_pdf_bytes(report_id: str) -> bytes | None:
    """Recupera los bytes del PDF almacenados en PostgreSQL, si existen."""
    if not _use_db() or not report_id:
        return None
    _ensure_db_ready()
    conn = _get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT pdf_data FROM leads WHERE report_id = %s", (report_id,))
            row = cur.fetchone()
        if row and row[0]:
            return bytes(row[0])
        return None
    finally:
        conn.close()


def get_pdf_for_report_id(report_id):
    """Recupera el nombre del archivo PDF asociado a un report_id."""
    _, lead = find_lead_by_report_id(report_id)
    if lead and lead.get('pdf_file'):
        return lead.get('pdf_file')
    return f"REPORT_{report_id}.pdf"


# ==========================================
# FUNCIONES DE NEGOCIO
# ==========================================

def generate_pdf_with_id(domain, report_id=None, depth="express"):
    """
    Escanea el dominio y genera un reporte PDF real de seguridad.
    NUNCA genera un PDF falso o de error si el escaneo falla.
    """
    if not report_id:
        report_id = uuid.uuid4().hex

    os.makedirs(PDF_DIR, exist_ok=True)
    pdf_filename = f"REPORT_{report_id}.pdf"
    pdf_path = os.path.join(PDF_DIR, pdf_filename)

    try:
        from scan_target import scan_target
        from report_generator import generate_report

        scan_logger.info(f"Scanning {domain} (depth={depth}, report={report_id})")
        scan_result = scan_target(domain, depth=depth)

        # Validar que el escaneo contenga resultados reales antes de generar el PDF
        if not isinstance(scan_result, dict) or not scan_result.get("ip") or scan_result.get("risk_score") is None:
            errors_summary = "; ".join(scan_result.get("errors") or []) if isinstance(scan_result, dict) else "Invalid scan result"
            raise RuntimeError(f"Escaneo incompleto o sin resultados reales para {domain}: {errors_summary}")

        generate_report(scan_result, output_path=pdf_path)

        if not os.path.exists(pdf_path) or os.path.getsize(pdf_path) < 100:
            raise RuntimeError(f"El archivo PDF generado para {domain} es inválido o está vacío")

        scan_logger.info(f"PDF generated: {pdf_filename}")

        try:
            with open(pdf_path, 'rb') as f:
                pdf_bytes = f.read()
            db_update_lead(
                report_id,
                pdf_file=pdf_filename,
                pdf_data=pdf_bytes,
                scan_error=None,
            )
        except Exception as db_exc:
            logger.error(f"No se pudo guardar copia binaria del PDF en DB: {db_exc}")

        return {
            'report_id': report_id,
            'pdf_path': pdf_path,
            'pdf_filename': pdf_filename,
        }
    except Exception as e:
        logger.error(f"PDF generation failed for {domain} ({report_id}): {e}")
        scan_logger.error(f"PDF generation failed for {domain} ({report_id}): {e}")
        if os.path.exists(pdf_path):
            try:
                os.remove(pdf_path)
            except OSError:
                pass
        try:
            db_update_lead(report_id, pdf_file=None, scan_error=str(e)[:500])
        except Exception:
            pass
        raise


def send_report_email(email, pdf_path, domain, report_id):
    """Envía el reporte por email y devuelve True únicamente cuando el envío real tuvo éxito."""
    if not email:
        email_logger.warning(f"⚠️ No se proporcionó email para report_id={report_id}")
        return False

    if not pdf_path or not os.path.exists(pdf_path):
        email_logger.error(f"❌ No existe PDF válido para adjuntar: {pdf_path}")
        return False

    email_logger.info(f"📧 Iniciando envío de reporte a {email} ({domain}, report_id={report_id})")

    try:
        from email_sender import enviar_reporte_por_email
        result = bool(enviar_reporte_por_email(email, domain, pdf_path))
        if result:
            email_logger.info(f"✅ EMAIL COMPLETADO - {email}")
            return True
        email_logger.warning(f"⚠️ EMAIL NO ENVIADO (envío deshabilitado o fallido) - {email}")
        return False
    except Exception as e:
        email_logger.error(f"❌ Error enviando email: {str(e)}")
        return False


def _validate_checkout_domain(raw_domain: str) -> str:
    """Normaliza y valida el dominio antes de crear una sesión de pago."""
    from scan_target import SSRFBlockedError, _is_valid_domain, resolve_and_validate_domain

    domain = re.sub(r'^https?://', '', (raw_domain or '').strip().lower()).split('/', 1)[0].split(':', 1)[0].rstrip('.')
    if not _is_valid_domain(domain):
        raise ValueError("Dominio no válido. Usa un formato como empresa.com")

    try:
        resolve_and_validate_domain(domain)
    except SSRFBlockedError as exc:
        raise ValueError(f"Dominio no permitido por seguridad: {exc}") from exc
    except socket.gaierror:
        # En entornos de prueba sin red externa, permitimos dominios con sintaxis pública válida
        pass

    return domain


def _is_no_index_enabled() -> bool:
    return os.getenv('NO_INDEX', '').strip().lower() in ('1', 'true', 'yes', 'on')


@app.after_request
def apply_staging_noindex_header(response):
    """Apply X-Robots-Tag: noindex, nofollow only when NO_INDEX=true is explicitly configured."""
    if _is_no_index_enabled():
        response.headers['X-Robots-Tag'] = 'noindex, nofollow'
    return response


# ==========================================
# RUTAS DE API
# ==========================================

@app.route('/')
def home():
    """Serve the landing page if present, else fall back to JSON status."""
    if os.path.exists(LANDING_FILE):
        with open(LANDING_FILE, 'r', encoding='utf-8') as f:
            return f.read(), 200, {'Content-Type': 'text/html; charset=utf-8'}
    return jsonify({
        'name': 'PRAETOR Intelligence',
        'version': '1.0.0',
        'status': 'online',
        'endpoints': {
            '/download/<report_id>': 'Descargar PDF',
            '/success/<report_id>': 'Página de éxito con descarga',
            '/webhook/stripe': 'Webhook de Stripe',
            '/create-checkout-session': 'Crear sesión de Stripe'
        }
    })


def get_production_config_status() -> dict:
    """Return safe boolean readiness flags for required production env vars without exposing secrets."""
    gmail_user = (GMAIL_USER or os.getenv('GMAIL_USER', '')).strip()
    gmail_pass = (GMAIL_APP_PASSWORD or os.getenv('GMAIL_APP_PASSWORD', '')).strip()
    db_url = _effective_database_url()
    return {
        'stripe_secret_configured': bool(_configured_stripe_secret_key()),
        'stripe_webhook_configured': bool(_configured_stripe_webhook_secret()),
        'database_persistent': bool(db_url and PSYCOPG2_AVAILABLE),
        'require_database': _is_database_required(),
        'smtp_configured': bool(gmail_user and gmail_pass),
    }


@app.route('/status')
def status():
    # Public health endpoint: expose operational state, never customer, revenue, or secret values.
    return jsonify({
        'status': 'online',
        'timestamp': datetime.now().isoformat(),
        'storage': 'postgres' if _use_db() else 'file',
        'config_checks': get_production_config_status(),
    })


def _configured_admin_token() -> str:
    if ADMIN_TOKEN is not None and ADMIN_TOKEN == '':
        return ''
    return (ADMIN_TOKEN or os.getenv('ADMIN_TOKEN', '')).strip()


def _is_admin_authorized() -> bool:
    configured_token = _configured_admin_token()
    if not configured_token:
        return False
    auth_header = (request.headers.get('Authorization') or '').strip()
    bearer_prefix = 'Bearer '
    if auth_header.startswith(bearer_prefix):
        candidate = auth_header[len(bearer_prefix):].strip()
        if candidate and hmac.compare_digest(candidate, configured_token):
            return True
    return False


@app.route('/leads', methods=['GET'])
def list_leads():
    if not _configured_admin_token():
        return jsonify({'error': 'Admin access is not configured'}), 503
    if not _is_admin_authorized():
        return jsonify({'error': 'Unauthorized'}), 401
    leads = db_get_all_leads()
    return jsonify(leads)


def _configured_stripe_secret_key() -> str:
    if STRIPE_SECRET_KEY is not None and STRIPE_SECRET_KEY == '':
        return ''
    val = (STRIPE_SECRET_KEY or os.getenv('STRIPE_SECRET_KEY', '')).strip()
    return '' if val == 'sk_test_placeholder' else val


def _configured_stripe_webhook_secret() -> str:
    if STRIPE_WEBHOOK_SECRET is not None and STRIPE_WEBHOOK_SECRET == '':
        return ''
    val = (STRIPE_WEBHOOK_SECRET or os.getenv('STRIPE_WEBHOOK_SECRET', '')).strip()
    return '' if val == 'whsec_placeholder' else val


PLAN_PRICES_MXN_CENTS = {
    'express': 299900,
    'pro': 699900,
    'corporate': 1099900,
    'monitoring': 399900,
}
ENABLED_CHECKOUT_PLANS = {'express'}
CONTROLLED_PLAN_DISABLED_MSG = (
    'Este paquete está temporalmente bajo habilitación controlada. '
    'Comienza con la auditoría Express o contacta con PRAETOR.'
)


@app.route('/create-checkout-session', methods=['POST'])
def create_checkout_session():
    """Crear sesión de Stripe para pago"""
    if _is_database_required() and not _use_db():
        return jsonify({'error': 'Database persistence is required and not configured'}), 503
    stripe_key = _configured_stripe_secret_key()
    if not stripe_key:
        return jsonify({'error': 'Payments are not configured'}), 503
    stripe.api_key = stripe_key
    try:
        data = request.get_json(silent=True) or {}
        raw_domain = data.get('domain', 'example.com')
        try:
            domain = _validate_checkout_domain(raw_domain)
        except ValueError as dom_err:
            return jsonify({'error': str(dom_err)}), 400

        email = (data.get('email') or '').strip()
        if not re.match(r'^[^\s@]+@[^\s@]+\.[^\s@]+$', email):
            email = ''
        plan = str(data.get('plan', 'express')).lower()
        if plan not in PLAN_PRICES_MXN_CENTS:
            return jsonify({'error': 'Plan no válido'}), 400
        if plan not in ENABLED_CHECKOUT_PLANS:
            return jsonify({'error': CONTROLLED_PLAN_DISABLED_MSG}), 403
        price_amount = PLAN_PRICES_MXN_CENTS[plan]

        report_id = uuid.uuid4().hex

        db_upsert_lead({
            'email': email,
            'domain': domain,
            'report_id': report_id,
            'plan': plan,
            'status': 'pending',
            'created_at': datetime.now().isoformat(),
        })

        logger.info(f"💰 Lead guardado: {email} - {domain} - {report_id}")
        scan_logger.info(f"📡 SCAN INICIADO - Dominio: {domain}, Email: {email}")

        session = stripe.checkout.Session.create(
            line_items=[{
                'price_data': {
                    'currency': os.getenv('STRIPE_CURRENCY', 'mxn'),
                    'product_data': {
                        'name': f'PRAETOR Report - {domain}',
                        'description': f'Security analysis report for {domain}'
                    },
                    'unit_amount': price_amount,
                    **({'recurring': {'interval': 'month'}} if plan == 'monitoring' else {}),
                },
                'quantity': 1,
            }],
            mode=('subscription' if plan == 'monitoring' else 'payment'),
            customer_creation='always',
            success_url=f'{BASE_URL}/success/{report_id}?domain={domain}&plan={plan}',
            cancel_url=f'{BASE_URL}',
            metadata={
                'report_id': report_id,
                'domain': domain,
                'email': email,
                'plan': plan,
            }
        )

        logger.info(f"💰 Sesión de Stripe creada: {session.id} para {domain} - {email}")

        return jsonify({
            'session_id': session.id,
            'url': session.url,
            'report_id': report_id
        })

    except Exception as e:
        logger.error(f"❌ Error creando sesión de Stripe: {str(e)}")
        return jsonify({'error': str(e)}), 400


@app.route('/webhook/stripe', methods=['POST'])
def stripe_webhook():
    """Webhook de Stripe para confirmar pagos"""
    if _is_database_required() and not _use_db():
        return jsonify({'error': 'Database persistence is required and not configured'}), 503
    webhook_secret = _configured_stripe_webhook_secret()
    if not webhook_secret:
        return jsonify({'error': 'Webhook is not configured'}), 503
    payload = request.get_data(as_text=True)
    sig_header = request.headers.get('Stripe-Signature')

    try:
        event = stripe.Webhook.construct_event(payload, sig_header, webhook_secret)
    except ValueError as e:
        webhook_logger.error(f"❌ Error en webhook (payload inválido): {str(e)}")
        return jsonify({'error': 'Invalid payload'}), 400
    except stripe.error.SignatureVerificationError as e:
        webhook_logger.error(f"❌ Error en webhook (firma inválida): {str(e)}")
        return jsonify({'error': 'Invalid signature'}), 400

    if event['type'] == 'checkout.session.completed':
        session = event['data']['object']
        payment_status = session.get('payment_status')
        if payment_status is not None and payment_status not in ('paid', 'no_payment_required'):
            webhook_logger.warning("Ignoring completed checkout with unpaid status")
            return jsonify({'error': 'Payment not completed'}), 400

        customer_email = (session.get('customer_details') or {}).get('email') or (session.get('metadata') or {}).get('email')
        report_id = (session.get('metadata') or {}).get('report_id') or uuid.uuid4().hex
        domain = (session.get('metadata') or {}).get('domain')
        plan = (session.get('metadata') or {}).get('plan', 'express')
        session_id = session.get('id')

        webhook_logger.info(f"💰 WEBHOOK RECIBIDO - email: {customer_email}, report_id: {report_id}")

        _, lead = find_lead_by_report_id(report_id)
        if not lead and customer_email:
            _, lead = find_lead_by_email(customer_email)

        if lead and session_id and lead.get('stripe_session') == session_id:
            return jsonify({'status': 'already_processed'}), 200

        effective_domain = domain or (lead.get('domain') if lead else None) or 'unknown'
        effective_plan = (plan or (lead.get('plan') if lead else 'express') or 'express').lower()
        if effective_plan not in ENABLED_CHECKOUT_PLANS:
            quarantine_record = {
                'event_id': event.get('id'),
                'session_id': session_id,
                'report_id': report_id,
                'domain': effective_domain,
                'customer_email': customer_email,
                'plan': effective_plan,
                'amount_total': session.get('amount_total'),
                'currency': session.get('currency'),
                'payment_status': payment_status,
                'created_at': datetime.now().isoformat(),
                'review_status': 'pending_manual_review',
            }
            try:
                is_new, stored = db_quarantine_disabled_plan_event(quarantine_record)
            except Exception as q_exc:
                webhook_logger.error(
                    f"❌ Error persistiendo evento en cuarentena (event_id={event.get('id')}, plan={effective_plan}): {q_exc}"
                )
                return jsonify({
                    'status': 'quarantine_persistence_failed',
                    'error': 'Unable to persist disabled-plan webhook event',
                }), 500

            webhook_logger.warning(
                f"⛔ Evento de plan deshabilitado en cuarentena ({'nuevo' if is_new else 'duplicado'}): "
                f"plan={effective_plan}, event_id={event.get('id')}, session_id={session_id}"
            )
            return jsonify({
                'status': 'quarantined_for_manual_review' if is_new else 'already_quarantined',
                'event_id': stored.get('event_id'),
                'session_id': stored.get('session_id'),
                'plan': effective_plan,
                'review_status': stored.get('review_status', 'pending_manual_review'),
            }), 200
        paid_now = datetime.now().isoformat()

        if lead:
            report_id = report_id or lead.get('report_id')
            db_update_lead(
                report_id,
                email=customer_email or lead.get('email'),
                domain=effective_domain,
                plan=effective_plan,
                status='paid',
                paid_date=paid_now,
                stripe_session=session_id,
            )
        else:
            db_upsert_lead({
                'email': customer_email,
                'domain': effective_domain,
                'report_id': report_id,
                'plan': effective_plan,
                'status': 'paid',
                'created_at': paid_now,
                'paid_date': paid_now,
                'stripe_session': session_id,
            })

        try:
            pdf_result = generate_pdf_with_id(effective_domain, report_id, depth=effective_plan)
            pdf_file = pdf_result['pdf_filename']
            pdf_path = pdf_result['pdf_path']
            email_ok = send_report_email(customer_email, pdf_path, effective_domain, report_id)
            db_update_lead(
                report_id,
                pdf_file=pdf_file,
                email_status='sent' if email_ok else 'failed',
                scan_error=None,
            )
        except Exception as exc:
            webhook_logger.error(f"❌ Falló generación/entrega de reporte real para {effective_domain} ({report_id}): {exc}")
            db_update_lead(
                report_id,
                pdf_file=None,
                email_status='skipped_scan_failed',
                scan_error=str(exc)[:500],
            )
            return jsonify({
                'status': 'payment_recorded_scan_failed',
                'report_id': report_id,
                'error': 'Scan failed; no invalid report was generated or sent.',
            }), 200

    return jsonify({'status': 'ok'}), 200


@app.route('/download/<report_id>')
def download_report(report_id):
    """Descargar PDF por ID únicamente si el reporte tiene estado 'paid'."""
    download_logger.info(f"📥 DESCARGA SOLICITADA - report_id: {report_id}")

    if not re.fullmatch(r'[A-Za-z0-9_-]{8,64}', report_id or ''):
        return jsonify({'error': 'Report not found'}), 404

    _, lead = find_lead_by_report_id(report_id)
    if not lead or lead.get('status') != 'paid':
        return jsonify({'error': 'Report not found'}), 404

    pdf_filename = os.path.basename(lead.get('pdf_file') or f"REPORT_{report_id}.pdf")

    # 1. Intentar servir desde PostgreSQL si está disponible
    pdf_bytes = db_get_pdf_bytes(report_id)
    if pdf_bytes and len(pdf_bytes) >= 8:
        download_logger.info(f"✅ DESCARGA COMPLETADA (DB) - {pdf_filename}")
        return send_file(
            io.BytesIO(pdf_bytes),
            as_attachment=True,
            download_name=pdf_filename,
            mimetype='application/pdf'
        )

    # 2. Intentar servir desde el sistema de archivos local
    pdf_path = os.path.join(PDF_DIR, pdf_filename)
    if os.path.isfile(pdf_path) and os.path.getsize(pdf_path) >= 8:
        download_logger.info(f"✅ DESCARGA COMPLETADA - {pdf_filename}")
        return send_file(
            pdf_path,
            as_attachment=True,
            download_name=pdf_filename,
            mimetype='application/pdf'
        )

    logger.warning(f"❌ PDF no encontrado: {report_id}")
    return jsonify({'error': 'Report not found'}), 404


@app.route('/success/<report_id>')
def success_page(report_id):
    """Página de estado pospago: muestra espera si está pending y descarga cuando está paid."""
    if not re.fullmatch(r'[A-Za-z0-9_-]{8,64}', report_id or ''):
        return jsonify({'error': 'Report not found'}), 404
    _, lead = find_lead_by_report_id(report_id)
    lead_status = (lead.get('status') or '').lower() if lead else ''
    if not lead or lead_status not in ('pending', 'paid'):
        return jsonify({'error': 'Report not found'}), 404

    is_paid = (lead_status == 'paid')
    pdf_file = os.path.basename(lead.get('pdf_file') or f"REPORT_{report_id}.pdf")
    verified_plan = str(lead.get('plan') or 'express').lower()
    plan_amounts_mxn = {'express': 2999, 'pro': 6999, 'corporate': 10999, 'monitoring': 3999}
    verified_amount = plan_amounts_mxn.get(verified_plan, 2999)
    verified_currency = os.getenv('STRIPE_CURRENCY', 'mxn').upper()
    analytics_tx_id = hashlib.sha256(f"praetor-tx:{report_id}".encode('utf-8')).hexdigest()[:16]
    status_title = '✅ ¡PAGO CONFIRMADO!' if is_paid else '⏳ Confirmando tu pago...'
    status_subtitle = (
        'Tu reporte está en preparación o listo para descargar'
        if is_paid
        else 'Tu pedido está registrado; estamos esperando la confirmación de Stripe para generar tu reporte.'
    )
    payment_verified_js = 'true' if is_paid else 'false'

    if os.path.exists(TEMPLATE_FILE):
        with open(TEMPLATE_FILE, 'r', encoding='utf-8') as f:
            html_content = f.read()
        html_content = html_content.replace('{{ report_id }}', report_id)
        html_content = html_content.replace('{{ pdf_file }}', pdf_file or '')
        html_content = html_content.replace('{{ analytics_tx_id }}', analytics_tx_id)
        html_content = html_content.replace('{{ plan }}', verified_plan)
        html_content = html_content.replace('{{ amount }}', str(verified_amount))
        html_content = html_content.replace('{{ currency }}', verified_currency)
        html_content = html_content.replace('{{ status_title }}', status_title)
        html_content = html_content.replace('{{ status_subtitle }}', status_subtitle)
        html_content = html_content.replace('{{ payment_verified }}', payment_verified_js)
        return html_content, 200, {'Content-Type': 'text/html'}

    purchase_script = ""
    if is_paid:
        purchase_script = f"""
            window.dataLayer = window.dataLayer || [];
            if (!sessionStorage.getItem('praetor_purchase_{analytics_tx_id}')) {{
                window.dataLayer.push({{event:'purchase',transaction_id:'{analytics_tx_id}',plan:'{verified_plan}',value:{verified_amount},currency:'{verified_currency}',payment_verified:true}});
                sessionStorage.setItem('praetor_purchase_{analytics_tx_id}', '1');
            }}
        """

    return f"""
    <!DOCTYPE html>
    <html lang="es-MX">
    <head>
        <meta charset="UTF-8">
        <meta name="robots" content="noindex,nofollow">
        <title>PRAETOR - Descarga tu Reporte</title>
        <script>(function(w,d,s,l,i){{w[l]=w[l]||[];w[l].push({{'gtm.start':new Date().getTime(),event:'gtm.js'}});var f=d.getElementsByTagName(s)[0],j=d.createElement(s),dl=l!='dataLayer'?'&l='+l:'';j.async=true;j.src='https://www.googletagmanager.com/gtm.js?id='+i+dl;f.parentNode.insertBefore(j,f);}})(window,document,'script','dataLayer','GTM-T8ZJBWL8');</script>
        <style>
            body {{ font-family: Arial, sans-serif; background: #0f172a; color: #fff; display: flex; justify-content: center; align-items: center; height: 100vh; margin: 0; }}
            .box {{ text-align: center; background: #1e293b; padding: 40px; border-radius: 12px; border: 1px solid #0284c7; max-width: 500px; }}
            h1 {{ color: #0284c7; }}
            .btn {{ background: #0284c7; color: #fff; border: none; padding: 14px 35px; font-size: 18px; font-weight: bold; border-radius: 8px; cursor: pointer; text-decoration: none; display: inline-block; }}
            .btn:hover {{ background: #0369a1; }}
            .info {{ color: #94a3b8; font-size: 14px; margin-top: 15px; }}
        </style>
    </head>
    <body>
        <div class="box">
            <h1>{status_title}</h1>
            <p style="color:#94a3b8;">{status_subtitle}</p>
            <div id="downloadArea" style="display:{'block' if is_paid else 'none'};">
                <a href="/download/{report_id}" class="btn">📥 DESCARGAR REPORTE</a>
            </div>
            <p class="info">También recibirás una copia por correo electrónico</p>
        </div>
        <script>
            {purchase_script}
            function checkReady(attempts) {{
                fetch('/download/{report_id}', {{method: 'HEAD'}})
                    .then(r => {{
                        if (r.ok) {{
                            document.querySelector('h1').textContent = '✅ ¡PAGO CONFIRMADO!';
                            document.getElementById('downloadArea').style.display = 'block';
                        }} else if (attempts > 1) {{
                            setTimeout(() => checkReady(attempts - 1), 2500);
                        }}
                    }})
                    .catch(() => {{
                        if (attempts > 1) setTimeout(() => checkReady(attempts - 1), 2500);
                    }});
            }}
            setTimeout(() => checkReady(24), 1500);
        </script>
    </body>
    </html>
    """


@app.route('/cron/monitor', methods=['POST'])
def cron_monitor():
    """Called by Render Cron Job. Protected fail-closed by CRON_SECRET."""
    secret = (CRON_SECRET or os.getenv('CRON_SECRET', '')).strip()
    if not secret:
        return jsonify({'error': 'Cron access is not configured'}), 503
    incoming = (request.headers.get('X-Cron-Secret') or '').strip()
    if not incoming or not hmac.compare_digest(incoming, secret):
        return jsonify({'error': 'Unauthorized'}), 403

    try:
        from monitor import run_monitor
    except Exception as e:
        return jsonify({'error': str(e)}), 500

    leads = db_get_all_leads()
    results = []
    seen_targets = set()
    for lead in leads:
        if lead.get('status') != 'paid':
            continue
        plan = lead.get('plan', 'express')
        if plan not in ('pro', 'corporate', 'monitoring'):
            continue
        domain = (lead.get('domain') or '').strip().lower()
        if not domain:
            continue
        effective_depth = 'pro' if plan == 'monitoring' else plan
        target_key = (domain, effective_depth)
        if target_key in seen_targets:
            continue
        seen_targets.add(target_key)
        try:
            result = run_monitor(domain, depth=effective_depth)
            diff = result.get('diff') or {}
            results.append({
                'domain': domain,
                'plan': plan,
                'is_first_scan': result['is_first_scan'],
                'has_changes': diff.get('has_changes', False),
                'summary': diff.get('summary'),
                'score_change': diff.get('score_change'),
            })
            logger.info(f"[cron] {domain}: {diff.get('summary', 'first scan')}")
        except Exception as e:
            logger.error(f"[cron] {domain} failed: {e}")
            results.append({'domain': domain, 'plan': plan, 'error': str(e)})

    return jsonify({'status': 'done', 'scanned': len(results), 'results': results})


@app.errorhandler(404)
def not_found(e):
    return jsonify({'error': 'Not found'}), 404


@app.errorhandler(500)
def server_error(e):
    logger.error(f"❌ Error interno: {str(e)}")
    return jsonify({'error': 'Internal server error'}), 500


# ==========================================
# MAIN
# ==========================================

if __name__ == '__main__':
    if _use_db():
        try:
            init_db()
        except Exception:
            pass
    port = int(os.getenv('PORT', 5000))
    print(f"\n{'='*50}")
    print(f"🚀 PRAETOR Intelligence")
    print(f"📍 http://localhost:{port}")
    print(f"📄 http://localhost:{port}/success/TEST123")
    print(f"📊 http://localhost:{port}/status")
    print(f"📋 http://localhost:{port}/leads")
    print(f"{'='*50}\n")

    logger.info(f"🚀 PRAETOR Intelligence iniciado en http://localhost:{port}")
    app.run(host='0.0.0.0', port=port, debug=False)
