"""Regression tests for PRAETOR's Stripe Checkout session creation."""

import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import app as app_module


class CheckoutSessionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base_dir_patch = patch.object(app_module, "BASE_DIR", self.temp_dir.name)
        self.db_url_patch = patch.object(app_module, "DATABASE_URL", "")
        self.stripe_key_patch = patch.object(
            app_module, "STRIPE_SECRET_KEY", "sk_test_configured_for_unit_test"
        )
        self.base_dir_patch.start()
        self.db_url_patch.start()
        self.stripe_key_patch.start()
        self.client = app_module.app.test_client()

    def tearDown(self):
        self.stripe_key_patch.stop()
        self.db_url_patch.stop()
        self.base_dir_patch.stop()
        self.temp_dir.cleanup()

    def test_express_checkout_uses_dashboard_payment_method_configuration(self):
        fake_session = SimpleNamespace(
            id="cs_test_express_123",
            url="https://checkout.stripe.com/c/pay/cs_test_express_123",
        )

        with patch.object(
            app_module.stripe.checkout.Session,
            "create",
            return_value=fake_session,
        ) as create_session, patch(
            "scan_target.resolve_and_validate_domain",
            return_value=["93.184.216.34"],
        ):
            response = self.client.post(
                "/create-checkout-session",
                json={
                    "domain": "example.com",
                    "email": "buyer@example.com",
                    "plan": "express",
                },
            )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["session_id"], fake_session.id)
        self.assertEqual(payload["url"], fake_session.url)

        kwargs = create_session.call_args.kwargs
        self.assertNotIn("payment_method_types", kwargs)
        self.assertEqual(kwargs["mode"], "payment")
        self.assertEqual(kwargs["line_items"][0]["price_data"]["currency"], "mxn")
        self.assertEqual(kwargs["line_items"][0]["price_data"]["unit_amount"], 299900)
        self.assertEqual(kwargs["metadata"]["plan"], "express")

    def test_controlled_plan_gating_allows_express_and_rejects_pro_corporate_monitoring(self):
        """Only express is enabled for checkout/webhook; pro, corporate and monitoring are rejected while preserving price catalog."""
        self.assertEqual(
            app_module.PLAN_PRICES_MXN_CENTS,
            {
                "express": 299900,
                "pro": 699900,
                "corporate": 1099900,
                "monitoring": 399900,
            },
        )
        self.assertEqual(app_module.ENABLED_CHECKOUT_PLANS, {"express"})

        with patch.object(
            app_module.stripe.checkout.Session,
            "create",
        ) as create_session, patch(
            "scan_target.resolve_and_validate_domain",
            return_value=["93.184.216.34"],
        ):
            for blocked_plan in ("pro", "corporate", "monitoring"):
                response = self.client.post(
                    "/create-checkout-session",
                    json={
                        "domain": "example.com",
                        "email": "buyer@example.com",
                        "plan": blocked_plan,
                    },
                )
                self.assertEqual(response.status_code, 403, f"{blocked_plan} should be rejected")
                self.assertIn("habilitación controlada", response.get_json()["error"])
            create_session.assert_not_called()

        with patch.object(app_module, "STRIPE_WEBHOOK_SECRET", "whsec_test_gate"), patch(
            "scan_target.scan_target"
        ) as mock_scan, patch(
            "report_generator.generate_report"
        ) as mock_pdf, patch(
            "email_sender.enviar_reporte_por_email"
        ) as mock_email:
            for blocked_plan in ("pro", "corporate", "monitoring"):
                event_id = f"evt_blocked_{blocked_plan}_1"
                session_id = f"cs_test_blocked_{blocked_plan}"
                report_id = f"rep_{blocked_plan}_123456"
                # Pre-existing pending session from before plan lock
                app_module.db_upsert_lead({
                    "email": "buyer@example.com",
                    "domain": "example.com",
                    "report_id": report_id,
                    "plan": blocked_plan,
                    "status": "pending",
                })
                blocked_event = {
                    "id": event_id,
                    "type": "checkout.session.completed",
                    "data": {
                        "object": {
                            "id": session_id,
                            "payment_status": "paid",
                            "amount_total": app_module.PLAN_PRICES_MXN_CENTS[blocked_plan],
                            "currency": "mxn",
                            "customer_details": {"email": "buyer@example.com"},
                            "metadata": {
                                "report_id": report_id,
                                "domain": "example.com",
                                "email": "buyer@example.com",
                                "plan": blocked_plan,
                            },
                        }
                    },
                }
                with patch.object(
                    app_module.stripe.Webhook, "construct_event", return_value=blocked_event
                ):
                    wh_resp = self.client.post(
                        "/webhook/stripe",
                        data="{}",
                        headers={"Stripe-Signature": "t=1,v1=sig"},
                    )
                self.assertEqual(wh_resp.status_code, 200)
                payload = wh_resp.get_json()
                self.assertEqual(payload["status"], "quarantined_for_manual_review")
                self.assertEqual(payload["event_id"], event_id)
                self.assertEqual(payload["session_id"], session_id)
                self.assertEqual(payload["review_status"], "pending_manual_review")

                # Duplicate webhook event for disabled plan must be idempotent
                with patch.object(
                    app_module.stripe.Webhook, "construct_event", return_value=blocked_event
                ):
                    dup_resp = self.client.post(
                        "/webhook/stripe",
                        data="{}",
                        headers={"Stripe-Signature": "t=1,v1=sig"},
                    )
                self.assertEqual(dup_resp.status_code, 200)
                self.assertEqual(dup_resp.get_json()["status"], "already_quarantined")

                # Lead must NOT be marked paid or delivered, and download must remain blocked
                _, lead = app_module.find_lead_by_report_id(report_id)
                self.assertEqual(lead["status"], "pending")
                self.assertEqual(self.client.get(f"/download/{report_id}").status_code, 404)

            mock_scan.assert_not_called()
            mock_pdf.assert_not_called()
            mock_email.assert_not_called()

            quarantined = app_module._file_load_quarantine()
            self.assertEqual(len(quarantined), 3)
            self.assertEqual(
                {q["plan"] for q in quarantined},
                {"pro", "corporate", "monitoring"},
            )
            for q in quarantined:
                for field in ("event_id", "session_id", "plan", "amount_total", "currency", "created_at", "review_status"):
                    self.assertIsNotNone(q.get(field))

    def test_disabled_plan_webhook_invalid_signature_and_persistence_failure(self):
        """Invalid signature must return 400; persistence failure must return 500 (never 200)."""
        with patch.object(app_module, "STRIPE_WEBHOOK_SECRET", "whsec_test_gate"):
            with patch.object(
                app_module.stripe.Webhook,
                "construct_event",
                side_effect=app_module.stripe.error.SignatureVerificationError("bad sig", "sig"),
            ):
                bad_sig = self.client.post(
                    "/webhook/stripe",
                    data="{}",
                    headers={"Stripe-Signature": "t=1,v1=bad"},
                )
            self.assertEqual(bad_sig.status_code, 400)
            self.assertEqual(app_module._file_load_quarantine(), [])

            paid_pro_event = {
                "id": "evt_pro_persist_fail",
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": "cs_test_pro_persist_fail",
                        "payment_status": "paid",
                        "amount_total": 699900,
                        "currency": "mxn",
                        "customer_details": {"email": "buyer@example.com"},
                        "metadata": {
                            "report_id": "rep_pro_persist_fail_1",
                            "domain": "example.com",
                            "email": "buyer@example.com",
                            "plan": "pro",
                        },
                    }
                },
            }
            with patch.object(
                app_module.stripe.Webhook, "construct_event", return_value=paid_pro_event
            ), patch.object(
                app_module, "_file_save_quarantine", side_effect=OSError("disk full")
            ):
                fail_resp = self.client.post(
                    "/webhook/stripe",
                    data="{}",
                    headers={"Stripe-Signature": "t=1,v1=sig"},
                )
            self.assertEqual(fail_resp.status_code, 500)
            self.assertEqual(fail_resp.get_json()["status"], "quarantine_persistence_failed")

    def test_distinct_event_ids_sharing_session_id_are_deduplicated_without_data_loss(self):
        """Two different event_id values with the same session_id must deduplicate without losing stored session info."""
        shared_session_id = "cs_test_shared_session_99"
        first_event = {
            "id": "evt_first_111",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": shared_session_id,
                    "payment_status": "paid",
                    "amount_total": 699900,
                    "currency": "mxn",
                    "customer_details": {"email": "buyer@example.com"},
                    "metadata": {
                        "report_id": "rep_shared_99",
                        "domain": "example.com",
                        "email": "buyer@example.com",
                        "plan": "pro",
                    },
                }
            },
        }
        second_event = {
            "id": "evt_second_222",
            "type": "checkout.session.completed",
            "data": dict(first_event["data"]),
        }

        with patch.object(app_module, "STRIPE_WEBHOOK_SECRET", "whsec_test_gate"), patch(
            "scan_target.scan_target"
        ) as mock_scan:
            with patch.object(app_module.stripe.Webhook, "construct_event", return_value=first_event):
                r1 = self.client.post("/webhook/stripe", data="{}", headers={"Stripe-Signature": "t=1,v1=sig"})
            with patch.object(app_module.stripe.Webhook, "construct_event", return_value=second_event):
                r2 = self.client.post("/webhook/stripe", data="{}", headers={"Stripe-Signature": "t=1,v1=sig"})

        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.get_json()["status"], "quarantined_for_manual_review")
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.get_json()["status"], "already_quarantined")
        mock_scan.assert_not_called()

        records = app_module._file_load_quarantine()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["session_id"], shared_session_id)
        self.assertEqual(records[0]["event_id"], "evt_first_111")
        self.assertEqual(records[0]["amount_total"], 699900)
        self.assertEqual(records[0]["payment_status"], "paid")
        self.assertEqual(records[0]["review_status"], "pending_manual_review")

    def test_require_database_fail_closed_rejects_checkout_and_webhook_without_database_url(self):
        """When REQUIRE_DATABASE=true and DATABASE_URL is empty, checkout and webhook must fail closed with 503."""
        with patch.dict("os.environ", {"REQUIRE_DATABASE": "true"}), patch.object(
            app_module, "STRIPE_WEBHOOK_SECRET", "whsec_test_gate"
        ):
            chk = self.client.post(
                "/create-checkout-session",
                json={"domain": "example.com", "email": "buyer@example.com", "plan": "express"},
            )
            self.assertEqual(chk.status_code, 503)
            self.assertIn("Database persistence is required", chk.get_json()["error"])

            wh = self.client.post("/webhook/stripe", data="{}", headers={"Stripe-Signature": "t=1,v1=sig"})
            self.assertEqual(wh.status_code, 503)
            self.assertIn("Database persistence is required", wh.get_json()["error"])

            status_resp = self.client.get("/status")
            self.assertTrue(status_resp.get_json()["config_checks"]["require_database"])
            self.assertFalse(status_resp.get_json()["config_checks"]["database_persistent"])

    def test_dockerfile_sets_writable_home_tmp_for_nonroot_user(self):
        """Dockerfile must configure HOME=/tmp so non-root praetoruser avoids /nonexistent permission errors."""
        import os

        dockerfile_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Dockerfile"
        )
        with open(dockerfile_path, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn("HOME=/tmp", content)
        self.assertIn("USER praetoruser", content)
        self.assertIn("gunicorn seo_server:app", content)

    def test_unknown_plan_is_rejected_without_calling_stripe(self):
        with patch.object(
            app_module.stripe.checkout.Session,
            "create",
        ) as create_session, patch(
            "scan_target.resolve_and_validate_domain",
            return_value=["93.184.216.34"],
        ):
            response = self.client.post(
                "/create-checkout-session",
                json={
                    "domain": "example.com",
                    "email": "buyer@example.com",
                    "plan": "not-a-plan",
                },
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["error"], "Plan no válido")
        create_session.assert_not_called()

    def test_private_ip_or_internal_domain_rejected_before_stripe(self):
        with patch.object(
            app_module.stripe.checkout.Session,
            "create",
        ) as create_session:
            for bad_domain in ("127.0.0.1", "169.254.169.254", "internal.local", "localhost"):
                response = self.client.post(
                    "/create-checkout-session",
                    json={
                        "domain": bad_domain,
                        "email": "buyer@example.com",
                        "plan": "express",
                    },
                )
                self.assertEqual(response.status_code, 400)
            create_session.assert_not_called()

    def test_end_to_end_checkout_webhook_idempotency_and_paid_report_download(self):
        """Full payment lifecycle: checkout -> blocked download -> signed webhook -> idempotency -> paid PDF download."""
        fake_session = SimpleNamespace(
            id="cs_test_e2e_999",
            url="https://checkout.stripe.com/c/pay/cs_test_e2e_999",
        )
        fake_scan_result = {
            "domain": "example.com",
            "ip": "93.184.216.34",
            "risk_score": 35,
            "spf": "v=spf1 -all",
            "dmarc": "v=DMARC1; p=reject;",
            "ssl": {"issuer": "DigiCert", "valid_to": "2027-01-01"},
            "ports": [80, 443],
            "risk_components": [{"issue": "Missing HSTS header", "points": 10}],
            "errors": [],
        }

        with patch.object(
            app_module, "STRIPE_WEBHOOK_SECRET", "whsec_test_e2e_secret"
        ), patch.object(
            app_module, "PDF_DIR", self.temp_dir.name
        ), patch.object(
            app_module.stripe.checkout.Session, "create", return_value=fake_session
        ), patch(
            "scan_target.resolve_and_validate_domain", return_value=["93.184.216.34"]
        ), patch(
            "scan_target.scan_target", return_value=fake_scan_result
        ) as mock_scan, patch(
            "email_sender.enviar_reporte_por_email", return_value=True
        ) as mock_email:
            # 1. Create checkout session
            checkout_resp = self.client.post(
                "/create-checkout-session",
                json={"domain": "example.com", "email": "ceo@example.com", "plan": "express"},
            )
            self.assertEqual(checkout_resp.status_code, 200)
            report_id = checkout_resp.get_json()["report_id"]
            self.assertEqual(len(report_id), 32)

            # 2. Before webhook confirmation (pending): download MUST be blocked (404),
            # while /success/<report_id> renders the waiting state without free download or purchase event.
            self.assertEqual(self.client.get(f"/download/{report_id}").status_code, 404)
            self.assertEqual(self.client.head(f"/download/{report_id}").status_code, 404)
            pending_success = self.client.get(f"/success/{report_id}")
            self.assertEqual(pending_success.status_code, 200)
            pending_html = pending_success.get_data(as_text=True)
            self.assertIn("Confirmando tu pago", pending_html)
            self.assertIn("'false' === 'true'", pending_html)
            # Unknown report_id MUST remain 404
            self.assertEqual(self.client.get("/success/nonexistent12345").status_code, 404)

            # 3. Unpaid webhook event must be rejected (400) and keep download blocked
            unpaid_event = {
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": "cs_test_e2e_999",
                        "payment_status": "unpaid",
                        "customer_details": {"email": "ceo@example.com"},
                        "metadata": {
                            "report_id": report_id,
                            "domain": "example.com",
                            "email": "ceo@example.com",
                            "plan": "express",
                        },
                    }
                },
            }
            with patch.object(
                app_module.stripe.Webhook, "construct_event", return_value=unpaid_event
            ):
                unpaid_resp = self.client.post(
                    "/webhook/stripe",
                    data="{}",
                    headers={"Stripe-Signature": "t=1,v1=sig"},
                )
                self.assertEqual(unpaid_resp.status_code, 400)
            self.assertEqual(self.client.get(f"/download/{report_id}").status_code, 404)

            # 4. Paid webhook event generates real PDF and marks lead paid
            paid_event = {
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": "cs_test_e2e_999",
                        "payment_status": "paid",
                        "customer_details": {"email": "ceo@example.com"},
                        "metadata": {
                            "report_id": report_id,
                            "domain": "example.com",
                            "email": "ceo@example.com",
                            "plan": "express",
                        },
                    }
                },
            }
            with patch.object(
                app_module.stripe.Webhook, "construct_event", return_value=paid_event
            ):
                webhook_resp = self.client.post(
                    "/webhook/stripe",
                    data="{}",
                    headers={"Stripe-Signature": "t=1,v1=sig"},
                )
                self.assertEqual(webhook_resp.status_code, 200)
                self.assertEqual(webhook_resp.get_json()["status"], "ok")

                # 5. Replay of the exact same webhook session is idempotent
                replay_resp = self.client.post(
                    "/webhook/stripe",
                    data="{}",
                    headers={"Stripe-Signature": "t=1,v1=sig"},
                )
                self.assertEqual(replay_resp.status_code, 200)
                self.assertEqual(replay_resp.get_json()["status"], "already_processed")

            self.assertEqual(mock_scan.call_count, 1)
            self.assertEqual(mock_email.call_count, 1)

            # 6. Now success page and PDF download succeed with real PDF content
            success_resp = self.client.get(f"/success/{report_id}")
            self.assertEqual(success_resp.status_code, 200)
            self.assertIn("'true' === 'true'", success_resp.get_data(as_text=True))

            head_resp = self.client.head(f"/download/{report_id}")
            self.assertEqual(head_resp.status_code, 200)

            dl_resp = self.client.get(f"/download/{report_id}")
            self.assertEqual(dl_resp.status_code, 200)
            self.assertEqual(dl_resp.mimetype, "application/pdf")
            self.assertTrue(dl_resp.data.startswith(b"%PDF-"))
            self.assertGreater(len(dl_resp.data), 500)

            # 7. Persistence after simulated restart (fresh test client reading persisted files)
            fresh_client = app_module.app.test_client()
            dl_after_restart = fresh_client.get(f"/download/{report_id}")
            self.assertEqual(dl_after_restart.status_code, 200)
            self.assertTrue(dl_after_restart.data.startswith(b"%PDF-"))

    def test_smtp_failure_still_records_paid_and_allows_pdf_download(self):
        """If SMTP delivery fails, payment and PDF download must still succeed and record email_status=failed."""
        fake_session = SimpleNamespace(
            id="cs_test_smtp_fail_1",
            url="https://checkout.stripe.com/c/pay/cs_test_smtp_fail_1",
        )
        fake_scan_result = {
            "domain": "example.com",
            "ip": "93.184.216.34",
            "risk_score": 40,
            "risk_level": "Medium",
            "spf": None,
            "dmarc": None,
            "ssl": {"error": "[SSL: SSLV3_ALERT_HANDSHAKE_FAILURE] sslv3 alert handshake failure (_ssl.c:1006)"},
            "http": {"status_code": 403, "access_limited": True, "title": None},
            "mx": [{"exchange": "mx1.alestra.net.mx", "preference": 10}],
            "risk_components": [{"issue": "Fallo de negociación SSL/TLS en el dominio", "points": 40}],
            "recommendations": [],
            "errors": [],
        }

        with patch.object(
            app_module, "STRIPE_WEBHOOK_SECRET", "whsec_test_smtp_secret"
        ), patch.object(
            app_module, "PDF_DIR", self.temp_dir.name
        ), patch.object(
            app_module.stripe.checkout.Session, "create", return_value=fake_session
        ), patch(
            "scan_target.resolve_and_validate_domain", return_value=["93.184.216.34"]
        ), patch(
            "scan_target.scan_target", return_value=fake_scan_result
        ), patch(
            "email_sender.enviar_reporte_por_email", return_value=False
        ):
            checkout_resp = self.client.post(
                "/create-checkout-session",
                json={"domain": "example.com", "email": "buyer@example.com", "plan": "express"},
            )
            self.assertEqual(checkout_resp.status_code, 200)
            report_id = checkout_resp.get_json()["report_id"]

            paid_event = {
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "id": "cs_test_smtp_fail_1",
                        "payment_status": "paid",
                        "customer_details": {"email": "buyer@example.com"},
                        "metadata": {
                            "report_id": report_id,
                            "domain": "example.com",
                            "email": "buyer@example.com",
                            "plan": "express",
                        },
                    }
                },
            }
            with patch.object(
                app_module.stripe.Webhook, "construct_event", return_value=paid_event
            ):
                webhook_resp = self.client.post(
                    "/webhook/stripe",
                    data="{}",
                    headers={"Stripe-Signature": "t=1,v1=sig"},
                )
            self.assertEqual(webhook_resp.status_code, 200)
            self.assertEqual(webhook_resp.get_json()["status"], "ok")

            _, lead = app_module.find_lead_by_report_id(report_id)
            self.assertEqual(lead["status"], "paid")
            self.assertEqual(lead["email_status"], "failed")

            dl_resp = self.client.get(f"/download/{report_id}")
            self.assertEqual(dl_resp.status_code, 200)
            self.assertTrue(dl_resp.data.startswith(b"%PDF-"))

    def test_status_exposes_safe_config_booleans_without_secrets(self):
        """Production config checks must expose booleans only and never leak secret values."""
        with patch.object(app_module, "STRIPE_SECRET_KEY", "sk_live_SUPER_SECRET_DO_NOT_LEAK"), patch.object(
            app_module, "STRIPE_WEBHOOK_SECRET", "whsec_SUPER_SECRET_DO_NOT_LEAK"
        ), patch.object(app_module, "GMAIL_USER", "ops@praetor.lat"), patch.object(
            app_module, "GMAIL_APP_PASSWORD", "app_pass_SUPER_SECRET"
        ):
            resp = self.client.get("/status")
            self.assertEqual(resp.status_code, 200)
            text = resp.get_data(as_text=True)
            self.assertNotIn("SUPER_SECRET", text)
            data = resp.get_json()
            self.assertTrue(data["config_checks"]["stripe_secret_configured"])
            self.assertTrue(data["config_checks"]["stripe_webhook_configured"])
            self.assertTrue(data["config_checks"]["smtp_configured"])


if __name__ == "__main__":
    unittest.main()
