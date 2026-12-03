from decimal import Decimal
from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError
from shapely.geometry import Polygon
from .services import allocation, nonnegative_area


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
