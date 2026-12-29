from types import SimpleNamespace
from django.test import SimpleTestCase, TestCase

from .models import EmailAberturaST, Fazenda, Projeto, TiposAtividadeEmails
from .pre_st_config import consolidate_open_apps, resolve_destination, pre_st_email_recipients, resolve_request_route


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


    def test_multiple_farms_same_destination_only_selected_farm_scope(self):
        self.catalog.extend([
            project("Projeto Fora", 7, "0208", "01", fazenda_id=7),
            project("Projeto Outra Filial", 8, "0206", "01", fazenda_id=4),
            project("Projeto Mesmo Grupo", 9, "0208", "01", fazenda_id=6),
            project("Projeto Outro Armazem", 11, "0208", "02", fazenda_id=6),
        ])
        mode, route = resolve_request_route(self.catalog, ["Cacique", "Outra Fazenda"])
        self.assertEqual(mode, "protheus")
        self.assertEqual(route, (frozenset({4, 6}), "0208", "01"))
        rows = consolidate_open_apps([
            ap("Cacique", 4, 10), ap("Safira", 5, 10),
            ap("Outra Fazenda", 6, 10), ap("Mesmo Grupo", 9, 10),
            ap("Fora", 7, 10), ap("Outra Filial", 8, 10),
            ap("Outro Armazem", 11, 10),
        ], self.catalog, route)
        self.assertEqual([(r["inputId"], r["totalQuantityOpen"]) for r in rows], [(10, 64.0)])
        for names in (["Cacique", "Outra Filial"], ["Outra Fazenda", "Outro Armazem"],
                      ["Cacique", "Novo Horizonte"]):
            with self.assertRaises(ValueError):
                resolve_request_route(self.catalog, names)



class InternalPreStTests(SimpleTestCase):
    def test_internal_scope_and_mixed_modes(self):
        a = project("Projeto A", 1, "", "", False, fazenda_id=10)
        b = project("Projeto B", 2, "", "", False, fazenda_id=10)
        c = project("Projeto C", 3, "", "", False, fazenda_id=11)
        d = project("Projeto D", 4, "0206", "06", True, fazenda_id=10)
        catalog = [a, b, c, d]
        mode, route = resolve_request_route(catalog, ["A"])
        self.assertEqual(mode, "internal")
        rows = consolidate_open_apps([ap("A", 1, 10), ap("B", 2, 10),
                                     ap("C", 3, 10), ap("D", 4, 10)], catalog, route)
        self.assertEqual(rows[0]["totalQuantityOpen"], 16.0)
        for names in (["A", "C"], ["A", "D"], ["Unknown"]):
            with self.assertRaises(ValueError):
                resolve_request_route(catalog, names)


class PreStEmailRecipientsTests(TestCase):
    def setUp(self):
        farm = Fazenda.objects.create(nome="Fazenda Teste Email Pré-ST", id_d=990001)
        self.ouro = Projeto.objects.create(nome="Projeto Ouro Branco Teste", id_d=990001, fazenda=farm)
        self.other = Projeto.objects.create(nome="Projeto Safira Teste", id_d=990002, fazenda=farm)
        self.unselected = Projeto.objects.create(nome="Projeto Cacíque Teste", id_d=990003, fazenda=farm)
        self.catalog = [self.ouro, self.other, self.unselected]
        self.opening, _ = TiposAtividadeEmails.objects.get_or_create(tipo="Abertura St")
        self.other_activity, _ = TiposAtividadeEmails.objects.get_or_create(tipo="Outro Teste Pré-ST")
        self.add_recipient("ouro@example.com", [self.ouro], self.opening)
        self.add_recipient("both@example.com", [self.ouro, self.other], self.opening)
        self.add_recipient("safira@example.com", [self.other], self.opening)
        self.add_recipient("outside@example.com", [self.unselected], self.opening)
        self.add_recipient("inactive@example.com", [self.ouro], self.opening, active=False)
        self.add_recipient("wrong-activity@example.com", [self.ouro], self.other_activity)

    def add_recipient(self, email, projects, activity, active=True):
        recipient = EmailAberturaST.objects.create(email=email, ativo=active)
        recipient.projetos.add(*projects)
        recipient.atividade.add(activity)

    def test_project_and_farm_prefixes_select_same_recipients(self):
        expected = ["both@example.com", "ouro@example.com"]
        for name in ("Projeto Ouro Branco Teste", "Fazenda Ouro Branco Teste", "  ouro branco teste  "):
            self.assertEqual(pre_st_email_recipients(self.catalog, [name]), expected)

    def test_all_selected_projects_without_duplicates_or_unselected_recipients(self):
        self.assertEqual(
            pre_st_email_recipients(self.catalog, ["Projeto Ouro Branco Teste", "Fazenda Safira Teste"]),
            ["both@example.com", "ouro@example.com", "safira@example.com"],
        )

    def test_unknown_project_does_not_broaden_recipients(self):
        with self.assertRaises(ValueError):
            pre_st_email_recipients(self.catalog, ["Projeto desconhecido"])
        self.assertEqual(pre_st_email_recipients(self.catalog, []), [])
