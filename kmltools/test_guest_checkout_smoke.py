"""Isolated guest checkout smoke tests: no production settings, DB, Firebase or Stripe."""
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from django.conf import settings

if not settings.configured:
    settings.configure(
        SECRET_KEY="isolated-test-key",
        INSTALLED_APPS=["django.contrib.auth", "django.contrib.contenttypes", "kmltools"],
        DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
        MIGRATION_MODULES={"kmltools": None},
        DEFAULT_AUTO_FIELD="django.db.models.BigAutoField",
        USE_TZ=True,
        ALLOWED_HOSTS=["testserver"],
        REST_FRAMEWORK={"DEFAULT_AUTHENTICATION_CLASSES": []},
    )

import django
django.setup()

from django.core.management import call_command
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.core import signing
from rest_framework.test import APIRequestFactory

from kmltools import guest_checkout as guest
from kmltools.models import KMLMergeJob
from kmltools.newservices import guest_email


class GuestCheckoutSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        call_command("migrate", run_syncdb=True, verbosity=0)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.storage = FileSystemStorage(location=cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.job = KMLMergeJob.objects.create(
            request_id="smoke", anon_id="smoke-browser", status="success",
            storage_path=self.storage.save("file.kml", ContentFile(b"<kml/>")),
        )
        self.factory = APIRequestFactory()
        self.env = patch.dict(os.environ, {
            "STRIPE_SECRET_KEY": "sk_test_fixture", "STRIPE_PRICE_ID_SINGLE_1": "price_fixture",
            "KML_GUEST_CHECKOUT_ENABLED": "true", "RESEND_EMAIL_API_KEY_KMLUNIFIER": "",
            "KML_SALES_NOTIFICATION_EMAIL": "admin@example.com",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.auth = patch.object(guest.FirebaseAuthentication, "authenticate", return_value=None)
        self.auth.start()
        self.addCleanup(self.auth.stop)
        self.store = patch.object(guest, "default_storage", self.storage)
        self.store.start()
        self.addCleanup(self.store.stop)
        self.throttle = patch.object(guest.GuestThrottle, "allow_request", return_value=True)
        self.throttle.start()
        self.addCleanup(self.throttle.stop)
        self.queue = patch.object(guest_email, "queue_notifications")
        self.queue_mock = self.queue.start()
        self.addCleanup(self.queue.stop)

    def post(self, view, data=None, anon="smoke-browser"):
        req = self.factory.post("/", data or {}, format="json", HTTP_X_ANON_ID=anon)
        return view.as_view()(req, job_id=self.job.pk)

    def session(self, paid=False):
        return {
            "id": "cs_test_fixture", "url": "https://checkout.stripe.com/test",
            "status": "complete" if paid else "open",
            "mode": "payment", "payment_status": "paid" if paid else "unpaid",
            "metadata": {"kind": guest.KIND, "job_id": str(self.job.pk)},
            "amount_total": 399, "currency": "usd",
        }

    def start(self):
        with patch.object(guest.stripe.checkout.Session, "create", return_value=self.session()) as create:
            response = self.post(guest.GuestCheckoutView)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(create.call_args.kwargs["mode"], "payment")
            self.assertEqual(create.call_args.kwargs["line_items"][0]["price"], "price_fixture")
            self.assertIn("idempotency_key", create.call_args.kwargs)
        return response

    def test_wrong_browser_cannot_create_or_verify(self):
        self.assertEqual(self.post(guest.GuestCheckoutView, anon="other-browser").status_code, 404)
        self.assertEqual(self.post(guest.GuestPaymentView, {"session_id": "cs_test_fixture"}, anon="other-browser").status_code, 404)

    def test_unpaid_and_mismatched_sessions_do_not_unlock(self):
        self.start()
        self.assertFalse(guest.fulfill_guest_session(self.session()))
        wrong = self.session(paid=True)
        wrong["id"] = "cs_wrong"
        self.assertFalse(guest.fulfill_guest_session(wrong))
        self.job.refresh_from_db()
        self.assertFalse(self.job.download_unlocked)
        with patch.object(guest.stripe.checkout.Session, "retrieve", return_value=self.session()):
            self.assertEqual(self.post(guest.GuestPaymentView, {"session_id": "cs_test_fixture"}).status_code, 409)

    def test_open_session_reused_and_paid_fulfillment_idempotent(self):
        self.start()
        with patch.object(guest.stripe.checkout.Session, "retrieve", return_value=self.session()), patch.object(guest.stripe.checkout.Session, "create") as create:
            self.assertEqual(self.post(guest.GuestCheckoutView).status_code, 200)
            create.assert_not_called()
        self.assertTrue(guest.fulfill_guest_session(self.session(paid=True)))
        self.job.refresh_from_db()
        first = guest._state(self.job)["paid_at"]
        self.assertTrue(guest.fulfill_guest_session(self.session(paid=True)))
        self.job.refresh_from_db()
        self.assertEqual(guest._state(self.job)["paid_at"], first)
        self.assertTrue(self.job.download_unlocked)
        self.assertFalse(self.job.download_credit_consumed)
        self.assertEqual(self.post(guest.GuestPaymentView, {"session_id": "wrong"}).status_code, 404)
        self.assertEqual(self.post(guest.GuestPaymentView, {"session_id": "cs_test_fixture"}).status_code, 200)

    def test_signed_download_serves_paid_file_only(self):
        self.start()
        token = signing.dumps({"job": str(self.job.pk), "session": "cs_test_fixture"}, salt=guest.SALT)
        request = self.factory.get("/")
        self.assertEqual(guest.GuestFileView.as_view()(request, token=token).status_code, 404)
        guest.fulfill_guest_session(self.session(paid=True))
        response = guest.GuestFileView.as_view()(self.factory.get("/"), token=token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"<kml/>")
        response.close()
        self.job.refresh_from_db()
        self.assertEqual(self.job.download_count, 1)
        self.assertEqual(guest.GuestFileView.as_view()(self.factory.get("/"), token=token+"tampered").status_code, 404)

    def live_session(self, email="buyer@example.com"):
        session = self.session(paid=True)
        session.update(livemode=True, customer_details={"email": email}, payment_intent="pi_test")
        return session

    def state(self):
        self.job.refresh_from_db()
        return guest._state(self.job)

    def accepted(self):
        response = Mock()
        response.json.return_value = {"id": "15e6e9ee-1c10-4cc3-9a19-1e49e32fa184"}
        return response

    def test_live_payment_persists_email_and_queues_after_unlock(self):
        self.start()
        with patch.object(guest_email.requests, "post") as post:
            self.assertTrue(guest.fulfill_guest_session(self.live_session()))
            post.assert_not_called()
        self.queue_mock.assert_called_once_with(self.job.pk)
        state = self.state()
        self.assertEqual(state["customer_email"], "buyer@example.com")
        self.assertTrue(self.job.download_unlocked)
        self.assertIsNone(self.job.user_id)
        self.assertEqual(state["notifications"]["customer"]["status"], "pending")
        self.assertEqual(state["notifications"]["admin"]["status"], "pending")

    def test_two_independent_emails_and_signed_email_link_no_duplicates(self):
        self.start()
        guest.fulfill_guest_session(self.live_session())
        with patch.dict(os.environ, {"RESEND_EMAIL_API_KEY_KMLUNIFIER": "fixture"}), patch.object(
            guest_email.requests, "post", return_value=self.accepted()
        ) as post:
            guest_email.process_notifications(self.job.pk)
            guest.fulfill_guest_session(self.live_session())
            guest_email.process_notifications(self.job.pk)
            self.assertEqual(post.call_count, 2)
            customer, admin = [call.kwargs for call in post.call_args_list]
            self.assertEqual(customer["json"]["to"], ["buyer@example.com"])
            self.assertEqual(admin["json"]["to"], ["admin@example.com"])
            self.assertNotIn("bcc", customer["json"])
            self.assertNotIn("guest-file", admin["json"]["html"])
            self.assertIn("US$ 3.99", admin["json"]["html"])
            self.assertNotEqual(customer["headers"]["Idempotency-Key"], admin["headers"]["Idempotency-Key"])
        state = self.state()
        self.assertEqual(state["notifications"]["customer"]["status"], "sent")
        self.assertEqual(state["notifications"]["admin"]["status"], "sent")
        self.assertTrue(self.job.download_email_sent_at)
        import re
        token = re.search(r'/guest-file/([^/]+)/', customer["json"]["html"]).group(1)
        response = guest.GuestFileView.as_view()(self.factory.get("/"), token=token)
        self.assertEqual(response.status_code, 200)
        response.close()
        self.assertEqual(self.state()["email_download_count"], 1)
        self.assertEqual(self.job.download_count, 1)

    def test_failure_does_not_block_download_or_admin_and_retries_same_request(self):
        self.start()
        guest.fulfill_guest_session(self.live_session())
        with patch.dict(os.environ, {"RESEND_EMAIL_API_KEY_KMLUNIFIER": "fixture"}), patch.object(
            guest_email.requests, "post",
            side_effect=[guest_email.requests.Timeout(), self.accepted(), self.accepted()]
        ) as post, patch.object(guest_email.time, "sleep"):
            guest_email.process_notifications(self.job.pk)
            self.assertEqual(post.call_count, 3)
            first, admin, retried = [call.kwargs for call in post.call_args_list]
            self.assertEqual(first["json"], retried["json"])
            self.assertEqual(first["headers"], retried["headers"])
            self.assertEqual(admin["json"]["to"], ["admin@example.com"])
        state = self.state()
        self.assertTrue(self.job.download_unlocked)
        self.assertEqual(state["notifications"]["customer"]["attempts"], 2)
        self.assertEqual(state["notifications"]["customer"]["status"], "sent")

    def test_missing_buyer_email_still_sends_admin_and_fallback_email(self):
        self.start()
        guest.fulfill_guest_session(self.live_session(email=None))
        with patch.dict(os.environ, {"RESEND_EMAIL_API_KEY_KMLUNIFIER": "fixture"}), patch.object(
            guest_email.requests, "post", return_value=self.accepted()
        ) as post:
            guest_email.process_notifications(self.job.pk)
            self.assertEqual(post.call_count, 1)
            self.assertEqual(post.call_args.kwargs["json"]["to"], ["admin@example.com"])
            self.assertEqual(self.state()["notifications"]["customer"]["status"], "blocked")
            session = self.live_session(email=None)
            session["customer_email"] = "fallback@example.com"
            guest.fulfill_guest_session(session)
            guest_email.process_notifications(self.job.pk)
            self.assertEqual(post.call_count, 2)
            self.assertEqual(post.call_args.kwargs["json"]["to"], ["fallback@example.com"])

    def test_test_mode_no_email_and_unpaid_no_queue(self):
        self.start()
        session = self.live_session()
        session["livemode"] = False
        guest.fulfill_guest_session(session)
        self.queue_mock.assert_not_called()
        self.assertNotIn("notifications", self.state())
        self.assertFalse(guest_email.retry_guest_notifications(self.job.pk))

    def test_reconcile_old_sale_does_not_email_and_legacy_sent_is_preserved(self):
        self.start()
        guest.fulfill_guest_session(self.session(paid=True))
        with guest.transaction.atomic():
            locked = KMLMergeJob.objects.select_for_update().get(pk=self.job.pk)
            state = guest._state(locked)
            state["email_sent_at"] = guest._now()
            guest._save(locked, state)
        self.job.refresh_from_db()
        with patch.object(guest_email.stripe.checkout.Session, "retrieve", return_value=self.live_session()):
            self.assertTrue(guest_email.reconcile_guest_payment(self.job))
        self.queue_mock.assert_not_called()
        state = self.state()
        self.assertEqual(state["customer_email"], "buyer@example.com")
        self.assertNotIn("notifications", state)
        self.assertTrue(guest_email.retry_guest_notifications(self.job.pk))
        self.assertEqual(self.state()["notifications"]["customer"]["status"], "sent")
        with patch.dict(os.environ, {"RESEND_EMAIL_API_KEY_KMLUNIFIER": "fixture"}), patch.object(
            guest_email.requests, "post", return_value=self.accepted()
        ) as post:
            guest_email.process_notifications(self.job.pk)
            self.assertEqual(post.call_count, 1)
            self.assertEqual(post.call_args.kwargs["json"]["to"], ["admin@example.com"])
            self.assertTrue(guest_email.retry_guest_notifications(self.job.pk, resend_customer=True))
            guest_email.process_notifications(self.job.pk, ("customer",))
            self.assertEqual(post.call_count, 2)
            self.assertEqual(post.call_args.kwargs["json"]["to"], ["buyer@example.com"])

    def test_delivery_refresh_is_read_only(self):
        self.start()
        guest.fulfill_guest_session(self.live_session())
        with patch.dict(os.environ, {"RESEND_EMAIL_API_KEY_KMLUNIFIER": "fixture"}), patch.object(
            guest_email.requests, "post", return_value=self.accepted()
        ) as post:
            guest_email.process_notifications(self.job.pk)
            response = Mock()
            response.json.return_value = {"last_event": "delivered"}
            with patch.object(guest_email.requests, "get", return_value=response) as get:
                self.assertEqual(guest_email.refresh_guest_delivery_status(self.job.pk), 2)
                self.assertEqual(get.call_count, 2)
            self.assertEqual(post.call_count, 2)
        self.assertEqual(self.state()["notifications"]["customer"]["last_event"], "delivered")

    def test_concurrent_claim_does_not_send_twice(self):
        self.start()
        guest.fulfill_guest_session(self.live_session())
        with patch.dict(os.environ, {"RESEND_EMAIL_API_KEY_KMLUNIFIER": "fixture"}):
            self.assertIsNotNone(guest_email._claim(self.job.pk, "customer"))
            self.assertIsNone(guest_email._claim(self.job.pk, "customer"))


if __name__ == "__main__":
    unittest.main()
