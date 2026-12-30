import json
import unittest
from .project_access_policy import legacy_projection, normalize_names, serialize_claims, size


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

    def test_python_sdk_payload_same_as_measured(self):
        # The SDK reserializes dicts with ASCII escapes and spaces. This
        # selection would fail with the old dict-based call.
        names = [f"Projeto São João {i}" for i in range(35)]
        claims = {"isActive": True}
        result = legacy_projection(claims, names)
        self.assertEqual(result["projetosLiberados"], names)
        self.assertGreater(len(json.dumps(result)), 1000)
        payload = serialize_claims(result)
        self.assertLessEqual(len(payload.encode("utf-8")), 1000)
        self.assertEqual(json.loads(payload), result)

    def test_expansion_over_limit_keeps_exact_existing_claims(self):
        claims = {"admin": True, "projetosLiberados": ["Z", "A"]}
        expanded = ["A", "Z"] + [f"Projeto novo {i}" for i in range(250)]
        self.assertEqual(legacy_projection(claims, expanded), claims)
