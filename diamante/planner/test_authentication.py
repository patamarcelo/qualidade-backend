from unittest.mock import patch
from django.test import SimpleTestCase
from rest_framework.test import APIRequestFactory
from .authentication import PlannerFirebaseAuthentication, IsPlannerAdmin, PlannerAuthUnavailable
from rest_framework.exceptions import AuthenticationFailed


class PlannerAuthenticationTests(SimpleTestCase):
    def setUp(self):
        self.factory = APIRequestFactory()

    @patch.dict("os.environ", {"PLANNER_FIREBASE_PROJECT_ID": "test-project"})
    @patch("diamante.planner.authentication.id_token.verify_firebase_token")
    def test_claim_required(self, verify):
        claims = {"sub": "test-user", "aud": "test-project", "iss": "https://securetoken.google.com/test-project"}
        request = self.factory.get("/", HTTP_AUTHORIZATION="Bearer example")
        for claim, expected in [(True, True), (False, False), ("true", False), (None, False)]:
            verify.return_value = dict(claims, admin=claim)
            request.user, _ = PlannerFirebaseAuthentication().authenticate(request)
            self.assertEqual(IsPlannerAdmin().has_permission(request, None), expected)

    @patch.dict("os.environ", {"PLANNER_FIREBASE_PROJECT_ID": "test-project"})
    @patch("diamante.planner.authentication.id_token.verify_firebase_token")
    def test_wrong_issuer(self, verify):
        verify.return_value = {"sub": "test-user", "aud": "test-project", "iss": "wrong", "admin": True}
        with self.assertRaises(AuthenticationFailed):
            PlannerFirebaseAuthentication().authenticate(self.factory.get("/", HTTP_AUTHORIZATION="Bearer example"))

    def test_legacy_token_rejected(self):
        with self.assertRaises(AuthenticationFailed):
            PlannerFirebaseAuthentication().authenticate(self.factory.get("/", HTTP_AUTHORIZATION="Token shared"))

    @patch.dict("os.environ", {"PLANNER_FIREBASE_PROJECT_ID": ""})
    def test_missing_configuration_fails_closed(self):
        with self.assertRaises(PlannerAuthUnavailable):
            PlannerFirebaseAuthentication().authenticate(self.factory.get("/", HTTP_AUTHORIZATION="Bearer example"))
