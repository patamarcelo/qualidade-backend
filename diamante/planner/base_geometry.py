"""Diagnóstico e edição isolada dos contornos oficiais do mapa base."""
from itertools import combinations
from django.db import transaction
from django.db.models import Q
from rest_framework.exceptions import ValidationError
from shapely.geometry import mapping
from shapely.ops import unary_union
from ..models import Projeto, Talhao, Plantio
from .geometry import polygon, serialize, area_m2, TOLERANCE_M2
from .services import get_active, read_talhao


def base_rows(projeto):
    return Talhao.objects.filter(fazenda=projeto, ativo=True, draw_default=True,
                                 talhao_origem__isnull=True).order_by("id_talhao")


def describe(row):
    return {"id": row.pk, "nome": row.id_talhao}


def valid_shapes(rows):
    valid, invalid = [], []
    for row in rows:
        try:
            valid.append((row, polygon(row.map_geo_points)))
        except ValidationError:
            invalid.append(describe(row))
    return valid, invalid


def intersection_conflict(first, shape, second, other):
    if not shape.intersects(other):
        return None
    intersection = shape.intersection(other)
    area = area_m2(intersection)
    if area <= TOLERANCE_M2:
        return None
    return {"talhoes": [describe(first), describe(second)],
            "area_m2": round(area, 3), "geometria": mapping(intersection)}


def diagnose(projeto_id):
    projeto = get_active(Projeto, projeto_id, "projeto_id")
    valid, invalid = valid_shapes(base_rows(projeto))
    conflicts = [conflict for (first, shape), (second, other) in combinations(valid, 2)
                 if (conflict := intersection_conflict(first, shape, second, other))]
    conflicts.sort(key=lambda item: item["area_m2"], reverse=True)
    return {"conflitos": conflicts, "invalidos": invalid, "tolerancia_m2": TOLERANCE_M2}


def get_base(pk):
    try:
        return Talhao.objects.get(pk=pk, ativo=True, draw_default=True,
                                  talhao_origem__isnull=True, fazenda__ativo=True)
    except Talhao.DoesNotExist:
        raise ValidationError("Talhão base ativo não encontrado.")


def evaluate(row, data, neighbors):
    if data.get("modificado") != row.modificado.isoformat():
        raise ValidationError("O talhão foi alterado. Recarregue os dados.")
    shape = polygon(data.get("map_geo_points"))
    original = polygon(row.map_geo_points)
    valid, invalid = valid_shapes(neighbors)
    if data.get("recortar"):
        overlapping = [other for _, other in valid
                       if area_m2(shape.intersection(other)) > TOLERANCE_M2]
        if overlapping:
            shape = shape.difference(unary_union(overlapping))
        if shape.is_empty or not shape.is_valid or area_m2(shape) <= TOLERANCE_M2:
            raise ValidationError("O recorte eliminaria o talhão ou geraria uma geometria inválida.")
    geo = serialize(shape)  # Reject holes and disconnected pieces; never discard them.
    conflicts = [conflict for other_row, other in valid
                 if (conflict := intersection_conflict(row, shape, other_row, other))]
    return {"geometria": geo, "area_anterior_m2": round(area_m2(original), 3),
            "area_nova_m2": round(area_m2(shape), 3), "conflitos": conflicts, "invalidos": invalid}


def preview(pk, data):
    row = get_base(pk)
    return evaluate(row, data, base_rows(row.fazenda_id).exclude(pk=pk))


@transaction.atomic
def save(pk, data):
    row = get_base(pk)
    Projeto.objects.select_for_update().get(pk=row.fazenda_id)
    row = base_rows(row.fazenda_id).select_for_update().get(pk=pk)
    # Lock in the same project scope as Planner plantio creation and editing.
    neighbors = list(base_rows(row.fazenda_id).exclude(pk=pk).select_for_update())
    result = evaluate(row, {**data, "recortar": False}, neighbors)
    if result["conflitos"]:
        names = ", ".join(c["talhoes"][1]["nome"] for c in result["conflitos"])
        raise ValidationError("Área sobreposta aos talhões base: " + names + ". Corrija antes de salvar.")
    # Legacy plantios without an independent geometry may fall back to this base.
    # Do not silently change their effective historical contour.
    if Plantio.objects.filter(talhao_id=pk).filter(
        Q(map_geo_points__isnull=True) | Q(map_geo_points=[]) | Q(map_geo_points=None) | Q(map_geo_points={})
    ).exists():
        raise ValidationError("Há plantios sem geometria própria vinculados a este talhão. Regularize os contornos desses plantios antes de alterar o mapa base.")
    geo = result["geometria"]
    row.map_geo_points = geo["map_geo_points"]
    row.map_centro_id = geo["map_centro_id"]
    row.save(update_fields=["map_geo_points", "map_centro_id", "modificado"])
    return read_talhao(row)
