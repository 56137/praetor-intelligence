"""Production startup wrapper for PRAETOR."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

# Apply pricing changes before importing Flask so the runtime landing pages and
# checkout logic use the authoritative Stripe prices.
from pricing_patch import patch_landing, patch_backend
patch_landing(BASE_DIR / "landing.html")
patch_landing(BASE_DIR / "en" / "index.html")
patch_backend(BASE_DIR / "app.py")

from seo_server import app  # noqa: F401,E402
import app as _app_module  # noqa: E402

# Re-export storage helpers from app without overriding PostgreSQL support
db_get_all_leads = _app_module.db_get_all_leads
_use_db = _app_module._use_db
find_lead_by_email = _app_module.find_lead_by_email
find_lead_by_report_id = _app_module.find_lead_by_report_id
get_pdf_for_report_id = _app_module.get_pdf_for_report_id
