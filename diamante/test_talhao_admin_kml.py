from io import BytesIO
from types import SimpleNamespace
from xml.etree import ElementTree as ET
from decimal import Decimal

from django.test import SimpleTestCase
from openpyxl import load_workbook
from shapely.geometry import Polygon, Point

from .services.talhao_kml import read_kml_candidates, select_kml_polygon, polygon_geometry
from .services.talhao_export import export_talhoes_excel, export_talhoes_kml


def kml(*names):
    return ('<kml xmlns="http://www.opengis.net/kml/2.2"><Document>' +
            ''.join(f'<Placemark><name>{name}</name><Polygon><outerBoundaryIs>'
                    '<LinearRing><coordinates>0,0 4,0 4,4 3,4 3,1 1,1 1,4 0,4 0,0</coordinates>'
                    '</LinearRing></outerBoundaryIs></Polygon></Placemark>' for name in names) +
            '</Document></kml>').encode()


class TalhaoKMLTests(SimpleTestCase):
    def test_select_by_id_independent_of_order(self):
        candidates = read_kml_candidates(kml("L06", "L05"))
        self.assertEqual(select_kml_polygon(candidates, "L05", "50L05")[0], "L05")
        self.assertEqual(select_kml_polygon(candidates, "L06", "50L06")[0], "L06")
        self.assertEqual(select_kml_polygon(read_kml_candidates(kml("50L05", "L06")), "L05", "50L05")[0], "50L05")

    def test_ambiguous_requires_explicit_selection(self):
        candidates = read_kml_candidates(kml("L05", "L05"))
        with self.assertRaises(ValueError):
            select_kml_polygon(candidates, "L05", "50L05")
        self.assertIs(select_kml_polygon(candidates, "L05", "50L05", "1"), candidates[1])
        with self.assertRaises(ValueError):
            select_kml_polygon(candidates, "L05", "50L05", "-1")

    def test_label_inside_concave_polygon(self):
        points, center = polygon_geometry(read_kml_candidates(kml("L05"))[0])
        self.assertEqual(len(points), 8)
        shape = Polygon([(float(p["longitude"]), float(p["latitude"])) for p in points])
        self.assertTrue(shape.covers(Point(center["lng"], center["lat"])))

    def test_export_preserves_points_and_label(self):
        points, center = polygon_geometry(read_kml_candidates(kml("L05"))[0])
        obj = SimpleNamespace(pk=1, id_talhao="L05", id_unico="50L05", fazenda="Ouro Branco",
                              fazenda_id=50, area_total=Decimal("353.60"), modulo="L",
                              draw_default=True, map_geo_points=points, map_centro_id=center,
                              criados=None, modificado=None)
        workbook = load_workbook(BytesIO(export_talhoes_excel([obj])), read_only=True)
        self.assertEqual(list(workbook["Talhões"].values)[1][5], 353.6)
        self.assertEqual(len(list(workbook["Coordenadas"].values)), len(points) + 1)
        workbook.close()
        ns = {"k": "http://www.opengis.net/kml/2.2"}
        content = export_talhoes_kml([obj])
        self.assertIn(b'<kml xmlns="http://www.opengis.net/kml/2.2">', content)
        self.assertNotIn(b"ns0:", content)
        root = ET.fromstring(content)
        self.assertEqual(len(root.findall(".//k:Polygon", ns)), 1)
        self.assertEqual(len(root.findall(".//k:Point", ns)), 1)
        obj.map_geo_points = []
        with self.assertRaises(ValueError):
            export_talhoes_kml([obj])

    def test_partial_export_skips_invalid_talhoes(self):
        points, _ = polygon_geometry(read_kml_candidates(kml("L05"))[0])
        invalid = SimpleNamespace(id_talhao="L01", id_unico="50L01", map_geo_points=None)
        valid = SimpleNamespace(id_talhao="L05", id_unico="50L05", fazenda="Ouro Branco", map_geo_points=points)
        content, count, skipped = export_talhoes_kml([invalid, valid], allow_partial=True)
        self.assertEqual(count, 1)
        self.assertEqual(skipped, ["L01 (50L01)"])
        self.assertIn(b'<kml xmlns="http://www.opengis.net/kml/2.2">', content)
        self.assertNotIn(b"ns0:", content)
        ns = {"k": "http://www.opengis.net/kml/2.2"}
        root = ET.fromstring(content)
        self.assertEqual(len(root.findall(".//k:Polygon", ns)), 1)
        self.assertIn("L01 (50L01)", root.find("k:Document/k:description", ns).text)

    def test_partial_export_rejects_when_all_invalid(self):
        invalid = SimpleNamespace(id_talhao="L01", id_unico="50L01", map_geo_points=[])
        with self.assertRaisesMessage(ValueError, "Nenhum talhão selecionado possui contorno válido"):
            export_talhoes_kml([invalid], allow_partial=True)
