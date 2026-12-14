"""Isolated guest checkout smoke tests: no production settings, DB, Firebase or Stripe."""
import os
import tempfile
import unittest
from unittest.mock import patch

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


if __name__ == "__main__":
    unittest.main()
