from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, SimpleTestCase
from rest_framework.exceptions import ValidationError, PermissionDenied
from rest_framework.test import APIRequestFactory

from ..models import Fazenda, Projeto, Talhao, Plantio, Safra, Ciclo, FarmSetupEvent
from . import services, views


ACTOR = SimpleNamespace(uid="admin-1", email="admin@example.invalid", custom_claims={"admin": True})


def points(x=0):
    return [{"lat": y, "lng": lng} for lng, y in [(x, 0), (x + .01, 0), (x + .01, .01), (x, .01)]]


def row(**overrides):
    return {"farm": "Nova Fazenda", "project": "Novo Projeto", "plot": "F01", "area": "23.45", **overrides}


class SetupTests(TestCase):
    def confirm(self, data, actor=ACTOR):
        preview = services.preview(data, ACTOR.uid)
        return services.confirm(data, preview["token"], actor)

    def test_preview_does_not_mutate_and_create_without_geometry(self):
        data = {"rows": [row(), row(plot="F02", area="12,34")]}
        result = services.preview(data, ACTOR.uid)
        self.assertEqual(result["stats"]["plots_created"], 2)
        self.assertFalse(Fazenda.objects.exists())
        self.assertFalse(FarmSetupEvent.objects.exists())
        saved = services.confirm(data, result["token"], ACTOR)
        self.assertEqual(saved["stats"]["without_geometry"], 2)
        t = Talhao.objects.get(id_talhao="F01")
        self.assertIsNone(t.map_geo_points)
        self.assertTrue(t.draw_default)
        self.assertEqual(t.area_total, Decimal("23.45"))
        self.assertEqual(t.id_unico, f"{t.fazenda.id_d}F01")
        self.assertFalse(t.fazenda.farmbox_enabled)
        self.assertEqual(FarmSetupEvent.objects.count(), 1)
        with self.assertRaises(ValidationError):
            services.confirm(data, result["token"], ACTOR)
        self.assertEqual(Talhao.objects.count(), 2)

    def test_new_project_integrations_are_saved_and_return_ids(self):
        data = {"rows": [row(plot="", area="")]}
        preview = services.preview(data, ACTOR.uid)
        key = next(iter(preview["projects"]))
        self.assertTrue(preview["supports_creation_options"])
        saved = services.confirm(data, preview["token"], ACTOR, {
            key: {"farmbox_enabled": True, "farm_applicacoes_enabled": True},
        })
        project = Projeto.objects.get(nome="Novo Projeto")
        self.assertTrue(project.farmbox_enabled)
        self.assertTrue(project.farm_applicacoes_enabled)
        self.assertEqual(saved["created_projects"][key]["id"], project.pk)
        self.assertIsNone(project.id_farmbox)

    def test_integration_options_cannot_change_existing_or_unrelated_project(self):
        data = {"rows": [row(plot="", area="")]}
        self.confirm(data)
        preview = services.preview(data, ACTOR.uid)
        key = next(iter(preview["projects"]))
        with self.assertRaises(ValidationError):
            services.confirm(data, preview["token"], ACTOR, {key: {"farmbox_enabled": True}})
        self.assertFalse(Projeto.objects.get(nome="Novo Projeto").farmbox_enabled)
        new_data = {"rows": [row(project="Outro Projeto", plot="", area="")]}
        preview = services.preview(new_data, ACTOR.uid)
        key = next(iter(preview["projects"]))
        with self.assertRaises(ValidationError):
            services.confirm(new_data, preview["token"], ACTOR, {key: {"farmbox_enabled": "false"}})
        self.assertFalse(Projeto.objects.filter(nome="Outro Projeto").exists())

    def test_farm_and_project_only(self):
        self.confirm({"rows": [row(project="", plot="", area="")]})
        self.assertEqual(Fazenda.objects.count(), 1)
        self.assertFalse(Projeto.objects.exists())
        self.confirm({"rows": [row(plot="", area="")]})
        self.assertEqual(Projeto.objects.count(), 1)
        self.assertFalse(Talhao.objects.exists())

    def test_multiple_project_scope_and_explicit_ids(self):
        data = {"rows": [row(farm_code="5", project_code="101"),
                         row(farm="Outra Fazenda", project="Outro Projeto", plot="F01", project_code="102")]}
        self.confirm(data)
        self.assertEqual(set(Talhao.objects.values_list("id_unico", flat=True)), {"101F01", "102F01"})
        self.assertEqual(Fazenda.objects.get(nome="Nova Fazenda").id_d, 5)
        with self.assertRaises(ValidationError):
            services.preview({"rows": [row(farm="Outra Fazenda")]}, ACTOR.uid)

    def test_geometry_only_preserves_official_area_and_existing_plantio(self):
        self.confirm({"rows": [row()]})
        t = Talhao.objects.get()
        safra = Safra.objects.create(safra="2026/2027")
        ciclo = Ciclo.objects.create(ciclo=1)
        # Use bulk_create to bypass legacy operational save hooks.
        p = Plantio.objects.bulk_create([Plantio(safra=safra, ciclo=ciclo, talhao=t,
                         area_planejamento_plantio=Decimal("21.34"), area_colheita=Decimal("19.99"),
                         area_parcial=Decimal("1.23"))])[0]
        protected = Plantio.objects.bulk_create([Plantio(safra=safra, ciclo=Ciclo.objects.create(ciclo=2), talhao=t,
                             area_colheita=5, farmbox_update_geometry=False)])[0]
        data = {"rows": [row(points=points(), area="99")]}
        preview = services.preview(data, ACTOR.uid)
        self.assertEqual(preview["stats"]["geometry_added"], 1)
        self.assertEqual(preview["stats"]["plantings_synced"], 1)
        self.assertEqual(preview["rows"][0]["area"], "23.45")
        services.confirm(data, preview["token"], ACTOR)
        t.refresh_from_db()
        p.refresh_from_db()
        protected.refresh_from_db()
        self.assertEqual(t.area_total, Decimal("23.45"))
        self.assertEqual(p.area_planejamento_plantio, Decimal("21.34"))
        self.assertEqual(p.area_colheita, Decimal("19.99"))
        self.assertEqual(p.area_parcial, Decimal("1.23"))
        self.assertEqual(p.map_geo_points, t.map_geo_points)
        self.assertIsNone(protected.map_geo_points)
        before = t.map_geo_points
        self.confirm({"rows": [row(points=points(.02), area="11")]})
        t.refresh_from_db()
        self.assertEqual(t.map_geo_points, before)
        self.assertEqual(t.area_total, Decimal("23.45"))

    def test_overlap_block_and_no_partial_records(self):
        data = {"rows": [row(points=points()), row(plot="F02", points=points(.005))]}
        with self.assertRaises(ValidationError):
            services.preview(data, ACTOR.uid)
        self.assertFalse(Fazenda.objects.exists())
        self.confirm({"rows": [row(points=points())]})
        with self.assertRaises(ValidationError):
            services.preview({"rows": [row(plot="F02", points=points(.005))]}, ACTOR.uid)
        self.confirm({"rows": [row(plot="F02", points=points(.01))]})
        self.assertEqual(Talhao.objects.count(), 2)

    def test_stale_token_and_other_actor_rejected(self):
        data = {"rows": [row()]}
        pre = services.preview(data, ACTOR.uid)
        with self.assertRaises(ValidationError):
            services.confirm(data, pre["token"], SimpleNamespace(uid="someone-else"))
        with self.assertRaises(ValidationError):
            services.confirm({"rows": [row(area="42")]}, pre["token"], ACTOR)
        self.assertFalse(Talhao.objects.exists())
        Fazenda.objects.create(nome="Outra fazenda", id_d=500)
        with self.assertRaises(ValidationError):
            services.confirm(data, pre["token"], ACTOR)

    def test_atomic_rollback_if_audit_fails(self):
        data = {"rows": [row()]}
        pre = services.preview(data, ACTOR.uid)
        with patch("diamante.farm_setup.services.audit", side_effect=RuntimeError("test rollback")):
            with self.assertRaises(RuntimeError):
                services.confirm(data, pre["token"], ACTOR)
        self.assertFalse(Fazenda.objects.exists())
        self.assertFalse(Projeto.objects.exists())
        self.assertFalse(Talhao.objects.exists())

    def test_invalid_codes_duplicate_or_invalid_area(self):
        for rows in ([row(area="0")], [row(area="NaN")], [row(area="1.001")],
                     [row(plot="ABCDE12345678")], [row(),row(plot="f01")],
                     [row(project_code="10"),row(project="Outro",project_code="10")]):
            with self.subTest(rows=rows), self.assertRaises(ValidationError):
                services.preview({"rows": rows}, ACTOR.uid)

    def test_replace_plot_geometry_and_area_without_changing_plantings(self):
        self.confirm({"rows": [row(points=points()), row(plot="F02", points=points(.03))]})
        t = Talhao.objects.get(id_talhao="F01")
        safra = Safra.objects.create(safra="2026/2027")
        ciclo = Ciclo.objects.create(ciclo=1)
        p = Plantio.objects.bulk_create([Plantio(safra=safra, ciclo=ciclo, talhao=t,
            map_geo_points=points(), area_planejamento_plantio=Decimal("21.34"), area_colheita=Decimal("19.99"))])[0]
        old_version = services.stamp(t)
        old_id = t.id_unico
        updates = {"map_geo_points": points(.011), "area_total": "30.50", "modulo": "A"}
        services.edit_config("plot", t.pk, {"version": old_version, "values": updates}, ACTOR)
        t.refresh_from_db()
        p.refresh_from_db()
        self.assertEqual(t.id_unico, old_id)
        self.assertEqual(t.area_total, Decimal("30.50"))
        self.assertEqual(t.modulo, "A")
        self.assertEqual(t.map_geo_points, services.serialize(services.polygon(points(.011)))["map_geo_points"])
        self.assertEqual(p.map_geo_points, points())
        self.assertEqual(p.area_colheita, Decimal("19.99"))
        self.assertEqual(p.area_planejamento_plantio, Decimal("21.34"))
        with self.assertRaises(ValidationError):
            services.edit_config("plot", t.pk, {"version": old_version, "values": updates}, ACTOR)
        with self.assertRaises(ValidationError):
            services.edit_config("plot", t.pk, {"version": services.stamp(t), "values":
                {"map_geo_points": points(.035), "area_total": "55"}}, ACTOR)
        t.refresh_from_db()
        self.assertEqual(t.area_total, Decimal("30.50"))
        self.assertEqual(FarmSetupEvent.objects.filter(operation="edit").count(), 1)

    def test_config_add_contour_to_unmapped_plot_and_keep_base_status(self):
        self.confirm({"rows": [row()]})
        t = Talhao.objects.get()
        for is_base in (True, False):
            t.draw_default = is_base
            t.save(update_fields=["draw_default", "modificado"])
            services.edit_config("plot", t.pk, {"version": services.stamp(t), "values":
                {"map_geo_points": points(), "area_total": "31.23"}}, ACTOR)
            t.refresh_from_db()
            self.assertEqual(t.draw_default, is_base)
            self.assertEqual(t.area_total, Decimal("31.23"))
            self.assertTrue(t.map_geo_points)

    def test_config_audit_and_catalog(self):
        self.confirm({"rows": [row()]})
        t = Talhao.objects.get()
        p = t.fazenda
        values = {"version": services.stamp(p), "values": {"capacidade_plantio_ha_dia": 100}}
        services.edit_config("project", p.pk, values, ACTOR)
        p.refresh_from_db()
        self.assertEqual(p.capacidade_plantio_ha_dia, 100)
        with self.assertRaises(ValidationError):
            services.edit_config("project", p.pk, values, ACTOR)
        with patch("diamante.farm_setup.views.authenticated_user", return_value=ACTOR):
            response = views.catalog(APIRequestFactory().get("/"))
        project = response.data["farms"][0]["projects"][0]
        self.assertEqual(project["plots"], 1)
        self.assertEqual(project["missing"], 1)
        self.assertEqual(Decimal(project["area"]), Decimal("23.45"))
        self.assertEqual(FarmSetupEvent.objects.count(), 2)


class AuthenticationAndFileTests(SimpleTestCase):
    def test_admin_required_for_every_endpoint(self):
        request = APIRequestFactory().get("/")
        for claims in ({}, {"admin": "true"}, {"admin": True, "farmApplicacoesOnly": True}):
            with patch("diamante.farm_setup.views.authenticated_user", return_value=SimpleNamespace(custom_claims=claims)):
                with self.assertRaises(PermissionDenied):
                    views.admin_actor(request)
                self.assertEqual(views.catalog(request).status_code, 403)
        # Shared Django token cannot grant access to administrative setup.
        self.assertIn(views.catalog(APIRequestFactory().get("/", HTTP_AUTHORIZATION="Token shared")).status_code, (401, 403))

    def test_multi_kml_candidates_and_invalid_file(self):
        def mark(name, x):
            return f"<Placemark><name>{name}</name><Polygon><outerBoundaryIs><LinearRing><coordinates>{x},0 {x+.01},0 {x+.01},.01 {x},.01 {x},0</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark>"
        a = SimpleUploadedFile("consolidado.kml", ("<kml><Document>"+mark("A",0)+mark("B",.02)+"</Document></kml>").encode())
        b = SimpleUploadedFile("individual.kml", ("<kml>"+mark("C",.04)+"</kml>").encode())
        c = SimpleUploadedFile("invalid.kml", b"not XML")
        req = APIRequestFactory().post("/", {"files":[a,b,c]}, format="multipart")
        with patch("diamante.farm_setup.views.authenticated_user", return_value=ACTOR):
            response = views.import_kml(req)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([p["name"] for p in response.data["polygons"]], ["A","B","C"])
        self.assertEqual(len(response.data["errors"]),1)
        self.assertTrue(all(p["area"] > 0 for p in response.data["polygons"]))
