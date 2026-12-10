"""Exercise fiscal observability without sending NF, emails or FarmBox requests."""
from django.test import RequestFactory, TestCase
from rest_framework.response import Response

from .models import ProtheusIntegrationEvent
from .protheus_observability import observe_fiscal_callback, record_payload, record_enriched


class ProtheusObservabilityTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.raw = '{"doc":"000037278","filial_origem":"0209","itens":[{"produto":"056773","filial_destino":"0206","armazem_destino":"06","quantidade":5500,"sucesso":false}]}'
        self.payload = {"doc": "000037278", "filial_origem": "0209", "itens": [
            {"produto": "056773", "filial_destino": "0206", "armazem_destino": "06",
             "quantidade": 5500, "sucesso": False}]}

    def request(self):
        return self.factory.post("/callback/", data=self.raw, content_type="application/json",
                                 HTTP_AUTHORIZATION="Token sample-not-for-storage")

    def test_records_duplicate_callbacks_and_preserves_response(self):
        payload = self.payload
        @observe_fiscal_callback("nf_received")
        def view(instance, request):
            record_payload(request, payload)
            record_enriched(request, {**payload, "enriched": True})
            return Response({"received": True, "erro_count": 1, "gmail_result": {"private": "not stored"}}, status=200)

        for _ in range(2):
            self.assertEqual(view(None, self.request()).status_code, 200)
        events = list(ProtheusIntegrationEvent.objects.all())
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0].body_sha256, events[1].body_sha256)
        event = events[0]
        self.assertEqual(event.raw_body, self.raw)
        self.assertEqual(event.payload, payload)
        self.assertEqual(event.document, "000037278")
        self.assertEqual(event.origin_branch, "0209")
        self.assertTrue(event.enriched_payload["enriched"])
        self.assertEqual(event.result["erro_count"], 1)
        self.assertNotIn("gmail_result", event.result)
        self.assertEqual(event.status, "completed")
        self.assertIsNotNone(event.completed_at)

    def test_records_failure_without_swallowing_original_exception(self):
        payload = self.payload
        @observe_fiscal_callback("nf_deleted")
        def view(instance, request):
            record_payload(request, payload)
            raise RuntimeError("simulated downstream failure")

        with self.assertRaises(RuntimeError):
            view(None, self.request())
        event = ProtheusIntegrationEvent.objects.get()
        self.assertEqual(event.event_type, "nf_deleted")
        self.assertEqual(event.payload, payload)
        self.assertEqual(event.status, "failed")
        self.assertEqual(event.result["exception_type"], "RuntimeError")
