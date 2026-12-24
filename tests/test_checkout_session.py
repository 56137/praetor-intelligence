"""Regression tests for PRAETOR's Stripe Checkout session creation."""

import os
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
        self.price_env_patch = patch.dict(os.environ, {
            "STRIPE_TEST_PRICE_EXPRESS": "price_test_express",
            "STRIPE_TEST_PRICE_PRO": "price_test_pro",
            "STRIPE_TEST_PRICE_CORPORATE": "price_test_corporate",
            "STRIPE_TEST_PRICE_MONITORING": "price_test_monitoring",
        })
        self.price_env_patch.start()
        self.client = app_module.app.test_client()

    def tearDown(self):
        self.price_env_patch.stop()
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
        self.assertEqual(
            kwargs["line_items"][0]["price"],
            "price_test_express",
        )
        self.assertNotIn("price_data", kwargs["line_items"][0])
        self.assertEqual(kwargs["metadata"]["plan"], "express")

    def test_monitoring_checkout_keeps_subscription_pricing(self):
        fake_session = SimpleNamespace(
            id="cs_test_monitoring_123",
            url="https://checkout.stripe.com/c/pay/cs_test_monitoring_123",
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
                    "plan": "monitoring",
                },
            )

        self.assertEqual(response.status_code, 200)
        kwargs = create_session.call_args.kwargs
        self.assertNotIn("payment_method_types", kwargs)
        self.assertEqual(kwargs["mode"], "subscription")
        self.assertEqual(
            kwargs["line_items"][0]["price"],
            "price_test_monitoring",
        )
        self.assertEqual(kwargs["mode"], "subscription")
        self.assertNotIn("price_data", kwargs["line_items"][0])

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

            # 2. Before webhook confirmation, download and success page MUST be blocked (404)
            self.assertEqual(self.client.get(f"/download/{report_id}").status_code, 404)
            self.assertEqual(self.client.get(f"/success/{report_id}").status_code, 404)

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

            dl_resp = self.client.get(f"/download/{report_id}")
            self.assertEqual(dl_resp.status_code, 200)
            self.assertEqual(dl_resp.mimetype, "application/pdf")
            self.assertTrue(dl_resp.data.startswith(b"%PDF-"))
            self.assertGreater(len(dl_resp.data), 500)


if __name__ == "__main__":
    unittest.main()
