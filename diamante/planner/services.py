"""Regras de escrita isoladas do Planner; não modifica fluxos legados."""
from decimal import Decimal, InvalidOperation
from django.db import transaction
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import ValidationError
from ..models import Projeto, Talhao, Plantio, Safra, Ciclo, Variedade
from .geometry import polygon, serialize, area_m2, split_polygon, TOLERANCE_M2


def get_active(model, pk, label):
    try:
        return model.objects.get(pk=pk, ativo=True)
    except (model.DoesNotExist, ValueError, TypeError, DjangoValidationError):
        raise ValidationError({label: "Registro ativo não encontrado."})


def context(data, lock=False):
    projeto = get_active(Projeto, data.get("projeto_id"), "projeto_id")
    if lock:
        projeto = Projeto.objects.select_for_update().get(pk=projeto.pk)
    return projeto, get_active(Safra, data.get("safra_id"), "safra_id"), get_active(Ciclo, data.get("ciclo_id"), "ciclo_id")


def active_plantios(projeto, safra, ciclo):
    return Plantio.objects.filter(talhao__fazenda=projeto, safra=safra, ciclo=ciclo,
                                  ativo=True, plantio_descontinuado=False, talhao_desativado=False)


def read_talhao(t):
    return {"id": t.pk, "id_talhao": t.id_talhao, "id_unico": t.id_unico,
            "area_total": t.area_total, "draw_default": t.draw_default,
            "talhao_origem_id": t.talhao_origem_id,
            "map_geo_points": t.map_geo_points, "map_centro_id": t.map_centro_id}


def read_plantio(p):
    return {"id": p.pk, "talhao_id": p.talhao_id, "id_talhao": p.talhao.id_talhao,
            "id_unico": p.talhao.id_unico, "talhao_origem_id": p.talhao.talhao_origem_id,
            "variedade_id": p.variedade_id, "cultura_id": p.variedade.cultura_id if p.variedade_id else None,
            "variedade": p.variedade.variedade if p.variedade_id else None,
            "cultura": p.variedade.cultura.cultura if p.variedade_id else None,
            "cor": p.variedade.cultura.map_color if p.variedade_id else None,
            "area_planejamento_plantio": p.area_planejamento_plantio,
            "area_colheita": p.area_colheita, "map_geo_points": p.map_geo_points,
            "map_centro_id": p.map_centro_id, "id_farmbox": p.id_farmbox,
            "farmbox_update_geometry": p.farmbox_update_geometry,
            "inicializado_plantio": p.inicializado_plantio, "finalizado_plantio": p.finalizado_plantio,
            "finalizado_colheita": p.finalizado_colheita, "modificado": p.modificado.isoformat()}


def check_overlap(shape, existing, exclude=None):
    for p in existing:
        if p.pk == exclude:
            continue
        points = p.map_geo_points or p.talhao.map_geo_points
        if not points:
            raise ValidationError(f"Plantio {p.talhao.id_talhao} sem geometria: revise antes de planejar.")
        other = polygon(points)
        if area_m2(shape.intersection(other)) > TOLERANCE_M2:
            raise ValidationError(f"Área sobreposta ao plantio {p.talhao.id_talhao}.")


def planned_area(value, fallback):
    try:
        result = Decimal(str(fallback if value is None else value))
        if not result.is_finite() or result <= 0 or result > Decimal("999999.99"):
            raise InvalidOperation()
        return result.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError("Área planejada inválida.")


def create_plantio(projeto, safra, ciclo, t, variety, shape, area=None, protected=False):
    if Plantio.objects.filter(safra=safra, ciclo=ciclo, talhao=t).exists():
        raise ValidationError(f"Já existe plantio para {t.id_talhao} nesta safra/ciclo.")
    geo = serialize(shape)
    p = Plantio(safra=safra, ciclo=ciclo, talhao=t, variedade=variety,
                area_planejamento_plantio=planned_area(area, geo["area_ha"]),
                area_colheita=Decimal("0.00"), map_geo_points=geo["map_geo_points"],
                map_centro_id=geo["map_centro_id"], farmbox_update_geometry=not protected)
    p.full_clean()
    p.save()
    return p


@transaction.atomic
def create_batch(data):
    projeto, safra, ciclo = context(data, lock=True)
    entries = data.get("plantios")
    if not isinstance(entries, list) or not entries or len(entries) > 500:
        raise ValidationError("Selecione de 1 a 500 talhões.")
    existing = list(active_plantios(projeto, safra, ciclo).select_related("talhao"))
    created = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValidationError("Plantio inválido.")
        t = get_active(Talhao, entry.get("talhao_id"), "talhao_id")
        if t.fazenda_id != projeto.pk:
            raise ValidationError("Talhão pertence a outro projeto.")
        variety = get_active(Variedade, entry.get("variedade_id"), "variedade_id")
        if not variety.cultura.ativo:
            raise ValidationError("Cultura inativa.")
        shape = polygon(t.map_geo_points)
        check_overlap(shape, existing)
        p = create_plantio(projeto, safra, ciclo, t, variety, shape,
                           entry.get("area_planejamento_plantio", t.area_total),
                           protected=bool(t.talhao_origem_id))
        existing.append(p)
        created.append(read_plantio(p))
    return created


def division_parts(data, projeto):
    t = get_active(Talhao, data.get("talhao_id"), "talhao_id")
    if t.fazenda_id != projeto.pk:
        raise ValidationError("Talhão pertence a outro projeto.")
    shape = polygon(t.map_geo_points)
    lines = data.get("linhas")
    if not isinstance(lines, list) or not lines or len(lines) > 20:
        raise ValidationError("Informe de 1 a 20 linhas de corte.")
    parts = [shape]
    for line in lines:
        next_parts = []
        changed = False
        for part in parts:
            try:
                result = split_polygon(part, line)
            except ValidationError:
                next_parts.append(part)
            else:
                next_parts.extend(result)
                changed = True
        if not changed:
            raise ValidationError("Uma linha não produziu nenhum corte válido.")
        parts = next_parts
    parts.sort(key=lambda p: (p.centroid.x, p.centroid.y))
    return t, parts


@transaction.atomic
def confirm_division(data):
    projeto, safra, ciclo = context(data, lock=True)
    origin, parts = division_parts(data, projeto)
    entries = data.get("partes")
    if not isinstance(entries, list) or len(entries) != len(parts):
        raise ValidationError("Informe os dados de todas as subdivisões.")
    existing = list(active_plantios(projeto, safra, ciclo).select_related("talhao"))
    created = []
    used = set()
    for entry, shape in zip(entries, parts):
        if not isinstance(entry, dict):
            raise ValidationError("Subdivisão inválida.")
        name = str(entry.get("id_talhao") or "").strip().upper()
        unique = f"{projeto.id_d}{name}"
        if not name or len(unique) > 10 or not name.isalnum():
            raise ValidationError("Nome de subtalhão inválido (ID único máximo de 10 caracteres).")
        if unique in used or unique == origin.id_unico:
            raise ValidationError("Identificação de subdivisão repetida ou igual à origem.")
        used.add(unique)
        variety = get_active(Variedade, entry.get("variedade_id"), "variedade_id")
        if not variety.cultura.ativo:
            raise ValidationError("Cultura inativa.")
        check_overlap(shape, existing)
        geo = serialize(shape)
        t = Talhao.objects.filter(id_unico=unique).first()
        if t:
            if not t.ativo or t.fazenda_id != projeto.pk or t.talhao_origem_id != origin.pk or t.draw_default:
                raise ValidationError(f"ID único {unique} já está em uso.")
        else:
            t = Talhao(id_talhao=name, id_unico=unique, fazenda=projeto,
                       modulo=origin.modulo, draw_default=False, talhao_origem=origin,
                       area_total=geo["area_ha"], map_geo_points=geo["map_geo_points"],
                       map_centro_id=geo["map_centro_id"])
            t.full_clean()
            t.save()
        p = create_plantio(projeto, safra, ciclo, t, variety, shape, protected=True)
        existing.append(p)
        created.append(read_plantio(p))
    return created


@transaction.atomic
def edit_geometry(pk, data):
    try:
        p = Plantio.objects.select_related("talhao").get(pk=pk, ativo=True)
    except Plantio.DoesNotExist:
        raise ValidationError("Plantio não encontrado.")
    Projeto.objects.select_for_update().get(pk=p.talhao.fazenda_id)
    p = Plantio.objects.select_for_update().select_related("talhao").get(pk=pk)
    if p.finalizado_colheita or p.plantio_descontinuado or p.talhao_desativado:
        raise ValidationError("Plantio encerrado ou desativado.")
    if data.get("modificado") != p.modificado.isoformat():
        raise ValidationError("O plantio foi alterado. Recarregue os dados.")
    shape = polygon(data.get("map_geo_points"))
    existing = active_plantios(p.talhao.fazenda, p.safra, p.ciclo).select_related("talhao")
    check_overlap(shape, existing, exclude=p.pk)
    geo = serialize(shape)
    p.map_geo_points = geo["map_geo_points"]
    p.map_centro_id = geo["map_centro_id"]
    p.farmbox_update_geometry = False
    mode = data.get("area_mode", "none")
    if mode == "planned":
        p.area_planejamento_plantio = planned_area(None, geo["area_ha"])
    elif mode == "planted":
        if not p.inicializado_plantio:
            raise ValidationError("Plantio ainda não iniciado.")
        p.area_colheita = planned_area(None, geo["area_ha"])
        if p.area_parcial and p.area_colheita < p.area_parcial:
            raise ValidationError("A área plantada não pode ser inferior à área colhida.")
    elif mode != "none":
        raise ValidationError("Modo de área inválido.")
    p.full_clean()
    p.save()
    return read_plantio(p)
