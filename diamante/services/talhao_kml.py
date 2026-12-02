"""KML selection and label placement for the single-contour Talhao model."""
from defusedxml import ElementTree as SafeET
from shapely.geometry import Polygon

from ..utils_new.utils_kml import _parse_coordinates_text


def read_kml_candidates(content):
    root = SafeET.fromstring(content)
    namespace = root.tag.partition("}")[0] + "}" if root.tag.startswith("{") else ""
    if root.tag != f"{namespace}kml":
        raise ValueError("O arquivo deve ser um KML.")
    parents = {child: parent for parent in root.iter() for child in parent}
    candidates = []
    for polygon in root.iter(f"{namespace}Polygon"):
        parent = parents.get(polygon)
        while parent is not None and parent.tag != f"{namespace}Placemark":
            parent = parents.get(parent)
        name = (parent.findtext(f"{namespace}name") or "").strip() if parent is not None else ""
        candidates.append((name, polygon, namespace))
    if not candidates:
        raise ValueError("O KML não contém polígonos.")
    return candidates


def select_kml_polygon(candidates, id_talhao, id_unico, selection=None):
    if selection not in (None, ""):
        try:
            index = int(selection)
        except (TypeError, ValueError):
            raise ValueError("Seleção de polígono inválida.") from None
        if not 0 <= index < len(candidates):
            raise ValueError("Seleção de polígono inválida.")
        return candidates[index]
    if len(candidates) == 1:
        return candidates[0]
    ids = {str(value).strip().casefold() for value in (id_talhao, id_unico) if value}
    matches = [candidate for candidate in candidates if candidate[0].casefold() in ids]
    if len(matches) == 1:
        return matches[0]
    names = ", ".join(name or f"Polígono {i + 1}" for i, (name, _, _) in enumerate(candidates))
    raise ValueError(
        f"Não foi possível identificar um único polígono ({names}). "
        "Selecione novamente o arquivo e escolha o polígono correto."
    )


def polygon_geometry(candidate):
    _, polygon, namespace = candidate
    if polygon.find(f"{namespace}innerBoundaryIs") is not None:
        raise ValueError("O formato do Talhão aceita um único contorno, sem furos.")
    ring = polygon.find(
        f"{namespace}outerBoundaryIs/{namespace}LinearRing/{namespace}coordinates"
    )
    points = _parse_coordinates_text(ring.text if ring is not None else None, strict=True)
    if any(not (-90 <= p["lat"] <= 90 and -180 <= p["lng"] <= 180) for p in points):
        raise ValueError("Latitude ou longitude fora do intervalo válido.")
    if points and points[0] == points[-1]:
        points.pop()
    shape = Polygon([(p["lng"], p["lat"]) for p in points]) if len(points) >= 3 else None
    if shape is None or not shape.is_valid or shape.area <= 0:
        raise ValueError("O polígono precisa ter um contorno válido com pelo menos três vértices.")
    center = shape.centroid
    if not shape.covers(center):
        center = shape.representative_point()
    return (
        [{"latitude": str(p["lat"]), "longitude": str(p["lng"])} for p in points],
        {"lat": center.y, "lng": center.x},
    )
