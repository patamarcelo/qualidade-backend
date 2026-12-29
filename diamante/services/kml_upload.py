"""Shared, read-only KML upload parsing for Planner and farm setup."""
from pathlib import Path
from xml.etree.ElementTree import ParseError
from defusedxml.common import DefusedXmlException
from rest_framework.exceptions import ValidationError

from ..planner.geometry import polygon, serialize
from .talhao_kml import read_kml_candidates, polygon_geometry


def fail(message):
    raise ValidationError({"detail": message})


def parse_kml_uploads(files, *, max_rows=1000, max_vertices=100000):
    if not 1 <= len(files) <= 50 or sum(f.size for f in files) > 30 * 1024 * 1024:
        fail("Envie até 50 KMLs e no máximo 30 MB por lote.")
    polygons, errors, vertices = [], [], 0
    for file in files:
        filename = Path(file.name).name
        if not filename.lower().endswith(".kml") or file.size > 10 * 1024 * 1024:
            errors.append(f"{filename}: envie KML de até 10 MB.")
            continue
        try:
            candidates = read_kml_candidates(file.read())
        except (ValueError, ParseError, DefusedXmlException):
            errors.append(f"{filename}: arquivo inválido ou sem polígonos.")
            continue
        for i, candidate in enumerate(candidates, 1):
            if len(polygons) >= max_rows:
                fail("Limite de polígonos excedido. Divida a importação.")
            label = candidate[0] or (Path(filename).stem if len(candidates) == 1 else "")
            row = {"name": label, "source": filename, "index": i}
            try:
                points, _ = polygon_geometry(candidate)
                vertices += len(points)
                if vertices > max_vertices:
                    fail("Limite de vértices excedido. Divida a importação.")
                geo = serialize(polygon(points))
                row.update(points=geo["map_geo_points"], area=geo["area_ha"], center=geo["map_centro_id"])
            except (ValueError, ValidationError) as exc:
                row["error"] = str(exc.detail[0] if isinstance(exc, ValidationError) and isinstance(exc.detail, list) else exc)
            polygons.append(row)
            if vertices > max_vertices:
                fail("Limite de vértices excedido. Divida a importação.")
    return {"polygons": polygons, "errors": errors}
