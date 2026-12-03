"""Geometria do Planner: WGS84, formato legado e áreas geodésicas."""
from math import isfinite
from pyproj import Geod
from shapely.geometry import Polygon, LineString
from shapely.ops import split
from shapely.geometry.polygon import orient
from rest_framework.exceptions import ValidationError

GEOD = Geod(ellps="WGS84")
TOLERANCE_M2 = 1.0


def coordinates(points):
    if not isinstance(points, list) or len(points) > 20000:
        raise ValidationError("Lista de coordenadas inválida.")
    result = []
    for p in points:
        try:
            if not isinstance(p, dict):
                raise ValueError()
            lat = float(p.get("latitude", p.get("lat")))
            lng = float(p.get("longitude", p.get("lng")))
            if not (isfinite(lat) and isfinite(lng) and -90 <= lat <= 90 and -180 <= lng <= 180):
                raise ValueError()
        except (ValueError, TypeError, OverflowError):
            raise ValidationError("Coordenada inválida.")
        result.append((lng, lat))
    return result


def polygon(points):
    coords = coordinates(points)
    if len(coords) > 1 and coords[0] == coords[-1]:
        coords.pop()
    if len(set(coords)) < 3 or len(set(coords)) != len(coords):
        raise ValidationError("O polígono deve ter pelo menos três vértices distintos e não repetidos.")
    shape = Polygon(coords)
    if not shape.is_valid or shape.is_empty or area_m2(shape) <= TOLERANCE_M2:
        raise ValidationError("Polígono inválido ou com área insuficiente.")
    return shape


def area_m2(shape):
    if shape.is_empty:
        return 0.0
    if shape.geom_type == "Polygon":
        return abs(GEOD.geometry_area_perimeter(orient(shape, sign=1.0))[0])
    if hasattr(shape, "geoms"):
        return sum(area_m2(part) for part in shape.geoms)
    return 0.0


def serialize(shape):
    if shape.geom_type != "Polygon" or shape.interiors:
        raise ValidationError("O formato atual suporta um contorno simples, sem ilhas ou buracos.")
    center = shape.centroid
    if not shape.covers(center):
        center = shape.representative_point()
    return {
        "map_geo_points": [
            {"latitude": str(lat), "longitude": str(lng)}
            for lng, lat in list(shape.exterior.coords)[:-1]
        ],
        "map_centro_id": {"lat": center.y, "lng": center.x},
        "area_ha": round(area_m2(shape) / 10000, 2),
    }


def split_polygon(shape, points):
    coords = coordinates(points)
    if len(set(coords)) < 2:
        raise ValidationError("Desenhe uma linha de corte com pelo menos dois pontos.")
    line = LineString(coords)
    if not line.is_simple or not line.is_valid:
        raise ValidationError("Linha de corte inválida.")
    if shape.covers(line.boundary):
        raise ValidationError("A linha deve atravessar o contorno do talhão.")
    parts = list(split(shape, line).geoms)
    if len(parts) < 2:
        raise ValidationError("A linha não dividiu o talhão.")
    if any(not p.is_valid or area_m2(p) <= TOLERANCE_M2 or p.interiors for p in parts):
        raise ValidationError("O corte gerou uma geometria inválida.")
    # Stable order for preview/confirmation.
    return sorted(parts, key=lambda p: (p.centroid.x, p.centroid.y))
