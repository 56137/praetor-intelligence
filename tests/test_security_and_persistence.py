"""Security, persistence, report generation, and email delivery tests for PRAETOR."""

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import app as app_module
import email_sender
import monitor
import scan_target


class SSRFProtectionTests(unittest.TestCase):
    def test_rejects_private_loopback_and_metadata_ips(self):
        for private_ip in (
            "127.0.0.1",
            "10.0.0.1",
            "172.16.5.4",
            "192.168.1.10",
            "169.254.169.254",
            "0.0.0.0",
            "::1",
            "fe80::1",
        ):
            self.assertFalse(scan_target._is_public_ip(private_ip), f"Expected {private_ip} to be blocked")
            self.assertFalse(scan_target._is_valid_domain(private_ip))

        self.assertTrue(scan_target._is_public_ip("93.184.216.34"))
        self.assertTrue(scan_target._is_public_ip("8.8.8.8"))

    def test_rejects_domain_resolving_to_private_ip(self):
        with patch(
            "scan_target.socket.getaddrinfo",
            return_value=[(2, 1, 6, "", ("169.254.169.254", 0))],
        ):
            with self.assertRaises(scan_target.SSRFBlockedError):
                scan_target.resolve_and_validate_domain("rebind.example.com")

            with self.assertRaises(scan_target.SSRFBlockedError):
                scan_target.scan_target("rebind.example.com", depth="express")

    def test_blocks_http_redirect_to_internal_metadata_host(self):
        redirect_response = MagicMock()
        redirect_response.status_code = 302
        redirect_response.headers = {"Location": "http://169.254.169.254/latest/meta-data/"}

        def fake_getaddrinfo(host, *_args, **_kwargs):
            if host == "public.example.com":
                return [(2, 1, 6, "", ("93.184.216.34", 0))]
            return [(2, 1, 6, "", ("169.254.169.254", 0))]

        with patch("scan_target.socket.getaddrinfo", side_effect=fake_getaddrinfo), patch(
            "scan_target.requests.get", return_value=redirect_response
        ) as mock_get:
            with self.assertRaises(scan_target.SSRFBlockedError):
                scan_target.fetch_http_info("public.example.com")
            self.assertEqual(mock_get.call_count, 1)


class AuthenticationFailClosedTests(unittest.TestCase):
    def setUp(self):
        self.client = app_module.app.test_client()

    def test_leads_blocks_access_when_admin_token_is_empty(self):
        with patch.object(app_module, "ADMIN_TOKEN", ""), patch.dict(
            os.environ, {"ADMIN_TOKEN": ""}, clear=False
        ):
            resp = self.client.get("/leads")
            self.assertIn(resp.status_code, (401, 503))

    def test_leads_requires_matching_admin_token(self):
        with patch.object(app_module, "ADMIN_TOKEN", "secret-admin-token"), patch.object(
            app_module, "db_get_all_leads", return_value=[{"domain": "example.com"}]
        ):
            self.assertEqual(self.client.get("/leads").status_code, 401)
            self.assertEqual(
                self.client.get("/leads", headers={"Authorization": "Bearer wrong"}).status_code,
                401,
            )
            ok_resp = self.client.get(
                "/leads", headers={"Authorization": "Bearer secret-admin-token"}
            )
            self.assertEqual(ok_resp.status_code, 200)
            self.assertEqual(len(ok_resp.get_json()), 1)

    def test_cron_monitor_blocks_when_cron_secret_is_empty(self):
        with patch.object(app_module, "CRON_SECRET", ""), patch.dict(
            os.environ, {"CRON_SECRET": ""}, clear=False
        ):
            resp = self.client.post("/cron/monitor")
            self.assertIn(resp.status_code, (403, 503))


class ReportAndEmailIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.pdf_dir = os.path.join(self.temp_dir.name, "pdf_reports")
        os.makedirs(self.pdf_dir, exist_ok=True)
        self.base_patch = patch.object(app_module, "BASE_DIR", self.temp_dir.name)
        self.pdf_patch = patch.object(app_module, "PDF_DIR", self.pdf_dir)
        self.db_patch = patch.object(app_module, "DATABASE_URL", "")
        self.base_patch.start()
        self.pdf_patch.start()
        self.db_patch.start()

    def tearDown(self):
        self.db_patch.stop()
        self.pdf_patch.stop()
        self.base_patch.stop()
        self.temp_dir.cleanup()

    def test_failed_scan_does_not_produce_error_pdf(self):
        failed_scan = {"domain": "nonexistent.example", "ip": None, "risk_score": None, "errors": ["DNS resolution error"]}
        with patch("scan_target.scan_target", return_value=failed_scan):
            with self.assertRaises(RuntimeError):
                app_module.generate_pdf_with_id("nonexistent.example", report_id="FAIL1234")

        expected_pdf = os.path.join(self.pdf_dir, "REPORT_FAIL1234.pdf")
        self.assertFalse(os.path.exists(expected_pdf))

    def test_missing_smtp_credentials_returns_false_not_true(self):
        with patch.dict(
            os.environ,
            {"GMAIL_USER": "", "GMAIL_APP_PASSWORD": "", "SMTP_USER": "", "SMTP_PASSWORD": ""},
            clear=False,
        ):
            self.assertFalse(
                email_sender.enviar_reporte_por_email(
                    "client@example.com", "example.com", "REPORT_TEST.pdf"
                )
            )


class PostgresAndMonitorPersistenceTests(unittest.TestCase):
    def test_postgres_persistence_used_when_database_url_configured(self):
        fake_conn = MagicMock()
        fake_cursor = MagicMock()
        fake_conn.cursor.return_value.__enter__.return_value = fake_cursor
        fake_cursor.fetchall.return_value = [
            {
                "id": 1,
                "email": "client@example.com",
                "domain": "example.com",
                "report_id": "RPT12345",
                "plan": "pro",
                "status": "paid",
                "created_at": "2026-11-15T10:00:00",
                "paid_date": "2026-11-15T10:01:00",
                "stripe_session": "cs_test_1",
                "pdf_file": "REPORT_RPT12345.pdf",
                "email_status": "sent",
                "scan_error": None,
            }
        ]

        with patch.object(app_module, "DATABASE_URL", "postgresql://u:p@localhost:5432/praetor"), patch.object(
            app_module, "PSYCOPG2_AVAILABLE", True
        ), patch.object(app_module, "_DB_INITIALIZED", True), patch.object(
            app_module, "_get_conn", return_value=fake_conn
        ):
            self.assertTrue(app_module._use_db())
            leads = app_module.db_get_all_leads()
            self.assertEqual(len(leads), 1)
            self.assertEqual(leads[0]["report_id"], "RPT12345")

            app_module.db_upsert_lead(
                {
                    "email": "client@example.com",
                    "domain": "example.com",
                    "report_id": "RPT12345",
                    "plan": "pro",
                    "status": "pending",
                }
            )
            self.assertTrue(fake_conn.commit.called)

    def test_monitor_history_does_not_corrupt_leads_json_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            leads_path = os.path.join(tmp, "leads.json")
            history_path = os.path.join(tmp, "scan_history.json")
            with open(leads_path, "w", encoding="utf-8") as f:
                f.write('[{"email": "a@b.com", "domain": "example.com", "report_id": "111"}]')

            with patch.object(monitor, "LEADS_FILE", leads_path), patch.object(
                monitor, "SCAN_HISTORY_FILE", history_path
            ), patch.object(monitor, "_use_db", return_value=False):
                monitor.store_scan("example.com", {"scanned_at": "2026-11-15T00:00:00Z", "risk_score": 20})
                prev = monitor.get_previous_scan("example.com")
                self.assertIsNotNone(prev)
                self.assertEqual(prev["risk_score"], 20)
                with open(leads_path, "r", encoding="utf-8") as f:
                    self.assertTrue(f.read().startswith("["))


class DnsAndHttpErrorDistinctionTests(unittest.TestCase):
    def test_nodata_and_timeout_produce_distinct_dns_messages(self):
        import dns.resolver

        mock_resolver = MagicMock()
        mock_resolver.resolve.side_effect = [
            [],  # MX
            dns.resolver.NoAnswer(),  # TXT
            dns.resolver.NoAnswer(),  # _dmarc
        ]
        with patch("scan_target.dns.resolver.Resolver", return_value=mock_resolver), patch(
            "scan_target.resolve_and_validate_domain", return_value=["15.197.225.128"]
        ), patch("scan_target.query_ssl", return_value={"error": None}), patch(
            "scan_target.fetch_http_info", return_value={"error": None, "headers": {}, "html": ""}
        ):
            res_nodata = scan_target.scan_target("automoney.com", depth="express")
        self.assertIn("No SPF record found", res_nodata["errors"])
        self.assertIn("No DMARC record found", res_nodata["errors"])
        self.assertFalse(any("TXT lookup" in e for e in res_nodata["errors"]))

        mock_resolver_timeout = MagicMock()
        mock_resolver_timeout.resolve.side_effect = [
            [],  # MX
            dns.resolver.Timeout(),  # TXT
            dns.resolver.Timeout(),  # _dmarc
        ]
        with patch("scan_target.dns.resolver.Resolver", return_value=mock_resolver_timeout), patch(
            "scan_target.resolve_and_validate_domain", return_value=["15.197.225.128"]
        ), patch("scan_target.query_ssl", return_value={"error": None}), patch(
            "scan_target.fetch_http_info", return_value={"error": None, "headers": {}, "html": ""}
        ):
            res_timeout = scan_target.scan_target("automoney.com", depth="express")
        self.assertTrue(any("TXT lookup failed (DNS resolution error)" in e for e in res_timeout["errors"]))
        self.assertTrue(any("DMARC lookup failed (DNS resolution error)" in e for e in res_timeout["errors"]))

    def test_fetch_http_info_records_redirect_chain_and_error_detail(self):
        import requests

        redirect_resp = MagicMock()
        redirect_resp.status_code = 301
        redirect_resp.headers = {"Location": "http://auto-money.co.uk"}

        with patch("scan_target.resolve_and_validate_domain", return_value=["15.197.225.128"]), patch(
            "scan_target.requests.get",
            side_effect=[
                redirect_resp,
                requests.ConnectTimeout("timed out"),
                redirect_resp,
                requests.ConnectTimeout("timed out"),
            ],
        ):
            info = scan_target.fetch_http_info("automoney.com", timeout=2.0)

        self.assertIn("ConnectTimeout", info["error"])
        self.assertGreaterEqual(len(info["redirect_chain"]), 1)
        self.assertEqual(info["redirect_chain"][0]["location"], "http://auto-money.co.uk")

    def test_fetch_http_info_records_403_waf_as_access_limited_without_spoofing_ua(self):
        forbidden_resp = MagicMock()
        forbidden_resp.status_code = 403
        forbidden_resp.url = "https://example.com"
        forbidden_resp.headers = {"Server": "openresty", "Content-Type": "text/html"}
        forbidden_resp.text = "<html><title>403 Forbidden</title></html>"

        with patch("scan_target.resolve_and_validate_domain", return_value=["93.184.216.34"]), patch(
            "scan_target.requests.get", return_value=forbidden_resp
        ) as mock_get:
            info = scan_target.fetch_http_info("example.com", timeout=2.0)

        self.assertTrue(info["access_limited"])
        self.assertEqual(info["status_code"], 403)
        self.assertIsNone(info["title"])
        self.assertIn("403", info["title_note"])
        self.assertEqual(mock_get.call_args.kwargs["headers"]["User-Agent"], "PRAETOR-Scanner/1.0")

    def test_risk_and_recommendations_distinguish_tls_handshake_and_use_mx_provider(self):
        report = {
            "domain": "ejemplo.com.mx",
            "ip": "64.29.145.9",
            "mx": [{"exchange": "mx1.alestra.net.mx", "preference": 10}],
            "spf": None,
            "dmarc": None,
            "ssl": {"error": "[SSL: SSLV3_ALERT_HANDSHAKE_FAILURE] sslv3 alert handshake failure (_ssl.c:1006)"},
            "http": {"status_code": 403, "access_limited": True, "title": None, "server": "openresty"},
            "www": {
                "domain": "www.ejemplo.com.mx",
                "resolved": True,
                "ssl": {"issuer": "DigiCert", "not_after": "Dec 31 23:59:59 2027 GMT", "error": None},
                "http": {"status_code": 200, "title": "Sitio Oficial", "access_limited": False},
            },
            "technologies": [],
            "errors": [],
        }
        scored = scan_target.compute_risk_score(report)
        issues = [c["issue"] for c in scored["risk_components"]]
        self.assertTrue(any("Fallo de negociación SSL/TLS" in i for i in issues))
        self.assertFalse(any("expired" in i.lower() for i in issues))

        rec_text = " ".join(
            f"{r['title']} {r['description']} {r['action']}" for r in scored["recommendations"]
        )
        self.assertIn("Alestra", rec_text)
        self.assertIn("_dmarc.ejemplo.com.mx", rec_text)
        self.assertNotIn("(_ssl.c:1006)", rec_text)

        import report_generator
        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_out = os.path.join(tmpdir, "test_es.pdf")
            report_generator.generate_report(scored, output_path=pdf_out)
            self.assertTrue(os.path.exists(pdf_out))
            with open(pdf_out, "rb") as f:
                pdf_bytes = f.read()
            self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
            # Verify single-page Express report (ReportLab writes "/Count 1" for 1 page)
            self.assertIn(b"/Count 1", pdf_bytes)


class MonitoringCronTests(unittest.TestCase):
    def setUp(self):
        self.client = app_module.app.test_client()

    def test_diff_scans_tracks_http_availability_and_has_changes(self):
        prev = {"spf": None, "dmarc": None, "ssl": {"error": None}, "http": {"error": "timeout"}, "risk_score": 40}
        curr = {"spf": None, "dmarc": None, "ssl": {"error": None}, "http": {"error": None}, "risk_score": 40}
        diff = monitor.diff_scans(prev, curr)
        self.assertIn("HTTP availability", diff["resolved"])
        self.assertTrue(diff["has_changes"])

    def test_cron_monitor_deduplicates_paid_monitoring_leads(self):
        leads = [
            {"domain": "automoney.com", "plan": "monitoring", "status": "paid"},
            {"domain": "automoney.com", "plan": "monitoring", "status": "paid"},
            {"domain": "unpaid.com", "plan": "monitoring", "status": "pending"},
        ]
        with patch.object(app_module, "CRON_SECRET", "cron-secret"), patch.object(
            app_module, "db_get_all_leads", return_value=leads
        ), patch("monitor.run_monitor", return_value={"is_first_scan": False, "diff": {"summary": "ok", "score_change": 0, "has_changes": False}}) as mock_run:
            resp = self.client.post("/cron/monitor", headers={"X-Cron-Secret": "cron-secret"})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["scanned"], 1)
        mock_run.assert_called_once_with("automoney.com", depth="pro")


if __name__ == "__main__":
    unittest.main()
