"""Stock bridge integration tests. MongoDB is simulated; use an isolated PostgreSQL test DB."""
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from django.test import TransactionTestCase
from django.utils import timezone

from diamante.models import Fazenda, Projeto, Defensivo, FarmWarehouse, FarmWarehouseProject, FarmStockBalance, FarmStockMovement, FarmStockPending
from diamante.farm_applicacoes.stock import post_manual, reverse_manual, edit_manual, movement_data, effective_history_key
from rest_framework.exceptions import ValidationError
from diamante.farm_applicacoes.stock_bridge import mutate_stock_application, pending_guard
from diamante.farm_applicacoes.execution import Conflict


class FakeMongo:
    def __init__(self, doc):
        self.doc = deepcopy(doc)
        self.fail_after_write = False

    def find_one(self, query):
        return deepcopy(self.doc)

    def replace_one(self, query, doc):
        if query.get("updated_at") != self.doc["updated_at"]:
            return SimpleNamespace(modified_count=0)
        self.doc = deepcopy(doc)
        if self.fail_after_write:
            self.fail_after_write = False
            raise RuntimeError("simulated lost response after Mongo write")
        return SimpleNamespace(modified_count=1)


class FarmStockBridgeTests(TransactionTestCase):
    def setUp(self):
        farm = Fazenda.objects.create(nome="Stock test", id_d=999001)
        self.project = Projeto.objects.create(nome="Stock project", id_d=999001, fazenda=farm)
        self.warehouse = FarmWarehouse.objects.create(fazenda=farm, name="Test", stock_enabled_at=timezone.now())
        FarmWarehouseProject.objects.create(warehouse=self.warehouse, projeto=self.project, is_default=True)
        self.product = Defensivo.objects.create(produto="Test product", unidade_medida="l_ha",
            formulacao="liquido", tipo="herbicida", id_farmbox=987654)
        post_manual(self.warehouse.pk, self.project.pk, {"kind": "opening", "product_id": self.product.pk,
            "quantity": "100", "operation_id": str(uuid4())}, "tester")
        self.mongo = FakeMongo({"_id": "mock", "id": -123, "code": "AP-test", "status": "active",
            "updated_at": timezone.localtime().isoformat(), "plantations": [], "input_movimentations": [],
            "farm_execution_audit": [], "farm_schema_version": 2,
            "inputs": [{"input": {"id": self.product.id_farmbox, "name": self.product.produto},
                        "sought_quantity": 1000, "sought_quantity_unit": "l"}]})
        self.query = {"id": -123, "plantations.0.plantation.farm_name": self.project.nome}

    def balance(self):
        return FarmStockBalance.objects.get(warehouse=self.warehouse, product=self.product).quantity

    def payload(self, kind="removed", amount=30):
        return {"action": "register_movement", "operation_id": str(uuid4()), "version": self.mongo.doc["updated_at"],
                "kind": kind, "_validated_storage_id": -self.warehouse.pk,
                "items": [{"input_id": self.product.id_farmbox, "value": amount}]}

    def mutate(self, data):
        return mutate_stock_application(self.mongo, self.query, self.mongo.find_one({}), data, "tester")

    def test_withdraw_return_and_reverse(self):
        first = self.payload()
        self.mutate(first)
        self.assertEqual(self.balance(), Decimal("70"))
        self.mutate(first)
        self.assertEqual(self.balance(), Decimal("70"))
        self.assertEqual(FarmStockMovement.objects.filter(kind="ap_exit").count(), 1)
        self.mutate(self.payload("returned", 10))
        self.assertEqual(self.balance(), Decimal("80"))
        last = self.mongo.doc["input_movimentations"][-1]
        self.mutate({"action": "delete_movement", "operation_id": str(uuid4()),
                     "version": self.mongo.doc["updated_at"], "movement_id": last["id"], "confirm_delete": True})
        self.assertEqual(self.balance(), Decimal("70"))
        self.assertEqual(FarmStockMovement.objects.filter(kind="ap_reverse_out").count(), 1)

    def test_recover_after_mongo_write_before_sql_commit(self):
        data = self.payload()
        self.mongo.fail_after_write = True
        with self.assertRaises(RuntimeError):
            self.mutate(data)
        self.assertEqual(self.balance(), Decimal("100"))
        self.assertTrue(FarmStockPending.objects.filter(state="pending").exists())
        with self.assertRaises(Conflict):
            pending_guard(self.warehouse)
        self.mutate(data)
        self.assertEqual(self.balance(), Decimal("70"))
        self.assertEqual(FarmStockMovement.objects.filter(kind="ap_exit").count(), 1)
        self.assertTrue(FarmStockPending.objects.filter(state="applied").exists())

    def test_negative_stock_and_late_receipt(self):
        data = self.payload(amount=110)
        self.mutate(data)
        self.mutate(data)
        self.assertEqual(self.balance(), Decimal("-10"))
        self.assertEqual(FarmStockMovement.objects.filter(kind="ap_exit").count(), 1)
        post_manual(self.warehouse.pk, self.project.pk, {"kind": "entry", "product_id": self.product.pk,
            "quantity": "50", "operation_id": str(uuid4())}, "tester")
        self.assertEqual(self.balance(), Decimal("40"))

    def test_first_withdrawal_without_balance(self):
        FarmStockBalance.objects.filter(warehouse=self.warehouse, product=self.product).delete()
        self.mutate(self.payload(amount=10))
        self.assertEqual(self.balance(), Decimal("-10"))
        self.assertEqual(FarmStockMovement.objects.get(kind="ap_exit").balance_after, Decimal("-10"))

    def test_reverse_withdrawal_restores_stock(self):
        self.mutate(self.payload())
        last = self.mongo.doc["input_movimentations"][-1]
        self.mutate({"action": "delete_movement", "operation_id": str(uuid4()),
                     "version": self.mongo.doc["updated_at"], "movement_id": last["id"], "confirm_delete": True})
        self.assertEqual(self.balance(), Decimal("100"))
        self.assertEqual(FarmStockMovement.objects.filter(kind="ap_reverse_in").count(), 1)

    def test_new_warehouse_has_mandatory_physical_control_even_if_empty(self):
        warehouse = FarmWarehouse.objects.create(fazenda=self.project.fazenda, name="New warehouse")
        self.assertIsNotNone(warehouse.stock_enabled_at)
        FarmWarehouseProject.objects.create(warehouse=warehouse, projeto=self.project)
        payload = {**self.payload(amount=10), "_validated_storage_id": -warehouse.pk}
        self.mutate(payload)
        balance = FarmStockBalance.objects.get(warehouse=warehouse, product=self.product)
        self.assertEqual(balance.quantity, Decimal("-10"))
        self.assertEqual(FarmStockMovement.objects.filter(warehouse=warehouse, kind="ap_exit").count(), 1)

    def test_pre_activation_history_is_not_reversed_into_stock(self):
        from diamante.farm_applicacoes.execution import change_document
        before_activation = (self.warehouse.stock_enabled_at - timedelta(days=1)).isoformat()
        self.mongo.doc = change_document(self.mongo.doc, self.payload(amount=10), "tester", before_activation)
        movement = self.mongo.doc["input_movimentations"][-1]
        self.mutate({"action": "delete_movement", "operation_id": str(uuid4()),
                     "version": self.mongo.doc["updated_at"], "movement_id": movement["id"], "confirm_delete": True})
        self.assertEqual(self.balance(), Decimal("100"))
        self.assertFalse(FarmStockMovement.objects.filter(kind="ap_reverse_in").exists())


    def test_reverse_opening_once_and_register_corrected_opening(self):
        opening = FarmStockMovement.objects.get(kind="opening")
        self.mutate(self.payload(amount=30))
        reversal = reverse_manual(self.warehouse.pk, self.project.pk, opening.pk, uuid4(), "tester")
        self.assertEqual(self.balance(), Decimal("-30"))
        self.assertEqual(reversal.reverses_id, opening.pk)
        self.assertEqual(reverse_manual(self.warehouse.pk, self.project.pk, opening.pk, uuid4(), "tester").pk, reversal.pk)
        self.assertEqual(self.balance(), Decimal("-30"))
        post_manual(self.warehouse.pk, self.project.pk, {"kind": "opening", "product_id": self.product.pk,
            "quantity": "120", "operation_id": str(uuid4())}, "tester")
        self.assertEqual(self.balance(), Decimal("90"))
        with self.assertRaises(ValidationError):
            reverse_manual(self.warehouse.pk, self.project.pk,
                FarmStockMovement.objects.get(kind="ap_exit").pk, uuid4(), "tester")

    def test_manual_exit_without_stock(self):
        post_manual(self.warehouse.pk, self.project.pk, {"kind": "exit", "product_id": self.product.pk,
            "quantity": "120", "operation_id": str(uuid4())}, "tester")
        self.assertEqual(self.balance(), Decimal("-20"))


    def test_duplicate_farmbox_id_different_units(self):
        duplicate = Defensivo.objects.create(
            produto="Test solid product", unidade_medida="kg_ha",
            formulacao="liquido", tipo="herbicida",
            id_farmbox=self.product.id_farmbox, ativo=False,
        )
        self.mutate(self.payload(amount=30))
        self.assertEqual(self.balance(), Decimal("70"))
        self.assertEqual(FarmStockMovement.objects.get(kind="ap_exit").product_id, self.product.pk)
        self.assertFalse(FarmStockBalance.objects.filter(warehouse=self.warehouse, product=duplicate).exists())

    def test_duplicate_farmbox_id_same_unit_exact_snapshot_name(self):
        Defensivo.objects.create(
            produto="Different liquid product", unidade_medida="l_ha",
            formulacao="liquido", tipo="herbicida",
            id_farmbox=self.product.id_farmbox,
        )
        self.mutate(self.payload(amount=30))
        self.assertEqual(FarmStockMovement.objects.get(kind="ap_exit").product_id, self.product.pk)
        self.assertEqual(self.balance(), Decimal("70"))

    def test_ambiguous_farmbox_id_without_name_match_is_rejected(self):
        Defensivo.objects.create(
            produto="Different liquid product", unidade_medida="l_ha",
            formulacao="liquido", tipo="herbicida",
            id_farmbox=self.product.id_farmbox,
        )
        self.mongo.doc["inputs"][0]["input"]["name"] = "Unmatched historical name"
        with self.assertRaises(ValidationError):
            self.mutate(self.payload(amount=30))
        self.assertEqual(self.balance(), Decimal("100"))
        self.assertFalse(self.mongo.doc["input_movimentations"])
        self.assertFalse(FarmStockPending.objects.exists())


    def test_shared_warehouse_single_balance(self):
        second = Projeto.objects.create(nome="Second stock project", id_d=999002, fazenda=self.project.fazenda)
        FarmWarehouseProject.objects.create(warehouse=self.warehouse, projeto=second, is_default=True)
        post_manual(self.warehouse.pk, second.pk, {"kind": "entry", "product_id": self.product.pk,
            "quantity": "25", "operation_id": str(uuid4())}, "tester")
        self.mutate(self.payload(amount=30))
        self.assertEqual(self.balance(), Decimal("95"))
        self.assertEqual(FarmStockMovement.objects.get(kind="entry").projeto_id, second.pk)
        self.assertEqual(FarmStockMovement.objects.get(kind="ap_exit").projeto_id, self.project.pk)

    def test_unlinked_project_cannot_post(self):
        from rest_framework.exceptions import NotFound
        second = Projeto.objects.create(nome="Unlinked stock project", id_d=999003, fazenda=self.project.fazenda)
        with self.assertRaises(NotFound):
            post_manual(self.warehouse.pk, second.pk, {"kind": "entry", "product_id": self.product.pk,
                "quantity": "25", "operation_id": str(uuid4())}, "tester")
        self.assertEqual(self.balance(), Decimal("100"))


    def test_retroactive_manual_entry_and_edit(self):
        from datetime import timedelta
        day = timezone.localdate() - timedelta(days=3)
        data = {"kind": "entry", "product_id": self.product.pk, "quantity": "20",
                "operation_id": str(uuid4()), "movement_date": day.isoformat()}
        entry = post_manual(self.warehouse.pk, self.project.pk, data, "tester")
        self.assertEqual(entry.movement_date, day)
        self.assertEqual(movement_data(entry)["movement_date"], day.isoformat())
        self.assertEqual(post_manual(self.warehouse.pk, self.project.pk, data, "tester").pk, entry.pk)
        with self.assertRaises(ValidationError):
            post_manual(self.warehouse.pk, self.project.pk, {**data, "movement_date": timezone.localdate().isoformat()}, "tester")
        self.assertEqual(self.balance(), Decimal("120"))
        corrected = {**data, "operation_id": str(uuid4()), "quantity": "15", "movement_date": (day - timedelta(days=2)).isoformat()}
        args = (self.warehouse.pk, self.project.pk, entry.pk, corrected, "tester", {self.project.pk})
        replacement = edit_manual(*args)
        self.assertEqual(self.balance(), Decimal("115"))
        self.assertEqual(replacement.movement_date.isoformat(), corrected["movement_date"])
        self.assertEqual(entry.reversal.movement_date, day)
        self.assertEqual(edit_manual(*args).pk, replacement.pk)
        self.assertEqual(self.balance(), Decimal("115"))
        self.assertEqual(FarmStockMovement.objects.filter(reverses=entry).count(), 1)

    def test_invalid_edit_rolls_back_reversal_and_stock(self):
        opening = FarmStockMovement.objects.get(kind="opening")
        data = {"kind": "entry", "product_id": self.product.pk, "quantity": "0",
                "operation_id": str(uuid4()), "movement_date": timezone.localdate().isoformat()}
        with self.assertRaises(ValidationError):
            edit_manual(self.warehouse.pk, self.project.pk, opening.pk, data, "tester", {self.project.pk})
        self.assertFalse(FarmStockMovement.objects.filter(reverses=opening).exists())
        self.assertEqual(self.balance(), Decimal("100"))

    def test_effective_date_validation_and_order(self):
        from datetime import timedelta
        today = timezone.localdate()
        data = {"kind": "entry", "product_id": self.product.pk, "quantity": "10",
                "operation_id": str(uuid4())}
        for day in ["2026-02-30", (today + timedelta(days=1)).isoformat(), ""]:
            with self.assertRaises(ValidationError):
                post_manual(self.warehouse.pk, self.project.pk, {**data, "movement_date": day}, "tester")
        m = post_manual(self.warehouse.pk, self.project.pk,
                        {**data, "movement_date": (today - timedelta(days=2)).isoformat()}, "tester")
        opening = FarmStockMovement.objects.get(kind="opening")
        self.assertLess(effective_history_key(movement_data(m)), effective_history_key(movement_data(opening)))


    def test_edit_preserves_original_project_and_rejects_ap(self):
        from rest_framework.exceptions import PermissionDenied
        other = Projeto.objects.create(nome="Other project", id_d=999002, fazenda=self.project.fazenda)
        FarmWarehouseProject.objects.create(warehouse=self.warehouse, projeto=other, is_default=True)
        opening = FarmStockMovement.objects.get(kind="opening")
        data = {"kind": "opening", "product_id": self.product.pk, "quantity": "80",
                "operation_id": str(uuid4()), "movement_date": timezone.localdate().isoformat()}
        with self.assertRaises(PermissionDenied):
            edit_manual(self.warehouse.pk, other.pk, opening.pk, data, "tester", {other.pk})
        replacement = edit_manual(self.warehouse.pk, other.pk, opening.pk, data, "tester", {other.pk, self.project.pk})
        self.assertEqual(replacement.projeto_id, self.project.pk)
        self.mutate(self.payload(amount=10))
        with self.assertRaises(ValidationError):
            edit_manual(self.warehouse.pk, self.project.pk, FarmStockMovement.objects.get(kind="ap_exit").pk,
                        {**data, "operation_id": str(uuid4())}, "tester", {self.project.pk})
        self.assertEqual(self.balance(), Decimal("70"))
