"""Stock bridge integration tests. MongoDB is simulated; use an isolated PostgreSQL test DB."""
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from diamante.models import Fazenda, Projeto, Defensivo, FarmWarehouse, FarmStockBalance, FarmStockMovement, FarmStockPending
from diamante.farm_applicacoes.stock import post_manual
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


def simulate_change(original, data, uid, now):
    doc = deepcopy(original)
    entry = {"operation_id": data["operation_id"], "uid": uid, "action": data["action"]}
    if data["action"] == "register_movement":
        seq = doc.get("farm_movement_sequence", 0) + 1
        m = {"id": doc["id"] * 1000000 - seq, "input_id": data["items"][0]["input_id"],
             "storage_id": data["_validated_storage_id"], "unit": "l",
             "value": float(data["items"][0]["value"]), "kind": data["kind"]}
        doc["input_movimentations"].append(m)
        doc["farm_movement_sequence"] = seq
        entry["movement_ids"] = [m["id"]]
    else:
        m = next(m for m in doc["input_movimentations"] if m["id"] == data["movement_id"])
        doc["input_movimentations"].remove(m)
        entry["deleted_movement"] = m
    doc["farm_execution_audit"].append(entry)
    doc["updated_at"] = now
    return doc


class FarmStockBridgeTests(TransactionTestCase):
    def setUp(self):
        farm = Fazenda.objects.create(nome="Stock test", id_d=999001)
        self.project = Projeto.objects.create(nome="Stock project", id_d=999001, fazenda=farm)
        self.warehouse = FarmWarehouse.objects.create(projeto=self.project, name="Test", stock_enabled_at=timezone.now())
        self.product = Defensivo.objects.create(produto="Test product", unidade_medida="l_ha",
            formulacao="liquido", tipo="herbicida", id_farmbox=987654)
        post_manual(self.warehouse.pk, self.project.pk, {"kind": "opening", "product_id": self.product.pk,
            "quantity": "100", "operation_id": str(uuid4())}, "tester")
        self.mongo = FakeMongo({"_id": "mock", "id": -123, "code": "AP-test", "status": "active",
            "updated_at": timezone.localtime().isoformat(), "plantations": [], "input_movimentations": [],
            "farm_execution_audit": []})
        self.query = {"id": -123, "plantations.0.plantation.farm_name": self.project.nome}

    def balance(self):
        return FarmStockBalance.objects.get(warehouse=self.warehouse, product=self.product).quantity

    def payload(self, kind="removed", amount=30):
        return {"action": "register_movement", "operation_id": str(uuid4()), "version": self.mongo.doc["updated_at"],
                "kind": kind, "_validated_storage_id": -self.warehouse.pk,
                "items": [{"input_id": self.product.id_farmbox, "value": amount}]}

    def mutate(self, data):
        with patch("diamante.farm_applicacoes.stock_bridge.change_document", side_effect=simulate_change):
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

    def test_insufficient_stock_no_mongo_write(self):
        with self.assertRaises(ValidationError):
            self.mutate(self.payload(amount=101))
        self.assertEqual(self.balance(), Decimal("100"))
        self.assertFalse(self.mongo.doc["input_movimentations"])
        self.assertFalse(FarmStockPending.objects.exists())

    def test_manual_mode_no_physical_posting(self):
        self.warehouse.stock_enabled_at = None
        self.warehouse.save(update_fields=["stock_enabled_at"])
        self.mutate(self.payload())
        self.assertEqual(self.balance(), Decimal("100"))
        self.assertEqual(len(self.mongo.doc["input_movimentations"]), 1)
        self.assertFalse(FarmStockPending.objects.exists())
