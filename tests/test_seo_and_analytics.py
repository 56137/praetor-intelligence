"""Tests for bilingual SEO unification, GTM deduplication, conversion events, and API parity."""

import json
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pricing_patch
import seo_server


class BilingualSeoAndAnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.client = seo_server.app.test_client()

    def test_canonical_and_reciprocal_hreflang_on_both_languages(self):
        es_resp = self.client.get("/")
        en_resp = self.client.get("/en/")
        en_redir = self.client.get("/en")

        self.assertEqual(es_resp.status_code, 200)
        self.assertEqual(en_resp.status_code, 200)
        self.assertEqual(en_redir.status_code, 308)
        self.assertEqual(es_resp.headers.get("Content-Language"), "es-MX")
        self.assertEqual(en_resp.headers.get("Content-Language"), "en")

        es_html = es_resp.get_data(as_text=True)
        en_html = en_resp.get_data(as_text=True)

        self.assertIn('<html lang="es-MX">', es_html)
        self.assertIn('<html lang="en">', en_html)

        # Canonical without www, unique per language
        self.assertEqual(es_html.count('rel="canonical"'), 1)
        self.assertEqual(en_html.count('rel="canonical"'), 1)
        self.assertIn('<link rel="canonical" href="https://praetor.lat/">', es_html)
        self.assertIn('<link rel="canonical" href="https://praetor.lat/en/">', en_html)
        self.assertNotIn("https://www.praetor.lat", es_html)
        self.assertNotIn("https://www.praetor.lat", en_html)

        # Reciprocal hreflang in both pages
        for body in (es_html, en_html):
            self.assertIn('<link rel="alternate" hreflang="es-MX" href="https://praetor.lat/">', body)
            self.assertIn('<link rel="alternate" hreflang="en" href="https://praetor.lat/en/">', body)
            self.assertIn('<link rel="alternate" hreflang="x-default" href="https://praetor.lat/">', body)

    def test_sitemap_and_robots_coherent_without_www(self):
        robots_resp = self.client.get("/robots.txt")
        sitemap_resp = self.client.get("/sitemap.xml")

        self.assertEqual(robots_resp.status_code, 200)
        self.assertEqual(sitemap_resp.status_code, 200)

        robots_text = robots_resp.get_data(as_text=True)
        sitemap_text = sitemap_resp.get_data(as_text=True)

        self.assertIn("Sitemap: https://praetor.lat/sitemap.xml", robots_text)
        self.assertNotIn("www.praetor.lat", robots_text)
        self.assertNotIn("www.praetor.lat", sitemap_text)

        root = ET.fromstring(sitemap_text)
        ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        locs = [el.text for el in root.findall("sm:url/sm:loc", ns)]
        self.assertEqual(locs, ["https://praetor.lat/", "https://praetor.lat/en/"])

    def test_gtm_is_injected_exactly_once_and_patch_is_idempotent(self):
        for path in ("/", "/en/"):
            html = self.client.get(path).get_data(as_text=True)
            self.assertEqual(len(re.findall(r"gtm\.js\?id=", html)), 1, f"Expected 1 GTM script on {path}")
            self.assertEqual(len(re.findall(r"ns\.html\?id=GTM-T8ZJBWL8", html)), 1, f"Expected 1 GTM noscript on {path}")
            self.assertEqual(html.count("GTM-T8ZJBWL8"), 2)

        with tempfile.TemporaryDirectory() as tmp:
            copy_en = Path(tmp) / "index.html"
            copy_en.write_text((seo_server.BASE_DIR / "en" / "index.html").read_text(encoding="utf-8"), encoding="utf-8")
            self.assertFalse(pricing_patch.patch_landing(copy_en))
            self.assertEqual(copy_en.read_text(encoding="utf-8").count("GTM-T8ZJBWL8"), 2)

    def test_json_ld_valid_and_prices_match_backend(self):
        for path in ("/", "/en/"):
            html = self.client.get(path).get_data(as_text=True)
            match = re.search(r'<script type="application/ld\+json">\s*(\{.*?\})\s*</script>', html, re.DOTALL)
            self.assertIsNotNone(match, f"Missing JSON-LD on {path}")
            data = json.loads(match.group(1))
            service_node = next(n for n in data["@graph"] if n.get("@type") == "Service")
            prices = {o["name"]: o["price"] for o in service_node["hasOfferCatalog"]["itemListElement"]}
            self.assertEqual(prices["Express"], "2999")
            self.assertEqual(prices["Pro"], "6999")
            self.assertEqual(prices["Corporate"], "10999")
            self.assertEqual(len(prices), 4)

    def test_conversion_events_and_no_pii_leakage(self):
        es_html = self.client.get("/").get_data(as_text=True)
        en_html = self.client.get("/en/").get_data(as_text=True)

        for body in (es_html, en_html):
            for ev in ("page_view", "scan_started", "scan_completed", "checkout_started"):
                self.assertIn(ev, body)
            self.assertNotIn("purchase", body)

        # Verify purchase fires only on verified paid /success/<report_id> and never leaks raw report_id
        report_id = "d" * 32
        import app as app_module
        with patch.object(
            app_module,
            "find_lead_by_report_id",
            return_value=(0, {"report_id": report_id, "status": "pending", "plan": "pro"}),
        ):
            unpaid = self.client.get(f"/success/{report_id}")
            self.assertEqual(unpaid.status_code, 200)
            self.assertIn("Confirmando tu pago", unpaid.get_data(as_text=True))
            self.assertIn("let paymentVerified = ('false' === 'true')", unpaid.get_data(as_text=True))
            self.assertEqual(self.client.get(f"/download/{report_id}").status_code, 404)

        with patch.object(
            app_module,
            "find_lead_by_report_id",
            return_value=(0, {"report_id": report_id, "status": "paid", "plan": "pro", "pdf_file": f"REPORT_{report_id}.pdf"}),
        ):
            paid = self.client.get(f"/success/{report_id}")
            self.assertEqual(paid.status_code, 200)
            paid_html = paid.get_data(as_text=True)
            self.assertIn("event: 'purchase'", paid_html)
            self.assertIn("verifiedAmount = Number('6999')", paid_html)
            # Ensure analyticsTxId is a hashed identifier, not the raw bearer report_id
            tx_match = re.search(r"const analyticsTxId = '([a-f0-9]+)'", paid_html)
            self.assertIsNotNone(tx_match)
            self.assertNotEqual(tx_match.group(1), report_id)

    def test_es_and_en_share_scan_and_checkout_endpoints(self):
        es_html = self.client.get("/").get_data(as_text=True)
        en_html = self.client.get("/en/").get_data(as_text=True)

        for body in (es_html, en_html):
            self.assertIn("fetch('/scan'", body)
            self.assertIn("fetch('/create-checkout-session'", body)

        fake_scan = {
            "domain": "example.com",
            "ip": "93.184.216.34",
            "risk_score": 15,
            "risk_level": "Low",
            "spf": "v=spf1 -all",
            "dmarc": "v=DMARC1; p=reject;",
            "ssl": {"issuer": "DigiCert"},
            "technologies": ["Cloudflare"],
            "risk_components": [],
            "errors": [],
        }
        with patch("seo_server.scan_target", return_value=fake_scan):
            resp = self.client.post("/scan", json={"domain": "example.com"})
            self.assertEqual(resp.status_code, 200)
            payload = resp.get_json()
            self.assertTrue(payload["spf_configured"])
            self.assertTrue(payload["dmarc_configured"])
            self.assertTrue(payload["ssl_ok"])

        fake_session = SimpleNamespace(
            id="cs_test_bilingual_1",
            url="https://checkout.stripe.com/c/pay/cs_test_bilingual_1",
        )
        import app as app_module
        with patch.object(app_module, "STRIPE_SECRET_KEY", "sk_test_bilingual"), patch.object(
            app_module, "DATABASE_URL", ""
        ), patch.object(
            app_module.stripe.checkout.Session, "create", return_value=fake_session
        ), patch(
            "scan_target.resolve_and_validate_domain", return_value=["93.184.216.34"]
        ):
            chk = self.client.post(
                "/create-checkout-session",
                json={"domain": "example.com", "email": "en@example.com", "plan": "express"},
            )
            self.assertEqual(chk.status_code, 200)
            self.assertEqual(chk.get_json()["url"], fake_session.url)

    def test_no_index_header_only_when_explicitly_enabled(self):
        with patch.dict("os.environ", {"NO_INDEX": "true"}):
            for path in ("/", "/en/", "/status"):
                resp = self.client.get(path)
                self.assertEqual(resp.headers.get("X-Robots-Tag"), "noindex, nofollow")

        with patch.dict("os.environ", {"NO_INDEX": "false"}):
            for path in ("/", "/en/", "/status"):
                resp = self.client.get(path)
                self.assertIsNone(resp.headers.get("X-Robots-Tag"))


if __name__ == "__main__":
    unittest.main()
