"""Fiscal receipt regression tests: manual stock and administrative reference review."""
from decimal import Decimal
from datetime import timedelta
from django.utils import timezone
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

    def test_new_warehouse_accepts_receipt_without_activation_or_ack(self):
        self.assertIsNotNone(self.warehouse.stock_enabled_at)
        self.assertFalse(FarmStockBalance.objects.exists())
        response = self.confirmation(self.first, self.liquid, 220)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "partial")
        self.assertTrue(response.data["stock_enabled"])
        self.assertEqual(sum(i["confirmed"] for i in response.data["items"]), 1)
        self.assertEqual(FarmStockBalance.objects.get(product=self.liquid).quantity, Decimal("220"))
        self.warehouse.refresh_from_db()
        self.assertIsNotNone(self.warehouse.stock_enabled_at)

    def test_unknown_unit_and_old_null_reference_use_fiscal_quantity(self):
        self.second.unit = ""
        self.second.expected_quantity = None
        self.second.source = {"fiscal_unit": "BD"}
        self.second.save(update_fields=["unit", "expected_quantity", "source"])
        self.assertEqual(self.revision(admin=False).status_code, 403)
        self.assertEqual(Decimal(receipts.serialize(self.receipt)["items"][1]["expected_quantity"]), Decimal("120"))
        self.assertEqual(self.confirmation(self.first, self.liquid, 220).status_code, 200)
        complete = self.confirmation(self.second, self.solid, 120)
        self.assertEqual(complete.status_code, 200)
        self.assertEqual(complete.data["status"], "received")
        self.second.refresh_from_db()
        self.assertEqual(self.second.expected_quantity, Decimal("120"))
        self.assertEqual(self.second.movement.unit, "kg")
        self.assertEqual(self.second.fiscal_quantity, Decimal("120"))
        self.assertEqual(self.second.source["fiscal_unit"], "BD")
        row = next(i for i in complete.data["items"] if i["id"] == self.second.pk)
        self.assertEqual(row["fiscal_unit"], "BD")
        self.assertEqual(row["received_unit"], "kg")
        self.assertEqual(self.revision().status_code, 400)

    def test_liters_to_kg_one_to_one_preserves_fiscal_unit(self):
        self.assertEqual(self.confirmation(self.first, self.liquid, 220).status_code, 200)
        result = self.confirmation(self.second, self.solid, 120)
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
        self.assertEqual(self.confirmation(self.second, self.solid, 120).status_code, 400)

    def test_kg_to_liters_and_zero_receipt(self):
        self.first.unit = "kg"
        self.first.save(update_fields=["unit"])
        result = self.confirmation(self.first, self.liquid, 0, note="Not received")
        self.assertEqual(result.status_code, 200)
        row = next(i for i in result.data["items"] if i["id"] == self.first.pk)
        self.assertEqual(row["received_unit"], "l")
        self.assertFalse(FarmStockMovement.objects.exists())

    def test_numeric_divergence_still_checked(self):
        self.second.unit = "un"
        self.second.save(update_fields=["unit"])
        self.assertEqual(self.confirmation(self.second, self.solid, 121).status_code, 400)
        self.assertEqual(self.confirmation(self.second, self.solid, 110).status_code, 400)
        self.assertFalse(FarmStockMovement.objects.exists())

    def test_suggest_product_with_unique_compatible_farmbox_id(self):
        from diamante.farm_applicacoes.receipt_services import suggest_product
        self.second.source = {"sucesso": True, "retorno_parsed": {"input_id": self.solid.id_farmbox}}
        self.assertEqual(suggest_product(self.second), self.solid)


    def test_callback_multipliers_do_not_change_fiscal_numeric_reference(self):
        from diamante.farm_applicacoes.receipt_services import normalize_item
        row = {"produto": "00001", "produto_desc": "Produto", "nf_quantidade": "12",
               "sucesso": True, "retorno_parsed": {"unit": "BD", "quantity": 240}}
        item = normalize_item(row, 1)
        self.assertEqual(item["expected_quantity"], Decimal("12"))
        self.assertEqual(item["source"], row)

    def reopen_line(self, item, stamp=None, admin=True, **extra):
        item.refresh_from_db()
        data = {"confirm_reverse": True, "reason": "Wrong product",
                "expected_confirmations": {str(item.pk): stamp if stamp is not None else
                                           (item.confirmed_at.isoformat() if item.confirmed_at else "")}, **extra}
        request = self.client_api.post("/", data, format="json")
        with patch.object(receipts, "authenticated_user", return_value=self.actor), patch.object(receipts, "access"), patch.object(receipts, "can_admin_fiscal_receipts", return_value=admin):
            return receipts.reopen_item(request, receipt_id=self.receipt.pk, item_id=item.pk)

    def test_reopen_only_one_product_and_reconfirm(self):
        self.assertEqual(self.confirmation(self.first, self.liquid, 220).status_code, 200)
        self.assertEqual(self.confirmation(self.second, self.liquid, 120).status_code, 200)
        self.first.refresh_from_db()
        first_movement = self.first.movement_id
        self.second.refresh_from_db()
        wrong_movement = self.second.movement_id
        stamp = self.second.confirmed_at.isoformat()
        self.assertEqual(self.reopen_line(self.second, admin=False).status_code, 403)
        self.assertEqual(self.reopen_line(self.second, stamp="stale").status_code, 400)
        result = self.reopen_line(self.second)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["status"], "partial")
        self.first.refresh_from_db()
        self.second.refresh_from_db()
        self.assertEqual(self.first.movement_id, first_movement)
        self.assertIsNotNone(self.first.confirmed_at)
        self.assertIsNone(self.second.confirmed_at)
        self.assertIsNone(self.second.movement_id)
        self.assertIsNone(self.second.product_id)
        self.assertEqual(FarmStockBalance.objects.get(product=self.liquid).quantity, Decimal("220"))
        self.assertEqual(FarmStockMovement.objects.filter(reverses_id=wrong_movement).count(), 1)
        self.assertEqual(self.reopen_line(self.second, stamp=stamp).status_code, 400)
        self.assertEqual(self.confirmation(self.second, self.solid, 120).status_code, 200)
        self.assertEqual(FarmStockBalance.objects.get(product=self.solid).quantity, Decimal("120"))
        self.assertEqual(self.reopen_line(self.second, stamp=stamp).status_code, 400)
        self.receipt.refresh_from_db()
        self.assertEqual(self.receipt.status, "received")
        audit = next(a for a in self.receipt.destination_audit if a["action"] == "reopen_item")
        self.assertEqual([a["item_id"] for a in audit["items"]], [self.second.pk])

    def test_zero_receipt_completes_with_divergence_and_reopens_without_stock(self):
        self.assertEqual(self.confirmation(self.first, self.liquid, 220).status_code, 200)
        self.assertEqual(self.confirmation(self.second, self.solid, 0).status_code, 400)
        response = self.confirmation(self.second, self.solid, 0, note="Produto não entregue")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "review")
        self.assertTrue(all(i["confirmed"] for i in response.data["items"]))
        self.assertEqual(FarmStockMovement.objects.count(), 1)
        self.assertFalse(FarmStockBalance.objects.filter(product=self.solid).exists())
        self.assertEqual(self.reopen_line(self.second).data["status"], "partial")
        self.assertEqual(FarmStockMovement.objects.count(), 1)
        self.assertEqual(self.reopen_line(self.first).data["status"], "pending")

    def test_receipt_effective_date_and_reversal(self):
        day = timezone.localdate() - timedelta(days=5)
        result = self.confirmation(self.first, self.liquid, 220, movement_date=day.isoformat())
        self.assertEqual(result.status_code, 200)
        self.first.refresh_from_db()
        self.assertEqual(self.first.movement.movement_date, day)
        self.assertEqual(timezone.localtime(self.first.confirmed_at).date(), timezone.localdate())
        row = next(i for i in result.data["items"] if i["id"] == self.first.pk)
        self.assertEqual(row["movement_date"], day.isoformat())
        original_id = self.first.movement_id
        self.assertEqual(self.reopen_line(self.first).status_code, 200)
        self.assertEqual(FarmStockMovement.objects.get(reverses_id=original_id).movement_date, day)

    def test_receipt_date_rejects_invalid_and_future_for_zero_and_positive_quantity(self):
        tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
        for value in ("", "2026-02-30", tomorrow, "23/12/2026"):
            for quantity in (0, 220):
                response = self.confirmation(self.first, self.liquid, quantity, movement_date=value, note="Conferido")
                self.assertEqual(response.status_code, 400)
        self.first.refresh_from_db()
        self.assertIsNone(self.first.confirmed_at)
        self.assertFalse(FarmStockMovement.objects.exists())

    def test_zero_receipt_keeps_effective_date_without_stock_movement(self):
        day = timezone.localdate() - timedelta(days=3)
        result = self.confirmation(self.first, self.liquid, 0, note="Não recebido", movement_date=day.isoformat())
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["items"][0]["movement_date"], day.isoformat())
        self.assertFalse(FarmStockMovement.objects.exists())
        result = self.reopen_line(self.first)
        self.assertEqual(result.status_code, 200)
        self.assertIsNone(result.data["items"][0]["movement_date"])
        result = self.confirmation(self.first, self.liquid, 0, note="Não recebido")
        self.assertEqual(result.data["items"][0]["movement_date"], timezone.localdate().isoformat())
