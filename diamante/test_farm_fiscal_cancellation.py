"""Cancellation preserves the fiscal record and does not touch the stock ledger."""
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TestCase
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIRequestFactory

from diamante.models import (Fazenda, Projeto, Defensivo, FarmWarehouse, FarmWarehouseProject,
    FarmStockReceipt, FarmStockReceiptItem, FarmStockBalance, FarmStockMovement, ProtheusIntegrationEvent)
from diamante.farm_applicacoes import receipts, receipt_cancel_admin
from diamante.farm_applicacoes.receipt_services import import_event, cancel_fiscal_receipt, redirect_receipt


class FiscalCancellationTests(TestCase):
    def setUp(self):
        self.farm = Fazenda.objects.create(nome="Cancellation farm", id_d=991930)
        self.project = Projeto.objects.create(nome="Cancellation project", id_d=991930, fazenda=self.farm)
        self.warehouse = FarmWarehouse.objects.create(fazenda=self.farm, name="Cancellation warehouse", filial="1020", armazem="01")
        FarmWarehouseProject.objects.create(warehouse=self.warehouse, projeto=self.project, is_default=True)
        self.product = Defensivo.objects.create(produto="Cancellation product", unidade_medida="l_ha",
            formulacao="liquido", tipo="herbicida", id_farmbox=991930)
        self.payload = {"filial_origem": "1010", "itens": [{
            "nf_doc": "987690", "nf_serie": "1", "filial_destino": "1020", "armazem_destino": "01",
            "produto": "01", "produto_desc": "Cancellation product", "nf_quantidade": 50, "nf_valor": 100,
        }]}
        self.event = ProtheusIntegrationEvent.objects.create(event_type="nf_received", status="completed",
            document="987690", origin_branch="1010", payload=self.payload)
        self.receipt = import_event(self.event, "tester")[0]
        self.item = self.receipt.items.get()
        self.api = APIRequestFactory()
        self.actor = SimpleNamespace(uid="tester")

    def cancel(self, reason="NF cancelada no Protheus"):
        return cancel_fiscal_receipt(self.event.pk, self.receipt.pk, "django:1", reason)

    def test_cancel_removes_pending_and_preserves_event_items_and_stock(self):
        self.assertEqual(self.receipt.status, "pending")
        self.cancel()
        self.receipt.refresh_from_db()
        self.event.refresh_from_db()
        self.item.refresh_from_db()
        self.assertEqual(self.receipt.status, "cancelled")
        self.assertEqual(self.event.payload, self.payload)
        self.assertEqual(self.receipt.warehouse_id, self.warehouse.pk)
        self.assertEqual(self.item.fiscal_quantity, 50)
        self.assertIsNone(self.item.confirmed_at)
        self.assertFalse(FarmStockMovement.objects.exists())
        self.assertFalse(FarmStockBalance.objects.exists())
        audit = self.receipt.destination_audit[-1]
        self.assertEqual(audit["action"], "cancel_fiscal_receipt")
        self.assertEqual(audit["actor"], "django:1")
        self.assertEqual(audit["reason"], "NF cancelada no Protheus")
        with patch.object(receipts, "project_scope", return_value=(self.actor, {"canManageFarmStock": True}, [self.warehouse.pk])):
            self.assertEqual(receipts.pending_count(self.api.get("/"), self.project.pk).data["count"], 0)
            self.assertEqual(receipts.pending_report(self.api.get("/"), self.project.pk).data["receipts"], [])
            self.assertEqual(receipts.project_receipts(self.api.get("/", {"view":"pending"}), self.project.pk).data["receipts"], [])
            history = receipts.project_receipts(self.api.get("/", {"view":"history"}), self.project.pk).data["receipts"]
            self.assertEqual(history[0]["status"], "cancelled")
            self.assertEqual(history[0]["cancellation_reason"], audit["reason"])
            response = receipts.confirm(self.api.post("/", {"warehouse_id":self.warehouse.pk,
                "item_id":self.item.pk, "product_id":self.product.pk, "quantity":"50", "confirm_physical":True},
                format="json"), self.project.pk, self.receipt.pk)
            self.assertEqual(response.status_code, 400)
        self.assertFalse(FarmStockMovement.objects.exists())
        self.assertEqual(import_event(self.event, "tester")[0].status, "cancelled")
        self.assertEqual(FarmStockReceipt.objects.count(), 1)
        duplicate = ProtheusIntegrationEvent.objects.create(event_type="nf_received", status="completed",
            document=self.event.document, origin_branch=self.event.origin_branch, payload=self.payload)
        with self.assertRaises(ValidationError):
            import_event(duplicate, "tester")
        changed = {**self.payload, "itens": [{**self.payload["itens"][0],
                       "nf_doc": "000987690", "armazem_destino": "02"}]}
        replay = ProtheusIntegrationEvent.objects.create(event_type="nf_received", status="completed",
            document="000987690", origin_branch="1010", payload=changed)
        with self.assertRaises(ValidationError):
            import_event(replay, "tester")
        self.assertEqual(FarmStockReceipt.objects.count(), 1)
        with self.assertRaises(ValidationError):
            redirect_receipt(self.receipt.pk, self.warehouse.pk, "tester", "test")
        with self.assertRaises(ValidationError):
            self.cancel()

    def test_confirmed_zero_or_partial_is_blocked_even_if_status_is_pending(self):
        self.item.confirmed_at = timezone.now()
        self.item.received_quantity = 0
        self.item.save(update_fields=["confirmed_at","received_quantity"])
        with self.assertRaises(ValidationError):
            self.cancel()
        self.receipt.refresh_from_db()
        self.assertEqual(self.receipt.status, "pending")
        self.item.confirmed_at = None
        self.item.received_quantity = None
        self.item.save(update_fields=["confirmed_at","received_quantity"])
        self.receipt.status = "partial"
        self.receipt.save(update_fields=["status"])
        with self.assertRaises(ValidationError):
            self.cancel()

    def test_wrong_event_and_missing_reason_are_blocked(self):
        other = ProtheusIntegrationEvent.objects.create(event_type="nf_received", status="completed")
        with self.assertRaises(ValidationError):
            cancel_fiscal_receipt(other.pk, self.receipt.pk, "test", "wrong event")
        with self.assertRaises(ValidationError):
            self.cancel("  ")
        self.receipt.refresh_from_db()
        self.assertEqual(self.receipt.status, "pending")

    def test_unassigned_cancellation_and_previously_reopened_block(self):
        self.receipt.destination_audit = [{"action":"reopen"}]
        self.receipt.save(update_fields=["destination_audit"])
        with self.assertRaises(ValidationError):
            self.cancel()
        self.receipt.destination_audit = []
        self.receipt.warehouse = None
        self.receipt.status = "unassigned"
        self.receipt.save(update_fields=["warehouse","status","destination_audit"])
        self.assertEqual(self.cancel().status, "cancelled")

    def test_admin_requires_superuser_and_explicit_confirmation(self):
        factory = RequestFactory()
        model_admin = SimpleNamespace(admin_site=SimpleNamespace(each_context=lambda request: {}),
                                     model=ProtheusIntegrationEvent)
        request = factory.get("/")
        request.user = SimpleNamespace(is_superuser=False, pk=2)
        with self.assertRaises(PermissionDenied):
            receipt_cancel_admin.cancel_receipt_view(model_admin, request, self.event.pk)
        request = factory.post("/", {"receipt":self.receipt.pk,"reason":"NF cancelada"})
        request.user = SimpleNamespace(is_superuser=True, pk=1)
        response = receipt_cancel_admin.cancel_receipt_view(model_admin, request, self.event.pk)
        self.assertIn("confirmed", response.context_data["form"].errors)
        self.receipt.refresh_from_db()
        self.assertEqual(self.receipt.status, "pending")
        request = factory.post("/", {"receipt":self.receipt.pk,"reason":"NF cancelada","confirmed":"on"})
        request.user = SimpleNamespace(is_superuser=True, pk=1)
        with patch.object(receipt_cancel_admin.messages, "success"), patch.object(receipt_cancel_admin, "reverse", return_value="/event/"):
            response = receipt_cancel_admin.cancel_receipt_view(model_admin, request, self.event.pk)
        self.assertEqual(response.status_code, 302)
        self.receipt.refresh_from_db()
        self.assertEqual(self.receipt.status, "cancelled")
