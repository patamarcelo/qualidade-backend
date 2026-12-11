from types import SimpleNamespace
from django.test import SimpleTestCase

from .pre_st_config import consolidate_open_apps, resolve_destination


def project(name, farmbox_id, filial, armazem, enabled=True, fazenda_id=None):
    return SimpleNamespace(nome=name, id_farmbox=farmbox_id, fazenda_id=fazenda_id or farmbox_id, protheus_enabled=enabled,
                           protheus_filial=filial, protheus_armazem=armazem)


def ap(name, farm_id, product, status="sought", sought=10, applied=2, dosage=2, kind="Herbicida"):
    return {"status": status, "plantations": [{"plantation": {"farm_name": name, "farm": {"id": farm_id}},
        "sought_area": sought, "applied_area": applied}],
        "inputs": [{"input": {"id": product, "name": str(product), "input_type_name": kind},
                    "sought_dosage_value": dosage}]}


class PreStConfigTests(SimpleTestCase):
    def setUp(self):
        self.catalog = [project("Projeto Ouro Branco", 1, "0206", "06"),
                        project("Fazenda Benção de Deus", 2, "0206", "01"),
                        project("Projeto Novo Horizonte", 3, "", "", False),
                        project("Fazenda Cacique", 4, "0208", "01", fazenda_id=4),
                        project("Fazenda Safira", 5, "0208", "01", fazenda_id=4),
                        project("Outra Fazenda", 6, "0208", "01")]

    def test_ouro_branco_only_and_remaining(self):
        route = resolve_destination(self.catalog, ["Fazenda Ouro Branco"])
        rows = consolidate_open_apps([
            ap("Fazenda Ouro Branco", 1, 10), ap("Fazenda Ouro Branco", 1, 10, applied=5),
            ap("Fazenda Benção de Deus", 2, 20), ap("Novo Horizonte", 3, 30),
            ap("Ouro Branco", 1, 40, status="closed"), ap("Ouro Branco", 1, 50, applied=10),
            ap("Ouro Branco", 1, 60, kind="Operação"),
        ], self.catalog, route)
        self.assertEqual([(r["inputId"], r["totalQuantityOpen"]) for r in rows], [(10, 26.0)])

    def test_shared_destination_and_incomplete_configuration(self):
        route = resolve_destination(self.catalog, ["Fazenda Cacique"])
        rows = consolidate_open_apps([ap("Safira", 5, 20), ap("Outra Fazenda", 6, 99)], self.catalog, route)
        self.assertEqual([(r["inputId"], r["totalQuantityOpen"]) for r in rows], [(20, 16.0)])
        for names in ([], ["Desconhecido"], ["Novo Horizonte"], ["Ouro Branco", "Benção de Deus"]):
            with self.assertRaises(ValueError):
                resolve_destination(self.catalog, names)
