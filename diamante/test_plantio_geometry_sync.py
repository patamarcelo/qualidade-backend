from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from .models import Fazenda, Projeto, Talhao, Safra, Ciclo, Plantio
from .services.plantio_geometry import sync_missing_plantio_geometry


POINTS = [{"latitude": "-10.1", "longitude": "-48.1"},
          {"latitude": "-10.2", "longitude": "-48.1"},
          {"latitude": "-10.2", "longitude": "-48.2"}]
CENTER = {"lat": -10.16, "lng": -48.13}


class GeometrySyncUnitTests(SimpleTestCase):
    @patch("diamante.services.plantio_geometry.Plantio")
    def test_ignores_nonbase_inactive_or_missing_source(self, model):
        base = dict(pk=1, ativo=True, draw_default=True,
                    talhao_origem_id=None, map_geo_points=POINTS, map_centro_id=CENTER)
        for change in ({"ativo": False}, {"draw_default": False},
                       {"talhao_origem_id": 2}, {"map_geo_points": None},
                       {"map_geo_points": []}, {"map_centro_id": None}):
            self.assertEqual(sync_missing_plantio_geometry(SimpleNamespace(**(base | change))), 0)
        model.objects.filter.assert_not_called()

    @patch("diamante.services.plantio_geometry.Plantio")
    def test_dry_run_does_not_write(self, model):
        talhao = SimpleNamespace(pk=1, ativo=True, draw_default=True,
                                 talhao_origem_id=None, map_geo_points=POINTS, map_centro_id=CENTER)
        qs = model.objects.filter.return_value
        qs.count.return_value = 3
        self.assertEqual(sync_missing_plantio_geometry(talhao, confirmar=False), 3)
        qs.update.assert_not_called()
        qs.select_for_update.assert_not_called()
        self.assertEqual(model.objects.filter.call_args.kwargs, {
            "talhao_id": 1, "ativo": True, "plantio_descontinuado": False,
            "talhao_desativado": False, "finalizado_colheita": False,
            "farmbox_update_geometry": True,
        })


class GeometrySyncTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        farm = Fazenda.objects.create(nome="Geometry sync test", id_d=990001)
        project = Projeto.objects.create(nome="Geometry sync project", id_d=990001, fazenda=farm)
        cls.t = Talhao.objects.create(fazenda=project, id_talhao="LT01", id_unico="990001LT01",
                                      area_total=80, draw_default=True,
                                      map_geo_points=POINTS, map_centro_id=CENTER)
        cls.safra = Safra.objects.create(safra="Geometry sync test")
        cls.other = Talhao.objects.create(fazenda=project, id_talhao="LT02", id_unico="990001LT02",
                                          area_total=80, draw_default=True)

    def plantio(self, n, **extra):
        ciclo = Ciclo.objects.create(ciclo=990000+n)
        return Plantio.objects.create(safra=self.safra, ciclo=ciclo, talhao=self.t,
                                      area_planejamento_plantio=Decimal("78.45"),
                                      area_colheita=Decimal("76.25"),
                                      area_parcial=Decimal("12.30"), **extra)

    @patch("diamante.planner.import_base.read_base_geometries")
    @patch("diamante.planner.import_base.read_official_areas")
    def test_batch_import_preview_and_confirm(self, areas, geometries):
        from .planner.import_base import importar_mapa_base

        p = self.plantio(10)
        areas.return_value = {"lt01": ("LT01", Decimal("80.00"))}
        geometries.return_value = {"lt01": (POINTS, CENTER, Decimal("81.00"))}
        result = importar_mapa_base(self.t.fazenda.nome, "unused.kml", "unused.xlsx")
        self.assertEqual(result["plantios_a_sincronizar"], 1)
        self.assertEqual(result["plantios_sincronizados"], 0)
        p.refresh_from_db()
        self.assertIsNone(p.map_geo_points)

        result = importar_mapa_base(self.t.fazenda.nome, "unused.kml", "unused.xlsx", confirmar=True)
        self.assertEqual(result["plantios_sincronizados"], 1)
        self.assertEqual(result["plantios_a_sincronizar"], 0)
        p.refresh_from_db()
        self.assertEqual(p.map_geo_points, POINTS)
        self.assertEqual(p.area_planejamento_plantio, Decimal("78.45"))
        self.assertEqual(p.area_colheita, Decimal("76.25"))

    def test_only_missing_eligible_geometry_is_materialized_once(self):
        missing = self.plantio(1, map_geo_points=None)
        empty = self.plantio(2, map_geo_points=[])
        existing = self.plantio(3, map_geo_points=[{"lat": 1, "lng": 1}])
        protected = self.plantio(4, farmbox_update_geometry=False)
        inactive = self.plantio(5, ativo=False)
        closed = self.plantio(6, finalizado_colheita=True)
        discontinued = self.plantio(7, plantio_descontinuado=True)
        disabled = self.plantio(8, talhao_desativado=True)
        unrelated = self.plantio(9)
        Plantio.objects.filter(pk=unrelated.pk).update(talhao=self.other)
        self.assertEqual(sync_missing_plantio_geometry(self.t, confirmar=False), 2)
        missing.refresh_from_db()
        self.assertIsNone(missing.map_geo_points)

        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(sync_missing_plantio_geometry(self.t), 2)
        for p in (missing, empty):
            p.refresh_from_db()
            self.assertEqual(p.map_geo_points, POINTS)
            self.assertEqual(p.map_centro_id, CENTER)
            self.assertEqual(p.area_planejamento_plantio, Decimal("78.45"))
            self.assertEqual(p.area_colheita, Decimal("76.25"))
            self.assertEqual(p.area_parcial, Decimal("12.30"))
        existing.refresh_from_db()
        self.assertEqual(existing.map_geo_points, [{"lat": 1, "lng": 1}])
        for p in (protected, inactive, closed, discontinued, disabled, unrelated):
            p.refresh_from_db()
            self.assertIsNone(p.map_geo_points)

        self.t.map_geo_points = [{"latitude": "-11", "longitude": "-49"}]
        self.assertEqual(sync_missing_plantio_geometry(self.t), 0)
        missing.refresh_from_db()
        self.assertEqual(missing.map_geo_points, POINTS)
