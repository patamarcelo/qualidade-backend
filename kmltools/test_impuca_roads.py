"""Regression tests for opt-in interior exclusion corridors (no database required)."""
import unittest
from xml.etree import ElementTree as ET

from pyproj import Transformer
from shapely.geometry import Polygon, box
from shapely.ops import transform

from kmltools.services import merge_no_flood, merge_no_flood_not_union


NS = {"k": "http://www.opengis.net/kml/2.2"}
TO_LL = Transformer.from_crs(32722, 4326, always_xy=True).transform
TO_UTM = Transformer.from_crs(4326, 32722, always_xy=True).transform


def rectangle(x1, y1, x2, y2):
    return box(700000 + x1, 8700000 + y1, 700000 + x2, 8700000 + y2)


def coords(ring):
    return [
        {"longitude": x, "latitude": y}
        for x, y in map(lambda point: TO_LL(*point), ring.coords)
    ]


def parcela(poly, name="Area"):
    return {
        "talhao": name,
        "coords": coords(poly.exterior),
        "inner_rings": [coords(ring) for ring in poly.interiors],
    }


def output_polys(kml):
    root = ET.fromstring(kml)
    result = []
    for poly in root.findall(".//k:Polygon", NS):
        def ring(boundary):
            content = boundary.find("k:LinearRing/k:coordinates", NS).text
            return [tuple(map(float, token.split(",")[:2])) for token in content.split()]
        outer = ring(poly.find("k:outerBoundaryIs", NS))
        holes = [ring(inner) for inner in poly.findall("k:innerBoundaryIs", NS)]
        geometry = transform(TO_UTM, Polygon(outer, holes))
        result.append(geometry)
    return result


class ImpucaRoadTests(unittest.TestCase):
    def test_nested_polygons_opt_in_and_off_for_both_merge_modes(self):
        outer = rectangle(0, 0, 1000, 1000)
        holes = [rectangle(100, 100, 200, 200), rectangle(700, 700, 900, 900)]
        inputs = [parcela(p) for p in [*holes, outer]]
        for merge in (merge_no_flood, merge_no_flood_not_union):
            with self.subTest(merge=merge.__name__):
                old_kml, old_metrics, *_ = merge(inputs, return_metrics=True)
                off_kml, off_metrics, *_ = merge(
                    inputs, generate_impuca_roads=False, return_metrics=True
                )
                self.assertEqual((old_kml, old_metrics), (off_kml, off_metrics))
                self.assertAlmostEqual(old_metrics["output_area_m2"], outer.area, delta=0.1)
                kml, metrics, *_ = merge(
                    inputs, generate_impuca_roads=True, return_metrics=True
                )
                [result] = output_polys(kml)
                self.assertTrue(result.is_valid)
                self.assertEqual(len(result.interiors), 0)
                self.assertEqual(metrics["impuca_polygons_detected"], 2)
                self.assertEqual(metrics["impuca_corridors_created"], 2)
                self.assertAlmostEqual(metrics["impuca_area_removed_m2"], 50000, delta=0.1)
                self.assertAlmostEqual(metrics["impuca_corridor_area_removed_m2"], 100, delta=0.5)
                self.assertAlmostEqual(result.area, 949900, delta=0.5)
                for hole in holes:
                    self.assertLess(result.intersection(hole).area, 0.01)

    def test_explicit_kml_inner_ring_is_opened(self):
        outer = rectangle(0, 0, 1000, 1000)
        hole = rectangle(100, 100, 200, 200)
        original = Polygon(outer.exterior, [hole.exterior])
        kml, metrics = merge_no_flood(
            [parcela(original)], generate_impuca_roads=True, return_metrics=True
        )
        [result] = output_polys(kml)
        self.assertTrue(result.is_valid)
        self.assertEqual(len(result.interiors), 0)
        self.assertEqual(metrics["impuca_corridors_created"], 1)
        self.assertLess(result.intersection(hole).area, 0.01)
        self.assertAlmostEqual(result.area, original.area - 50, delta=0.5)

    def test_equal_touching_overlap_are_not_impucas(self):
        outer = rectangle(0, 0, 1000, 1000)
        touching_inside = rectangle(0, 100, 100, 200)
        overlap = rectangle(900, 100, 1100, 200)
        inputs = [parcela(p) for p in [outer, outer, touching_inside, overlap]]
        kml, metrics = merge_no_flood(
            inputs, generate_impuca_roads=True, return_metrics=True
        )
        [result] = output_polys(kml)
        self.assertTrue(result.is_valid)
        self.assertEqual(metrics["impuca_polygons_detected"], 0)
        self.assertEqual(metrics["impuca_corridors_created"], 0)
        _, off_metrics = merge_no_flood(inputs, return_metrics=True)
        self.assertAlmostEqual(result.area, off_metrics["output_area_m2"], delta=0.1)

    def test_distant_areas_are_kept_in_normal_merge(self):
        outer = rectangle(0, 0, 1000, 1000)
        hole = rectangle(100, 100, 200, 200)
        distant = rectangle(5000, 5000, 5100, 5100)
        kml, metrics = merge_no_flood(
            [parcela(p) for p in [outer, hole, distant]],
            tol_m=20, generate_impuca_roads=True, return_metrics=True
        )
        results = output_polys(kml)
        self.assertEqual(len(results), 2)
        self.assertTrue(all(p.is_valid and not p.interiors for p in results))
        self.assertAlmostEqual(sum(p.intersection(distant).area for p in results),
                               distant.area, delta=0.5)
        self.assertEqual(metrics["impuca_corridors_created"], 1)


if __name__ == "__main__":
    unittest.main()
