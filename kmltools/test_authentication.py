"""Regression coverage for the shared Django process and Firebase token handling."""
import base64
import json
import os
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

import firebase_admin
from firebase_admin import auth as fb_auth, credentials
from django.test import SimpleTestCase
from rest_framework.exceptions import AuthenticationFailed

from .authentication import FirebaseAuthentication, FirebaseUnavailable
from .firebase_admin_init import APP_NAME, init_firebase_admin


class KMLFirebaseTests(SimpleTestCase):
    def test_other_named_firebase_app_does_not_block_kml_init(self):
        # Reproduce the FarmApplicacoes-first initialization order.
        farm_app = firebase_admin.initialize_app(
            options={"projectId": "farm-test-project"}, name="test_farm_app"
        )
        self.addCleanup(firebase_admin.delete_app, farm_app)
        encoded = base64.b64encode(json.dumps({"project_id": "kml-test-project"}).encode()).decode()
        with patch.dict(os.environ, {"FIREBASE_SERVICE_ACCOUNT_B64": encoded}):
            with patch("kmltools.firebase_admin_init.credentials.Certificate", return_value=credentials.ApplicationDefault()) as cert:
                with ThreadPoolExecutor(max_workers=6) as pool:
                    apps = list(pool.map(lambda _: init_firebase_admin(), range(8)))
                self.addCleanup(firebase_admin.delete_app, apps[0])
                self.assertTrue(all(app is apps[0] for app in apps))
                self.assertEqual(apps[0].name, APP_NAME)
                self.assertIsNot(apps[0], farm_app)
                cert.assert_called_once()

    @patch("kmltools.authentication.init_firebase_admin")
    def test_guest_does_not_depend_on_firebase_initialization(self, initialize):
        self.assertIsNone(FirebaseAuthentication().authenticate(Mock(headers={})))
        initialize.assert_not_called()

    @patch("kmltools.authentication.BillingProfile.objects")
    @patch("kmltools.authentication.fb_auth.verify_id_token")
    @patch("kmltools.authentication.init_firebase_admin")
    def test_valid_token_uses_kml_app_and_existing_paid_account(self, initialize, verify, profiles):
        verify.return_value = {"uid": "known-uid", "email": "known@example.invalid"}
        paid_user = Mock()
        profile = Mock(user=paid_user, prepaid_credits=12)
        profiles.select_related.return_value.filter.return_value.first.return_value = profile
        result = FirebaseAuthentication().authenticate(Mock(headers={"Authorization": "Bearer test-token"}))
        self.assertEqual(result, (paid_user, None))
        verify.assert_called_once_with("test-token", app=initialize.return_value)
        profiles.select_related.return_value.filter.assert_called_once_with(firebase_uid="known-uid")
        self.assertEqual(profile.prepaid_credits, 12)

    @patch("kmltools.authentication.fb_auth.verify_id_token")
    @patch("kmltools.authentication.init_firebase_admin")
    def test_expired_and_invalid_tokens_are_explicit_not_authenticated(self, initialize, verify):
        for error, code in (
            (fb_auth.ExpiredIdTokenError("expired", None), "AUTH_TOKEN_EXPIRED"),
            (fb_auth.InvalidIdTokenError("invalid"), "AUTH_TOKEN_INVALID"),
        ):
            with self.subTest(code=code):
                verify.side_effect = error
                with self.assertRaises(AuthenticationFailed) as caught:
                    FirebaseAuthentication().authenticate(Mock(headers={"Authorization": "Bearer test-token"}))
                self.assertEqual(caught.exception.detail["code"], code)
                self.assertEqual(FirebaseAuthentication().authenticate_header(None), "Bearer")

    @patch("kmltools.authentication.fb_auth.verify_id_token")
    @patch("kmltools.authentication.init_firebase_admin")
    def test_firebase_outage_is_not_a_bad_token(self, initialize, verify):
        verify.side_effect = fb_auth.CertificateFetchError("unavailable", None)
        with self.assertLogs("kmltools.authentication", level="ERROR"):
            with self.assertRaises(FirebaseUnavailable) as caught:
                FirebaseAuthentication().authenticate(Mock(headers={"Authorization": "Bearer test-token"}))
        self.assertEqual(caught.exception.status_code, 503)
        self.assertEqual(caught.exception.detail["code"], "AUTH_UNAVAILABLE")
