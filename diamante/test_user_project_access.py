import json
from types import SimpleNamespace
from unittest.mock import patch
from django.test import TestCase
from rest_framework.test import APIRequestFactory
from diamante.models import Fazenda, Projeto, UserProjectAccess
from diamante.farm_applicacoes import management, project_access


class UserProjectAccessTests(TestCase):
    def setUp(self):
        self.farm = Fazenda.objects.create(nome="ACL Farm", id_d=987654)
        self.p1 = Projeto.objects.create(nome="ACL One", id_d=987654, fazenda=self.farm, farm_applicacoes_enabled=True)
        self.p2 = Projeto.objects.create(nome="ACL Two", id_d=987655, fazenda=self.farm, farm_applicacoes_enabled=True)
        self.user = SimpleNamespace(uid="test-uid", custom_claims={"canAccessFarmApplicacoes": True, "projetosLiberados": [self.p1.nome]})
        self.factory = APIRequestFactory()

    def test_legacy_fallback_and_canonical_empty(self):
        self.assertEqual(list(project_access.granted_projects(self.user)), [self.p1])
        UserProjectAccess.objects.create(uid=self.user.uid, updated_by="admin")
        self.assertFalse(project_access.granted_projects(self.user).exists())
        self.assertEqual(project_access.granted_names(self.user), [])

    def test_ids_survive_rename_and_do_not_follow_reused_name(self):
        UserProjectAccess.objects.create(uid=self.user.uid, project_ids=[self.p1.pk], updated_by="admin")
        self.p1.nome = "ACL Renamed"
        self.p1.save()
        self.p2.nome = "ACL One"
        self.p2.save()
        self.assertEqual(project_access.granted_names(self.user), ["ACL Renamed"])
        self.assertEqual(list(project_access.granted_projects(self.user)), [self.p1])

    def test_non_admin_rejected(self):
        with patch.object(management, "authenticated_user", return_value=self.user):
            result = project_access.user_project_access(self.factory.patch("/", {"projetosLiberados": []}, format="json"), self.user.uid)
        self.assertEqual(result.status_code, 403)
        self.assertFalse(UserProjectAccess.objects.filter(uid=self.user.uid).exists())

    def test_admin_saves_project_ids_and_preserves_general_claims(self):
        actor = SimpleNamespace(uid="admin", custom_claims={"admin": True})
        with patch.object(management, "authenticated_user", return_value=actor), \
             patch.object(project_access, "get_farm_firebase_app"), \
             patch.object(project_access.auth, "get_user", return_value=self.user), \
             patch.object(project_access.auth, "set_custom_user_claims") as update:
            result = project_access.user_project_access(self.factory.patch("/", {"projetosLiberados": [self.p2.nome]}, format="json"), self.user.uid)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(UserProjectAccess.objects.get(uid=self.user.uid).project_ids, [self.p2.pk])
        payload = update.call_args.args[1]
        self.assertIsInstance(payload, str)
        self.assertLessEqual(len(payload.encode("utf-8")), 1000)
        sent_claims = json.loads(payload)
        self.assertTrue(sent_claims["canAccessFarmApplicacoes"])
        self.assertEqual(sent_claims["projetosLiberados"], [self.p2.nome])

    def test_invalid_legacy_sync_rolls_back_canonical_record(self):
        actor = SimpleNamespace(uid="admin", custom_claims={"admin": True})
        with patch.object(management, "authenticated_user", return_value=actor), \
             patch.object(project_access, "get_farm_firebase_app"), \
             patch.object(project_access.auth, "get_user", return_value=self.user), \
             patch.object(project_access.auth, "set_custom_user_claims", side_effect=ValueError("payload rejected")):
            result = project_access.user_project_access(self.factory.patch("/", {"projetosLiberados": [self.p2.nome]}, format="json"), self.user.uid)
        self.assertEqual(result.status_code, 400)
        self.assertFalse(UserProjectAccess.objects.filter(uid=self.user.uid).exists())

    def test_admin_adds_grants_without_revoking_or_remapping_legacy(self):
        actor = SimpleNamespace(uid="admin", custom_claims={"admin": True})
        UserProjectAccess.objects.create(uid=self.user.uid, project_ids=[self.p1.pk],
                                         legacy_names=["UBS"], updated_by="old")
        with patch.object(management, "authenticated_user", return_value=actor), \
             patch.object(project_access, "get_farm_firebase_app"), \
             patch.object(project_access.auth, "get_user", return_value=self.user), \
             patch.object(project_access.auth, "set_custom_user_claims") as update:
            for _ in range(2):
                result = project_access.user_project_access(self.factory.post("/", {"project_ids": [self.p2.pk]}, format="json"), self.user.uid)
                self.assertEqual(result.status_code, 200)
            row = UserProjectAccess.objects.get(uid=self.user.uid)
            self.assertEqual(row.project_ids, sorted([self.p1.pk, self.p2.pk]))
            self.assertEqual(row.legacy_names, ["UBS"])
            self.assertTrue(json.loads(update.call_args.args[1])["canAccessFarmApplicacoes"])

    def test_add_grants_migrates_legacy_and_rejects_invalid_or_disabled(self):
        actor = SimpleNamespace(uid="admin", custom_claims={"admin": True})
        with patch.object(management, "authenticated_user", return_value=actor), \
             patch.object(project_access, "get_farm_firebase_app"), \
             patch.object(project_access.auth, "get_user", return_value=self.user), \
             patch.object(project_access.auth, "set_custom_user_claims"):
            bad = project_access.user_project_access(self.factory.post("/", {"project_ids": [True]}, format="json"), self.user.uid)
            self.assertEqual(bad.status_code, 400)
            self.assertFalse(UserProjectAccess.objects.filter(uid=self.user.uid).exists())
            result = project_access.user_project_access(self.factory.post("/", {"project_ids": [self.p2.pk]}, format="json"), self.user.uid)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(UserProjectAccess.objects.get(uid=self.user.uid).project_ids, sorted([self.p1.pk, self.p2.pk]))
            self.user.disabled = True
            result = project_access.user_project_access(self.factory.post("/", {"project_ids": [self.p2.pk]}, format="json"), self.user.uid)
            self.assertEqual(result.status_code, 400)

    def test_add_grants_requires_admin(self):
        with patch.object(management, "authenticated_user", return_value=self.user):
            result = project_access.user_project_access(self.factory.post("/", {"project_ids": [self.p2.pk]}, format="json"), self.user.uid)
        self.assertEqual(result.status_code, 403)
        self.assertFalse(UserProjectAccess.objects.filter(uid=self.user.uid).exists())
