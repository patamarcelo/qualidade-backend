from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from diamante.farm_applicacoes.management import application_author_names
from diamante.farm_applicacoes.movements import register


class FarmMovementAuthorTests(SimpleTestCase):
    def test_registration_preserves_authenticated_name_on_every_product(self):
        now = "2026-12-27T12:00:00Z"
        doc = {
            "id": -123, "farm_schema_version": 2, "plantations": [],
            "inputs": [
                {"input": {"id": product}, "sought_quantity": 20, "sought_quantity_unit": "l"}
                for product in (1, 2)
            ],
        }
        data = {"kind": "removed", "_validated_storage_id": -9,
                "_farm_actor": {"name": "  Gilberto Silva  "},
                "items": [{"input_id": product, "value": 10} for product in (1, 2)]}
        entry = {"operation_id": "operation-1"}
        register(doc, data, now, "actor-uid", entry)
        moves = doc["input_movimentations"]
        self.assertEqual(len(moves), 2)
        self.assertEqual([m["created_by_name"] for m in moves], ["Gilberto Silva"] * 2)
        self.assertEqual([m["farm_operation_id"] for m in moves], ["operation-1"] * 2)
        self.assertEqual(entry["movement_ids"], [m["id"] for m in moves])

    @patch("diamante.farm_applicacoes.management.get_farm_firebase_app")
    @patch("diamante.farm_applicacoes.management.auth")
    def test_enriches_both_histories_in_one_lookup_without_overwriting(self, auth, firebase):
        progress = {"source": "farmapplicacoes", "created_by": "uid"}
        movement = {"farm_uid": "uid"}
        snapshot = {"farm_uid": "uid", "created_by_name": "Original"}
        legacy = {"created_by": "uid"}
        unknown = {"farm_uid": "unknown"}
        auth.get_users.return_value.users = [
            SimpleNamespace(uid="uid", display_name=None,
                            provider_data=[SimpleNamespace(display_name="  Gilberto Silva  ")])
        ]
        auth.UidIdentifier.side_effect = lambda uid: uid
        application_author_names([{"progresses": [progress, legacy],
                                   "input_movimentations": [movement, snapshot, unknown]}])
        auth.get_users.assert_called_once_with(["uid", "unknown"], app=firebase.return_value)
        self.assertEqual(progress["created_by_name"], "Gilberto Silva")
        self.assertEqual(movement["created_by_name"], "Gilberto Silva")
        self.assertEqual(snapshot["created_by_name"], "Original")
        self.assertNotIn("created_by_name", legacy)
        self.assertNotIn("created_by_name", unknown)

    @patch("diamante.farm_applicacoes.management.get_farm_firebase_app")
    @patch("diamante.farm_applicacoes.management.auth")
    def test_unavailable_firebase_does_not_block_history(self, auth, firebase):
        movement = {"farm_uid": "unknown"}
        auth.get_users.side_effect = RuntimeError("unavailable")
        with self.assertLogs("diamante.farm_applicacoes.management", level="WARNING"):
            application_author_names([{"input_movimentations": [movement]}])
        self.assertNotIn("created_by_name", movement)
