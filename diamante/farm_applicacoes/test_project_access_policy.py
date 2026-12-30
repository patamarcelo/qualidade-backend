import unittest
from .project_access_policy import legacy_projection, normalize_names, size


class ProjectAccessPolicyTests(unittest.TestCase):
    def test_dedup_and_empty(self):
        self.assertEqual(normalize_names([" Projeto A ", "", None, "Projeto A"]), ["Projeto A"])
        self.assertEqual(normalize_names(None), [])

    def test_small_grant_keeps_claims(self):
        claims = {"admin": False, "canEditFarmApplicacoes": True, "projetosLiberados": ["A"]}
        result = legacy_projection(claims, ["B"])
        self.assertEqual(result["projetosLiberados"], ["B"])
        self.assertTrue(result["canEditFarmApplicacoes"])

    def test_hundreds_of_projects_keep_preexisting_authorized_grants(self):
        claims = {"isActive": True, "projetosLiberados": ["Projeto Antigo", "Revogado"]}
        new = ["Projeto Antigo"] + [f"Projeto número {i}" for i in range(250)]
        result = legacy_projection(claims, new)
        self.assertEqual(result["projetosLiberados"], ["Projeto Antigo"])
        self.assertLessEqual(size(result), 1000)
        self.assertEqual(len(new), 251)

    def test_revoke_all_clears_legacy(self):
        self.assertEqual(legacy_projection({"projetosLiberados": ["A"]}, [])["projetosLiberados"], [])

    def test_utf8_size_and_unrelated_oversize(self):
        self.assertEqual(size({"a": "é"}), 10)
        with self.assertRaises(ValueError):
            legacy_projection({"other": "é" * 600}, ["A"])
