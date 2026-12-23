from unittest import TestCase
from unittest.mock import Mock, patch

from diamante.farm_applicacoes.application_counts import count_open_applications


class OpenApplicationCountTests(TestCase):
    def test_aggregate_once_with_scope_and_without_limit(self):
        collection = Mock()
        collection.aggregate.return_value = [
            {"_id": "Alfa", "count": 250},
            {"_id": "Beta", "count": 2},
            {"_id": "Private", "count": 999},
        ]
        result = count_open_applications(collection, [(1, "Alfa"), (2, "Beta"), (3, "Empty")])
        self.assertEqual(result, {"1": 250, "2": 2, "3": 0})
        collection.aggregate.assert_called_once()
        pipeline = collection.aggregate.call_args.args[0]
        self.assertEqual(pipeline[0]["$match"]["farmApplicacoes"], True)
        self.assertEqual(pipeline[0]["$match"]["status"], {"$in": ["sought", "active"]})
        self.assertEqual(pipeline[0]["$match"]["plantations.0.plantation.farm_name"],
                         {"$in": ["Alfa", "Beta", "Empty"]})
        self.assertEqual(pipeline[1]["$project"]["project_names"]["$map"]["in"],
                         {"$ifNull": ["$$row.plantation.farm_name", None]})
        self.assertEqual(pipeline[2], {"$match": {"$expr": {"$eq": [
            {"$size": {"$setUnion": ["$project_names", []]}}, 1
        ]}}})
        self.assertEqual(pipeline[3]["$group"]["count"], {"$sum": 1})
        self.assertFalse(any("$limit" in stage for stage in pipeline))

    def test_empty_scope_never_queries_mongo(self):
        collection = Mock()
        self.assertEqual(count_open_applications(collection, []), {})
        collection.aggregate.assert_not_called()

    def test_zero_count_for_authorized_project_without_applications(self):
        collection = Mock()
        collection.aggregate.return_value = []
        self.assertEqual(count_open_applications(collection, [(1, "Alfa")]), {"1": 0})


class OpenApplicationCountEndpointTests(TestCase):
    def test_endpoint_uses_access_scope_and_closes_connection(self):
        from rest_framework.test import APIRequestFactory
        from diamante.farm_applicacoes import management
        collection = Mock()
        collection.aggregate.return_value = [{"_id": "Alfa", "count": 3}]
        allowed = Mock()
        allowed.values_list.return_value = [(12, "Alfa")]
        with patch.object(management, "access", return_value=({}, allowed)) as access, \
             patch.object(management, "conect_mongo_db", return_value=[collection]):
            response = management.application_counts(APIRequestFactory().get("/"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {"by_project": {"12": 3}})
        access.assert_called_once()
        allowed.values_list.assert_called_once_with("pk", "nome")
        collection.database.client.close.assert_called_once()

    def test_denied_access_does_not_query_mongo(self):
        from rest_framework.exceptions import PermissionDenied
        from rest_framework.test import APIRequestFactory
        from diamante.farm_applicacoes import management
        with patch.object(management, "access", side_effect=PermissionDenied), \
             patch.object(management, "conect_mongo_db") as mongo:
            response = management.application_counts(APIRequestFactory().get("/"))
        self.assertEqual(response.status_code, 403)
        mongo.assert_not_called()
