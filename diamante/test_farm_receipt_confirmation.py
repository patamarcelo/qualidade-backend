"""Fiscal receipt regression tests: manual stock and administrative reference review."""
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TransactionTestCase
from rest_framework.test import APIRequestFactory

from diamante.models import (
    Fazenda, Projeto, Defensivo, FarmWarehouse, FarmWarehouseProject,
    FarmStockReceipt, FarmStockReceiptItem, ProtheusIntegrationEvent,
    FarmStockBalance, FarmStockMovement,
)
from diamante.farm_applicacoes import receipts


class FarmReceiptConfirmationTests(TransactionTestCase):
    def setUp(self):
        farm = Fazenda.objects.create(nome="Receipt test", id_d=999010)
        self.project = Projeto.objects.create(nome="Receipt project", id_d=999010, fazenda=farm)
        self.warehouse = FarmWarehouse.objects.create(fazenda=farm, name="Manual stock")
        FarmWarehouseProject.objects.create(warehouse=self.warehouse, projeto=self.project, is_default=True)
        self.liquid = Defensivo.objects.create(produto="Liquid test", unidade_medida="l_ha",
            formulacao="liquido", tipo="herbicida", id_farmbox=987650)
        self.solid = Defensivo.objects.create(produto="Solid test", unidade_medida="kg_ha",
            formulacao="liquido", tipo="herbicida", id_farmbox=987651)
        event = ProtheusIntegrationEvent.objects.create(event_type="nf_received", status="completed",
            document="999", origin_branch="01", payload={})
        self.receipt = FarmStockReceipt.objects.create(event=event, warehouse=self.warehouse,
            document="999", series="1", origin_branch="01", destination_branch="02",
            destination_storage="01", status="pending")
        self.first = FarmStockReceiptItem.objects.create(receipt=self.receipt, item_index=1,
            protheus_code="1", description="Liquid test", fiscal_quantity=220, expected_quantity=220, unit="l")
        self.second = FarmStockReceiptItem.objects.create(receipt=self.receipt, item_index=2,
            protheus_code="2", description="Solid test", fiscal_quantity=120, expected_quantity=120, unit="l")
        self.client_api = APIRequestFactory()
        self.actor = SimpleNamespace(uid="tester")

    def call(self, view, data, admin=True):
        request = self.client_api.post("/", {"warehouse_id": self.warehouse.pk, **data}, format="json")
        with patch.object(receipts, "project_scope", return_value=(self.actor, {"canManageFarmStock": True}, [self.warehouse.pk])), patch.object(receipts, "can_admin_fiscal_receipts", return_value=admin):
            return view(request, project_id=self.project.pk, receipt_id=self.receipt.pk)

    def confirmation(self, item, product, qty, **kwargs):
        return self.call(receipts.confirm, {"item_id": item.pk, "product_id": product.pk,
            "quantity": str(qty), "confirm_physical": True, **kwargs})

    def revision(self, **kwargs):
        return self.call(receipts.revise_item, {"item_id": self.second.pk, "product_id": self.solid.pk,
            "unit": "kg", "expected_quantity": "120", "reason": "Verified physical reference",
            "confirm_reference": True}, **kwargs)

    def test_manual_mode_requires_ack_and_never_activates_ap_stock(self):
        response = self.confirmation(self.first, self.liquid, 220)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(FarmStockMovement.objects.exists())
        response = self.confirmation(self.first, self.liquid, 220, confirm_manual_stock=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "partial")
        self.assertEqual(sum(i["confirmed"] for i in response.data["items"]), 1)
        self.warehouse.refresh_from_db()
        self.assertIsNone(self.warehouse.stock_enabled_at)
        self.assertEqual(FarmStockBalance.objects.get(product=self.liquid).quantity, Decimal("220"))
        self.receipt.refresh_from_db()
        self.assertEqual(self.receipt.destination_audit[-1]["action"], "confirm_manual_stock")

    def test_unknown_unit_requires_verified_admin_review(self):
        self.second.unit = ""
        self.second.save(update_fields=["unit"])
        response = self.confirmation(self.second, self.solid, 120, confirm_manual_stock=True)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(FarmStockMovement.objects.exists())
        self.assertEqual(self.revision(admin=False).status_code, 403)
        revised = self.revision()
        self.assertEqual(revised.status_code, 200)
        self.second.refresh_from_db()
        self.assertEqual(self.second.unit, "kg")
        self.assertEqual(self.second.fiscal_quantity, Decimal("120"))
        self.assertFalse(FarmStockMovement.objects.exists())
        self.receipt.refresh_from_db()
        self.assertEqual(self.receipt.destination_audit[-1]["before"]["unit"], "")
        self.assertEqual(self.confirmation(self.first, self.liquid, 220, confirm_manual_stock=True).status_code, 200)
        complete = self.confirmation(self.second, self.solid, 120, confirm_manual_stock=True)
        self.assertEqual(complete.status_code, 200)
        self.assertEqual(complete.data["status"], "received")
        self.assertEqual(sum(i["confirmed"] for i in complete.data["items"]), 2)
        self.assertEqual(FarmStockBalance.objects.get(product=self.solid).quantity, Decimal("120"))
        self.assertEqual(self.revision().status_code, 400)


    def test_liters_to_kg_one_to_one_preserves_fiscal_unit(self):
        self.assertEqual(self.confirmation(self.first, self.liquid, 220, confirm_manual_stock=True).status_code, 200)
        result = self.confirmation(self.second, self.solid, 120, confirm_manual_stock=True)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["status"], "received")
        row = next(i for i in result.data["items"] if i["id"] == self.second.pk)
        self.assertEqual(row["unit"], "l")
        self.assertEqual(row["received_unit"], "kg")
        self.second.refresh_from_db()
        self.assertEqual(self.second.fiscal_quantity, Decimal("120"))
        self.assertEqual(self.second.unit, "l")
        self.assertEqual(self.second.movement.unit, "kg")
        self.assertEqual(FarmStockBalance.objects.get(product=self.solid).quantity, Decimal("120"))
        self.receipt.refresh_from_db()
        audit = next(e for e in self.receipt.destination_audit if e["action"] == "receipt_unit_1_to_1")
        self.assertEqual((audit["fiscal_unit"], audit["stock_unit"]), ("l", "kg"))
        self.assertEqual(self.confirmation(self.second, self.solid, 120, confirm_manual_stock=True).status_code, 400)

    def test_kg_to_liters_and_zero_receipt(self):
        self.first.unit = "kg"
        self.first.save(update_fields=["unit"])
        result = self.confirmation(self.first, self.liquid, 0, note="Not received", confirm_manual_stock=True)
        self.assertEqual(result.status_code, 200)
        row = next(i for i in result.data["items"] if i["id"] == self.first.pk)
        self.assertEqual(row["received_unit"], "l")
        self.assertFalse(FarmStockMovement.objects.exists())

    def test_other_unit_or_numeric_divergence_still_checked(self):
        self.second.unit = "un"
        self.second.save(update_fields=["unit"])
        self.assertEqual(self.confirmation(self.second, self.solid, 120, confirm_manual_stock=True).status_code, 400)
        self.second.unit = "l"
        self.second.save(update_fields=["unit"])
        self.assertEqual(self.confirmation(self.second, self.solid, 121, confirm_manual_stock=True).status_code, 400)
        self.assertEqual(self.confirmation(self.second, self.solid, 110, confirm_manual_stock=True).status_code, 400)
        self.assertFalse(FarmStockMovement.objects.exists())

    def test_suggest_product_with_unique_compatible_farmbox_id(self):
        from diamante.farm_applicacoes.receipt_services import suggest_product
        self.second.source = {"sucesso": True, "retorno_parsed": {"input_id": self.solid.id_farmbox}}
        self.assertEqual(suggest_product(self.second), self.solid)
