"""Project deletion must not orphan applications stored in MongoDB."""
from unittest.mock import patch, MagicMock
from types import SimpleNamespace

from django.db.models.deletion import ProtectedError
from django.test import TestCase, SimpleTestCase

from diamante.models import Fazenda, Projeto, Safra, FarmApplicacoesSequence
from diamante.farm_applicacoes.project_deletion import (
    _has_applications, delete_project_sequence,
)


class FarmProjectDeletionGuardTests(SimpleTestCase):
    def setUp(self):
        self.project = SimpleNamespace(nome="Projeto teste", pk=42, id_farmbox=None)
        self.sequence = SimpleNamespace(projeto_id=42, projeto=self.project)

    @patch("diamante.farm_applicacoes.project_deletion.models.CASCADE")
    @patch("diamante.farm_applicacoes.project_deletion._has_applications", return_value=False)
    def test_counter_cascades_only_when_empty(self, lookup, cascade):
        delete_project_sequence("collector", "field", [self.sequence], "default")
        cascade.assert_called_once_with("collector", "field", [self.sequence], "default")

    @patch("diamante.farm_applicacoes.project_deletion.models.CASCADE")
    @patch("diamante.farm_applicacoes.project_deletion._has_applications", return_value=True)
    def test_counter_remains_protected_with_existing_application(self, lookup, cascade):
        with self.assertRaises(ProtectedError):
            delete_project_sequence("collector", "field", [self.sequence], "default")
        cascade.assert_not_called()

    @patch("diamante.farm_applicacoes.project_deletion.models.CASCADE")
    @patch("diamante.farm_applicacoes.project_deletion._has_applications", side_effect=RuntimeError("Mongo unavailable"))
    def test_counter_remains_protected_when_lookup_fails(self, lookup, cascade):
        with self.assertRaises(ProtectedError):
            delete_project_sequence("collector", "field", [self.sequence], "default")
        cascade.assert_not_called()

    @patch("qualidade_project.mongo_api.conect_mongo_db")
    def test_checks_live_internal_applications_and_closes_connection(self, connect):
        collection = MagicMock()
        collection.find_one.return_value = None
        connect.return_value = [collection]
        self.assertFalse(_has_applications([self.project]))
        collection.find_one.assert_called_once_with({
            "farmApplicacoes": True,
            "$or": [
                {"plantations.plantation.farm_name": {"$in": ["Projeto teste"]}},
                {"plantations.plantation.farm.id": {"$in": [42]}},
            ],
        }, {"_id": 1})
        collection.database.client.close.assert_called_once()


class FarmProjectDeletionIntegrationTests(TestCase):
    def setUp(self):
        farm = Fazenda.objects.create(nome="FarmDeletionTest", id_d=987001)
        self.project = Projeto.objects.create(
            nome="Projeto vazio", id_d=987001, fazenda=farm,
            farm_applicacoes_enabled=True,
        )
        self.other = Projeto.objects.create(
            nome="Outro projeto", id_d=987002, fazenda=farm,
        )
        self.season = Safra.objects.create(safra="2098/2099")
        self.counter = FarmApplicacoesSequence.objects.create(
            projeto=self.project, safra=self.season, last_number=5,
        )
        self.other_counter = FarmApplicacoesSequence.objects.create(
            projeto=self.other, safra=self.season, last_number=9,
        )

    @patch("diamante.farm_applicacoes.project_deletion._has_applications", return_value=False)
    def test_empty_project_deletes_its_counter_but_not_other_records(self, lookup):
        pk, counter_pk = self.project.pk, self.counter.pk
        self.project.delete()
        self.assertFalse(Projeto.objects.filter(pk=pk).exists())
        self.assertFalse(FarmApplicacoesSequence.objects.filter(pk=counter_pk).exists())
        self.assertTrue(FarmApplicacoesSequence.objects.filter(pk=self.other_counter.pk, last_number=9).exists())
        self.assertTrue(Safra.objects.filter(pk=self.season.pk).exists())

    @patch("diamante.farm_applicacoes.project_deletion._has_applications", return_value=True)
    def test_project_with_applications_stays_protected(self, lookup):
        with self.assertRaises(ProtectedError):
            self.project.delete()
        self.assertTrue(Projeto.objects.filter(pk=self.project.pk).exists())
        self.assertTrue(FarmApplicacoesSequence.objects.filter(pk=self.counter.pk).exists())

    @patch("diamante.farm_applicacoes.project_deletion._has_applications", side_effect=[False, True])
    def test_rechecks_after_project_lock(self, lookup):
        with self.assertRaises(ProtectedError):
            self.project.delete()
