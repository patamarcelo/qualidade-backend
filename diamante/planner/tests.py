from decimal import Decimal
from unittest.mock import patch, MagicMock
from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError
from shapely.geometry import Polygon
from .services import allocation, nonnegative_area, create_plantio


class PlannerAllocationTests(SimpleTestCase):
    def test_preserves_official_total(self):
        shapes = [Polygon([(0, 0), (.01, 0), (.01, .01), (0, .01)]),
                  Polygon([(.01, 0), (.02, 0), (.02, .01), (.01, .01)])]
        result = allocation(Decimal("48.38"), shapes)
        self.assertEqual(sum(result), Decimal("48.38"))
        self.assertEqual(result, [Decimal("24.19"), Decimal("24.19")])
        self.assertEqual(sum(allocation(Decimal("50.01"), shapes)), Decimal("50.01"))

    def test_invalid_planting_area(self):
        for value in (None, "-1", "NaN", "0.001"):
            with self.assertRaises(ValidationError):
                nonnegative_area(value)
        self.assertEqual(nonnegative_area("0"), Decimal("0.00"))


    def test_manual_area_validation(self):
        from .services import manual_area
        self.assertEqual(manual_area("48.37"), Decimal("48.37"))
        for value in (None, "", "0", "-1", "NaN", "1.001", "10000"):
            with self.assertRaises(ValidationError):
                manual_area(value, maximum=Decimal("9999.99"))

    @patch("diamante.planner.services.validate_edited_geometry")
    @patch("diamante.planner.services.Projeto")
    @patch("diamante.planner.services.Plantio")
    def test_edit_plantio_uses_manual_area(self, model, projeto, validate):
        from .services import edit_geometry
        p = MagicMock()
        p.area_parcial = Decimal("10")
        p.inicializado_plantio = False
        p.finalizado_plantio = False
        model.objects.select_related.return_value.get.return_value = p
        model.objects.select_for_update.return_value.select_related.return_value.get.return_value = p
        validate.return_value = {"map_geo_points": [], "map_centro_id": {}, "area_ha": 52}
        with patch("diamante.planner.services.read_plantio"):
            edit_geometry.__wrapped__(1, {"area_mode": "planned", "area_ha": "48.37"})
            self.assertEqual(p.area_planejamento_plantio, Decimal("48.37"))
            self.assertEqual(p.area_colheita, Decimal("48.37"))
            p.inicializado_plantio = True
            edit_geometry.__wrapped__(1, {"area_mode": "planted", "area_ha": "45.25"})
            self.assertEqual(p.area_colheita, Decimal("45.25"))
            self.assertEqual(p.area_planejamento_plantio, Decimal("48.37"))
            with self.assertRaises(ValidationError):
                edit_geometry.__wrapped__(1, {"area_mode": "planted", "area_ha": "9.99"})

    @patch("diamante.planner.services.Plantio")
    def test_create_populates_both_area_fields(self, model):
        model.objects.filter.return_value.exists.return_value = False
        shape = Polygon([(0, 0), (.01, 0), (.01, .01), (0, .01)])
        for protected in (False, True):
            create_plantio(MagicMock(), MagicMock(), MagicMock(), MagicMock(),
                           MagicMock(), shape, area="48.38", protected=protected)
            fields = model.call_args.kwargs
            self.assertEqual(fields["area_planejamento_plantio"], Decimal("48.38"))
            self.assertEqual(fields["area_colheita"], Decimal("48.38"))


class BaseGeometryTests(SimpleTestCase):
    def setUp(self):
        from types import SimpleNamespace
        from datetime import datetime, timezone
        self.a = SimpleNamespace(pk=1, id_talhao="A", modificado=datetime.now(timezone.utc),
                                 map_geo_points=self.points(0, .01))
        self.b = SimpleNamespace(pk=2, id_talhao="B", map_geo_points=self.points(.009, .02))

    @staticmethod
    def points(x1, x2):
        return [{"lat": y, "lng": x} for x, y in [(x1, 0), (x2, 0), (x2, .01), (x1, .01)]]

    def test_intersection_and_touching_boundary(self):
        from .base_geometry import intersection_conflict, polygon
        result = intersection_conflict(self.a, polygon(self.a.map_geo_points),
                                       self.b, polygon(self.b.map_geo_points))
        self.assertGreater(result["area_m2"], 1)
        self.assertEqual(result["geometria"]["type"], "Polygon")
        self.assertIsNone(intersection_conflict(self.a, polygon(self.a.map_geo_points),
                                               self.b, polygon(self.points(.01, .02))))

    def test_preview_trim_does_not_modify_original(self):
        from .base_geometry import evaluate
        result = evaluate(self.a, {"modificado": self.a.modificado.isoformat(),
                                   "map_geo_points": self.a.map_geo_points, "recortar": True}, [self.b])
        self.assertEqual(result["conflitos"], [])
        self.assertLess(result["area_nova_m2"], result["area_anterior_m2"])
        self.assertEqual(self.a.map_geo_points, self.points(0, .01))

    def test_preview_accepts_valid_replacement_for_missing_or_invalid_original(self):
        from .base_geometry import evaluate
        for old in (None, [], [{"lat": 0, "lng": 0}]):
            self.a.map_geo_points = old
            result = evaluate(self.a, {"modificado": self.a.modificado.isoformat(),
                "map_geo_points": self.points(0, .008)}, [self.b])
            self.assertIsNone(result["area_anterior_m2"])
            self.assertGreater(result["area_nova_m2"], 0)
            self.assertEqual(result["conflitos"], [])
            self.assertEqual(self.a.map_geo_points, old)

    def test_stale_geometry_rejected(self):
        from .base_geometry import evaluate
        with self.assertRaises(ValidationError):
            evaluate(self.a, {"modificado": "stale", "map_geo_points": self.a.map_geo_points}, [])


    @patch("diamante.planner.base_geometry.read_talhao")
    @patch("diamante.planner.base_geometry.evaluate")
    @patch("diamante.planner.base_geometry.base_rows")
    @patch("diamante.planner.base_geometry.Projeto")
    @patch("diamante.planner.base_geometry.get_base")
    def test_base_save_only_updates_base_geometry(self, get_base, projeto, base_rows,
                                                  evaluate, read_talhao):
        from .base_geometry import save
        row = MagicMock(pk=1, fazenda_id=50)
        row.area_total = Decimal("48.38")
        get_base.return_value = row
        qs = base_rows.return_value
        qs.select_for_update.return_value.get.return_value = row
        qs.exclude.return_value.select_for_update.return_value = []
        points = self.points(0, .009)
        center = {"lat": .005, "lng": .0045}
        evaluate.return_value = {"conflitos": [],
                                 "geometria": {"map_geo_points": points, "map_centro_id": center}}
        with patch("diamante.models.Plantio.objects") as plantios:
            result = save.__wrapped__(1, {"map_geo_points": points})
            self.assertEqual(plantios.mock_calls, [])
        row.save.assert_called_once_with(update_fields=["map_geo_points", "map_centro_id", "modificado"])
        self.assertEqual(row.area_total, Decimal("48.38"))
        self.assertEqual(row.map_geo_points, points)
        self.assertEqual(row.map_centro_id, center)
        self.assertEqual(result, read_talhao.return_value)

        row.save.reset_mock()
        with patch("diamante.models.Plantio.objects") as plantios:
            save.__wrapped__(1, {"map_geo_points": points, "area_ha": "47.15"})
            self.assertEqual(plantios.mock_calls, [])
        self.assertEqual(row.area_total, Decimal("47.15"))
        row.save.assert_called_once_with(update_fields=["map_geo_points", "map_centro_id", "modificado", "area_total"])


class PlannerWithoutGeometryTests(SimpleTestCase):
    @patch("diamante.planner.services.Plantio")
    def test_create_without_geometry_uses_registered_area(self, model):
        model.objects.filter.return_value.exists.return_value = False
        talhao = MagicMock(area_total=Decimal("155.00"))
        create_plantio(MagicMock(), MagicMock(), MagicMock(), talhao, None, None)
        fields = model.call_args.kwargs
        self.assertEqual(fields["area_planejamento_plantio"], Decimal("155.00"))
        self.assertEqual(fields["area_colheita"], Decimal("155.00"))
        self.assertIsNone(fields["map_geo_points"])
        self.assertIsNone(fields["map_centro_id"])

    @patch("diamante.planner.services.Plantio")
    def test_duplicate_without_geometry_is_rejected(self, model):
        model.objects.filter.return_value.exists.return_value = True
        with self.assertRaises(ValidationError):
            create_plantio(MagicMock(), MagicMock(), MagicMock(), MagicMock(), None, None)
        model.assert_not_called()

    def test_overlap_checks_known_contours_and_skips_missing_only_for_creation(self):
        from types import SimpleNamespace
        from .services import check_overlap
        shape = Polygon([(0, 0), (.01, 0), (.01, .01), (0, .01)])
        missing = SimpleNamespace(pk=1, map_geo_points=None,
                                  talhao=SimpleNamespace(id_talhao="LT01", map_geo_points=None))
        known = SimpleNamespace(pk=2, map_geo_points=BaseGeometryTests.points(0, .01),
                                talhao=SimpleNamespace(id_talhao="LT02"))
        check_overlap(shape, [missing], allow_missing=True)
        with self.assertRaises(ValidationError):
            check_overlap(shape, [missing])
        with self.assertRaises(ValidationError):
            check_overlap(shape, [missing, known], allow_missing=True)

    def test_original_plantio_can_display_base_geometry_when_received(self):
        from types import SimpleNamespace
        from .services import plantio_geometry
        t = SimpleNamespace(draw_default=True, talhao_origem_id=None,
                            map_geo_points=None, map_centro_id=None)
        p = SimpleNamespace(talhao=t, farmbox_update_geometry=True,
                            map_geo_points=None, map_centro_id=None)
        self.assertEqual(plantio_geometry(p), (None, None))
        t.map_geo_points = BaseGeometryTests.points(0, .01)
        t.map_centro_id = {"lat": .005, "lng": .005}
        self.assertEqual(plantio_geometry(p), (t.map_geo_points, t.map_centro_id))
        p.farmbox_update_geometry = False
        self.assertEqual(plantio_geometry(p), (None, None))

    @patch("diamante.planner.services.read_plantio")
    @patch("diamante.planner.services.create_plantio")
    @patch("diamante.planner.services.existing_for_base", return_value=False)
    @patch("diamante.planner.services.get_active")
    @patch("diamante.planner.services.active_plantios")
    @patch("diamante.planner.services.context")
    def test_batch_of_six_unmapped_base_plots(self, context, active, get_active,
                                               occupied, create, read):
        from types import SimpleNamespace
        from .services import create_batch
        projeto = SimpleNamespace(pk=3)
        context.return_value = (projeto, object(), object())
        active.return_value.select_related.return_value = []
        areas = [80, 155, 90, 50, 94, 86]
        get_active.side_effect = [
            SimpleNamespace(pk=i, fazenda_id=3, draw_default=True, talhao_origem_id=None,
                            map_geo_points=None, area_total=Decimal(area))
            for i, area in enumerate(areas, 1)
        ]
        read.side_effect = lambda plantio: {"id": plantio.pk}
        create.side_effect = lambda *args, **kwargs: SimpleNamespace(pk=args[3].pk)
        result = create_batch.__wrapped__({"plantios": [
            {"talhao_id": i} for i in range(1, 7)
        ]})
        self.assertEqual(len(result), 6)
        self.assertEqual(sum(call.args[6] for call in create.call_args_list), Decimal("555"))
        self.assertTrue(all(call.args[5] is None for call in create.call_args_list))


class PlannerKmlTests(SimpleTestCase):
    def test_upload_requires_permission_and_returns_named_candidates(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from rest_framework.test import APIRequestFactory, force_authenticate
        from .views import import_kml
        factory = APIRequestFactory()
        def request(user):
            def mark(name, x):
                return f"<Placemark><name>{name}</name><Polygon><outerBoundaryIs><LinearRing><coordinates>{x},0 {x+.01},0 {x+.01},.01 {x},.01 {x},0</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark>"
            file = SimpleUploadedFile("map.kml", ("<kml>"+mark("A01",0)+mark("C01",.02)+"</kml>").encode())
            req = factory.post("/", {"files":[file], "kind":"base"}, format="multipart")
            force_authenticate(req, user=user)
            return req
        user = MagicMock()
        user.has_perms.return_value = False
        self.assertEqual(import_kml(request(user)).status_code, 403)
        user.has_perms.return_value = True
        response = import_kml(request(user))
        self.assertEqual(response.status_code, 200)
        self.assertEqual([p["name"] for p in response.data["polygons"]], ["A01", "C01"])
        self.assertTrue(all(p["area"] > 0 for p in response.data["polygons"]))
