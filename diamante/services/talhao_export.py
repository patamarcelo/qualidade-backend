"""Export Talhao records, preserving geometry separately from the cadastral sheet."""
import json
from io import BytesIO
from xml.etree import ElementTree as ET
from types import SimpleNamespace
from shapely.geometry import Polygon
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell

from .farm_polygon_kml import export_farm_polygons_kml


def _append(sheet, values):
    cells = []
    for value in values:
        cell = WriteOnlyCell(sheet, value=value)
        if isinstance(value, str):
            cell.data_type = "s"  # Do not interpret user-entered text as formulas.
        cells.append(cell)
    sheet.append(cells)


def export_talhoes_excel(talhoes):
    workbook = Workbook(write_only=True)
    main = workbook.create_sheet("Talhões")
    points = workbook.create_sheet("Coordenadas")
    raw = workbook.create_sheet("Geometria JSON")
    main.freeze_panes = "A2"
    points.freeze_panes = "A2"
    _append(main, ["ID", "ID Talhão", "ID Único", "Fazenda", "ID Projeto", "Área Total (ha)",
                   "Módulo", "Exibir no mapa base", "Centro (JSON)", "Vértices", "Criação", "Atualização"])
    _append(points, ["ID Único", "Vértice", "Latitude", "Longitude"])
    _append(raw, ["ID Único", "Parte", "map_geo_points (JSON)"])
    for talhao in talhoes:
        geometry = talhao.map_geo_points
        center = json.dumps(talhao.map_centro_id, ensure_ascii=False)
        _append(main, [talhao.pk, talhao.id_talhao, talhao.id_unico, str(talhao.fazenda),
                       talhao.fazenda_id, talhao.area_total, talhao.modulo, talhao.draw_default,
                       center, len(geometry) if isinstance(geometry, list) else 0,
                       talhao.criados.isoformat() if talhao.criados else None,
                       talhao.modificado.isoformat() if talhao.modificado else None])
        if isinstance(geometry, list):
            for index, point in enumerate(geometry, 1):
                if isinstance(point, dict):
                    lat = point.get("latitude", point.get("lat"))
                    lng = point.get("longitude", point.get("lng", point.get("lon")))
                    try:
                        lat, lng = float(lat), float(lng)
                        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                            raise ValueError
                    except (TypeError, ValueError, OverflowError):
                        lat, lng = None, None
                    _append(points, [talhao.id_unico, index, lat, lng])
        # Excel limits cells to 32,767 characters. Preserve all original coordinates
        # and their original JSON representation in ordered, lossless chunks.
        serialized = json.dumps(geometry, ensure_ascii=False, separators=(",", ":"))
        for index, offset in enumerate(range(0, len(serialized), 30000), 1):
            _append(raw, [talhao.id_unico, index, serialized[offset:offset + 30000]])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def export_talhoes_kml(talhoes, *, allow_partial=False):
    geometries = []
    skipped = []
    for talhao in talhoes:
        name = f"{talhao.id_talhao} ({talhao.id_unico})"
        geometry = talhao.map_geo_points
        try:
            if not isinstance(geometry, list):
                raise ValueError
            coords = [(float(p.get("longitude", p.get("lng", p.get("lon")))),
                       float(p.get("latitude", p.get("lat")))) for p in geometry]
            if len(set(coords)) < 3 or any(not (-180 <= x <= 180 and -90 <= y <= 90) for x, y in coords):
                raise ValueError
            shape = Polygon(coords)
            if not shape.is_valid or shape.area <= 0:
                raise ValueError
        except (TypeError, ValueError, AttributeError, OverflowError):
            if not allow_partial:
                raise ValueError(f"Talhão {name}: contorno ausente ou inválido.") from None
            skipped.append(name)
            continue
        geometries.append(SimpleNamespace(
            name=talhao.id_talhao, farm_name=str(talhao.fazenda),
            points=geometry, is_closed=True,
        ))
    if not geometries:
        details = f" ({', '.join(skipped)})" if skipped else ""
        raise ValueError(f"Nenhum talhão selecionado possui contorno válido{details}.")
    content = export_farm_polygons_kml(geometries)
    if not allow_partial:
        return content
    if skipped:
        # The download does not render Django messages immediately. Also record
        # omitted records in the KML Document description for auditing.
        namespace = "http://www.opengis.net/kml/2.2"
        root = ET.fromstring(content)
        document = root.find(f"{{{namespace}}}Document")
        description = ET.Element(f"{{{namespace}}}description")
        description.text = (
            f"Exportados: {len(geometries)}. Ignorados: {len(skipped)}. "
            f"Contorno ausente ou inválido: {', '.join(skipped)}."
        )
        document.insert(1, description)
        content = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return content, len(geometries), skipped
