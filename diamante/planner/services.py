"""Regras de escrita isoladas do Planner; não modifica fluxos legados."""
from decimal import Decimal, InvalidOperation, ROUND_FLOOR
from django.db import transaction
from django.utils import timezone
import re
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
            "map_geo_points": t.map_geo_points, "map_centro_id": t.map_centro_id,
            "modificado": t.modificado.isoformat()}


def plantio_geometry(p):
    """Use the base contour only for original plantios awaiting their first map."""
    if (p.map_geo_points in (None, []) and p.farmbox_update_geometry
            and p.talhao.draw_default and p.talhao.talhao_origem_id is None
            and p.talhao.map_geo_points):
        return p.talhao.map_geo_points, p.talhao.map_centro_id
    return p.map_geo_points, p.map_centro_id


def read_plantio(p):
    points, center = plantio_geometry(p)
    return {"id": p.pk, "talhao_id": p.talhao_id, "id_talhao": p.talhao.id_talhao,
            "id_unico": p.talhao.id_unico, "talhao_origem_id": p.talhao.talhao_origem_id,
            "variedade_id": p.variedade_id, "cultura_id": p.variedade.cultura_id if p.variedade_id else None,
            "variedade": p.variedade.variedade if p.variedade_id else None,
            "cultura": p.variedade.cultura.cultura if p.variedade_id else None,
            "cor": p.variedade.cultura.map_color if p.variedade_id else None,
            "area_planejamento_plantio": p.area_planejamento_plantio,
            "area_colheita": p.area_colheita, "map_geo_points": points,
            "map_centro_id": center, "id_farmbox": p.id_farmbox,
            "farmbox_update_geometry": p.farmbox_update_geometry,
            "inicializado_plantio": p.inicializado_plantio, "finalizado_plantio": p.finalizado_plantio,
            "finalizado_colheita": p.finalizado_colheita, "area_parcial": p.area_parcial,
            "veiculos_carregados": p.veiculos_carregados, "replantio": p.replantio,
            "modificado": p.modificado.isoformat()}


def check_overlap(shape, existing, exclude=None, *, allow_missing=False):
    for p in existing:
        if p.pk == exclude:
            continue
        points = p.map_geo_points or p.talhao.map_geo_points
        if points in (None, []) and allow_missing:
            continue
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


def manual_area(value, maximum=Decimal("999999.99")):
    """Validate an explicitly entered area without silently rounding it."""
    try:
        n = Decimal(str(value))
        if not n.is_finite() or n <= 0 or n > maximum or n != n.quantize(Decimal("0.01")):
            raise InvalidOperation()
        return n.quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("Informe uma área positiva, com até duas casas decimais, dentro do limite do cadastro.")


def create_plantio(projeto, safra, ciclo, t, variety, shape, area=None, protected=False, replantio=False):
    if Plantio.objects.filter(safra=safra, ciclo=ciclo, talhao=t).exists():
        raise ValidationError(f"Já existe plantio para {t.id_talhao} nesta safra/ciclo.")
    geo = serialize(shape) if shape is not None else {"map_geo_points": None, "map_centro_id": None, "area_ha": t.area_total}
    initial_area = planned_area(area, geo["area_ha"])
    p = Plantio(safra=safra, ciclo=ciclo, talhao=t, variedade=variety,
                area_planejamento_plantio=initial_area,
                area_colheita=initial_area, map_geo_points=geo["map_geo_points"],
                map_centro_id=geo["map_centro_id"], farmbox_update_geometry=not protected,
                replantio=replantio)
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
        if not t.draw_default or t.talhao_origem_id:
            raise ValidationError("Selecione um talhão do mapa base.")
        if existing_for_base(projeto, safra, ciclo, t):
            raise ValidationError("Talhão já ocupado nesta safra/ciclo.")
        variety_id = entry.get("variedade_id")
        variety = None if variety_id is None or variety_id == "" else get_active(Variedade, variety_id, "variedade_id")
        if variety is not None and not variety.cultura.ativo:
            raise ValidationError("Cultura inativa.")
        # Missing geometry does not prevent planning the registered area.
        # A provided but invalid contour still fails validation.
        shape = None if t.map_geo_points in (None, []) else polygon(t.map_geo_points)
        if shape is not None:
            check_overlap(shape, existing, allow_missing=True)
        p = create_plantio(projeto, safra, ciclo, t, variety, shape,
                           entry.get("area_planejamento_plantio", t.area_total),
                           protected=bool(t.talhao_origem_id))
        existing.append(p)
        created.append(read_plantio(p))
    return created


def existing_for_base(projeto, safra, ciclo, t):
    # A previous plantio of the original or a direct branch reserves the base,
    # including discontinued rows (unique constraint still applies).
    from django.db.models import Q
    return Plantio.objects.filter(
        safra=safra, ciclo=ciclo, talhao__fazenda=projeto
    ).filter(Q(talhao=t) | Q(talhao__talhao_origem=t)).exists()


def allocation(total, shapes):
    """Largest remainder, in cents: conserve the official total exactly."""
    cents = int(Decimal(str(total)).quantize(Decimal("0.01")) * 100)
    weights = [Decimal(str(area_m2(shape))) for shape in shapes]
    weight = sum(weights)
    if weight <= 0 or cents < 0:
        raise ValidationError("Área de origem inválida.")
    exact = [Decimal(cents) * w / weight for w in weights]
    units = [int(v.to_integral_value(rounding=ROUND_FLOOR)) for v in exact]
    order = sorted(range(len(units)), key=lambda i: (-(exact[i] - units[i]), i))
    for i in order[:cents - sum(units)]:
        units[i] += 1
    return [Decimal(n) / 100 for n in units]


def nonnegative_area(value):
    try:
        n = Decimal(str(value))
        if not n.is_finite() or n < 0 or n > Decimal("999999.99") or n != n.quantize(Decimal("0.01")):
            raise InvalidOperation()
        return n.quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("Informe uma área plantada válida, com até duas casas decimais.")


def division_parts(data, projeto, safra, ciclo, lock=False):
    t = get_active(Talhao, data.get("talhao_id"), "talhao_id")
    if t.fazenda_id != projeto.pk:
        raise ValidationError("Talhão pertence a outro projeto.")
    source = None
    if data.get("plantio_id") is not None:
        qs = Plantio.objects.filter(pk=data["plantio_id"], talhao=t, safra=safra, ciclo=ciclo,
                                   ativo=True, plantio_descontinuado=False, talhao_desativado=False)
        if lock:
            qs = qs.select_for_update()
        source = qs.first()
        if not source:
            raise ValidationError("Plantio de origem não encontrado neste projeto, safra e ciclo.")
        if source.finalizado_colheita or (source.area_parcial or 0) > 0 or source.veiculos_carregados > 0:
            raise ValidationError("Não é permitido subdividir plantio com colheita iniciada ou finalizada.")
        if data.get("modificado") != source.modificado.isoformat():
            raise ValidationError("O plantio foi alterado. Recarregue os dados.")
        shape = polygon(plantio_geometry(source)[0])
        total = planned_area(source.area_planejamento_plantio, None)
    else:
        if not t.draw_default or t.talhao_origem_id:
            raise ValidationError("Selecione um talhão do mapa base.")
        if existing_for_base(projeto, safra, ciclo, t):
            raise ValidationError("Talhão já ocupado; subdivida o plantio existente.")
        if lock and data.get("modificado") != t.modificado.isoformat():
            raise ValidationError("O talhão base foi alterado. Recarregue os dados.")
        shape = polygon(t.map_geo_points)
        total = planned_area(t.area_total, None)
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
        if len(parts) > 100:
            raise ValidationError("Limite de 100 partes por divisão.")
    parts.sort(key=lambda p: (p.centroid.x, p.centroid.y))
    areas = allocation(total, parts)
    if any(n <= 0 for n in areas):
        raise ValidationError("Uma das partes tem área planejada inferior a 0,01 ha.")
    existing = list(active_plantios(projeto, safra, ciclo).select_related("talhao"))
    for part in parts:
        check_overlap(part, existing, exclude=source.pk if source else None)
    return t, source, parts, areas


def branch_names(projeto, origin, count):
    used = {str(n).casefold() for n in Talhao.objects.filter(id_unico__istartswith=f"{projeto.id_d}{origin.id_talhao}").values_list("id_unico", flat=True)}
    result = []
    index = 0
    while len(result) < count:
        index += 1
        n, suffix = index, ""
        while n:
            n, rest = divmod(n - 1, 26)
            suffix = chr(97 + rest) + suffix
        name = origin.id_talhao + suffix
        unique = f"{projeto.id_d}{name}"
        if len(unique) > 10:
            raise ValidationError("Não há sufixos disponíveis dentro do limite de 10 caracteres.")
        if unique.casefold() not in used:
            result.append(name)
            used.add(unique.casefold())
    return result


def division_preview(data):
    projeto, safra, ciclo = context(data)
    origin, source, parts, areas = division_parts(data, projeto, safra, ciclo)
    actual = nonnegative_area(source.area_colheita or 0) if source and (source.inicializado_plantio or source.finalizado_plantio) else Decimal("0")
    suggestions = allocation(actual, parts)
    return {
        "origem": read_talhao(origin),
        "plantio_origem": read_plantio(source) if source else None,
        "nomes_sugeridos": branch_names(projeto, origin, len(parts)-1),
        "partes": [{**serialize(shape), "area_planejada": str(area), "area_plantada_sugerida": str(actual_part)}
                   for shape, area, actual_part in zip(parts, areas, suggestions)],
    }


def branch_talhao(projeto, origin, name, shape, area):
    # Case-insensitive lookup protects legacy uppercase branch IDs.
    suffix = name[len(origin.id_talhao):]
    if not name.startswith(origin.id_talhao) or not re.fullmatch(r"[a-z]+", suffix):
        raise ValidationError("Use o nome da origem seguido de letras minúsculas, por exemplo A01a.")
    unique = f"{projeto.id_d}{name}"
    if len(unique) > 10:
        raise ValidationError("ID único máximo de 10 caracteres.")
    matches = list(Talhao.objects.filter(id_unico__iexact=unique)[:2])
    if len(matches) > 1:
        raise ValidationError(f"ID único {unique} possui registros conflitantes.")
    if matches:
        t = matches[0]
        if not t.ativo or t.fazenda_id != projeto.pk or t.talhao_origem_id != origin.pk or t.draw_default:
            raise ValidationError(f"ID único {unique} já está em uso.")
        # Never overwrite a historical Talhao geometry or area when reusing it.
        return t
    geo = serialize(shape)
    t = Talhao(id_talhao=name, id_unico=unique, fazenda=projeto,
               modulo=origin.modulo, draw_default=False, talhao_origem=origin,
               area_total=area, map_geo_points=geo["map_geo_points"],
               map_centro_id=geo["map_centro_id"])
    t.full_clean()
    t.save()
    return t


@transaction.atomic
def confirm_division(data, actor=None):
    projeto, safra, ciclo = context(data, lock=True)
    origin, source, shapes, areas = division_parts(data, projeto, safra, ciclo, lock=True)
    entries = data.get("partes")
    if not isinstance(entries, list) or len(entries) != len(shapes) or any(not isinstance(e, dict) for e in entries):
        raise ValidationError("Informe os dados de todas as subdivisões.")
    retained = data.get("manter_indice")
    if type(retained) is not int or not 0 <= retained < len(shapes):
        raise ValidationError("Escolha exatamente uma parte para manter o talhão original.")
    reason = str(data.get("motivo") or "").strip()
    if source and (not reason or len(reason) > 250):
        raise ValidationError("Informe o motivo da subdivisão (até 250 caracteres).")
    started = bool(source and (source.inicializado_plantio or source.finalizado_plantio))
    total_actual = nonnegative_area(source.area_colheita or 0) if started else Decimal("0")
    kept_actual = areas[retained]
    if source:
        if source.finalizado_plantio:
            kept_actual = allocation(total_actual, shapes)[retained]
            if total_actual > 0 and kept_actual <= 0:
                raise ValidationError("A parte mantida deve conservar área plantada positiva.")
        elif source.inicializado_plantio:
            kept_actual = nonnegative_area(data.get("area_plantada_mantida"))
            remaining_planned = sum(areas) - areas[retained]
            if (kept_actual > total_actual or kept_actual > areas[retained] or
                    total_actual - kept_actual > remaining_planned):
                raise ValidationError("Área plantada mantida incompatível com as áreas original e recortada.")
    used = {origin.id_unico.casefold()}
    result = []
    retained_plantio = source
    before = {"talhao_id": origin.pk, "plantio_id": source.pk if source else None,
              "geometria": source.map_geo_points if source else origin.map_geo_points,
              "centro": source.map_centro_id if source else origin.map_centro_id,
              "area_planejada": str(sum(areas)), "area_plantada": str(total_actual),
              "area_colheita": str(source.area_colheita) if source else None,
              "modificado": source.modificado.isoformat() if source else origin.modificado.isoformat()}
    for i, (entry, shape, area) in enumerate(zip(entries, shapes, areas)):
        name = str(entry.get("id_talhao") or "").strip()
        if i == retained:
            if name != origin.id_talhao:
                raise ValidationError("A parte mantida deve conservar o nome original.")
            if source:
                geo = serialize(shape)
                source.map_geo_points = geo["map_geo_points"]
                source.map_centro_id = geo["map_centro_id"]
                source.area_planejamento_plantio = area
                source.area_colheita = kept_actual
                source.farmbox_update_geometry = False
                source.full_clean()
                source.save(update_fields=["map_geo_points", "map_centro_id", "area_planejamento_plantio",
                                           "area_colheita", "farmbox_update_geometry", "modificado"])
                result.append(source)
                continue
            t = origin
        else:
            unique = f"{projeto.id_d}{name}".casefold()
            if unique in used:
                raise ValidationError("Identificação de subdivisão repetida ou igual à origem.")
            used.add(unique)
            t = branch_talhao(projeto, origin, name, shape, area)
        variety = get_active(Variedade, entry.get("variedade_id"), "variedade_id")
        if not variety.cultura.ativo:
            raise ValidationError("Cultura inativa.")
        p = create_plantio(projeto, safra, ciclo, t, variety, shape, area=area,
                           protected=True, replantio=bool(source and reason.casefold() == "replantio"))
        if i == retained:
            retained_plantio = p
        result.append(p)
    event = {"data": timezone.now().isoformat(), "usuario": actor,
             "motivo": reason or "Divisão do mapa base", "antes": before,
             "partes": [{"plantio_id": p.pk, "talhao_id": p.talhao_id, "id_talhao": p.talhao.id_talhao,
                         "area_planejada": str(p.area_planejamento_plantio),
                         "area_colheita": str(p.area_colheita),
                         "area_plantada": str(p.area_colheita if p.inicializado_plantio or p.finalizado_plantio else Decimal("0")),
                         "geometria": p.map_geo_points, "centro": p.map_centro_id} for p in result]}
    history = list(retained_plantio.planner_divisoes or [])
    history.append(event)
    retained_plantio.planner_divisoes = history
    # Only the audit field is saved here; legacy operational fields remain untouched.
    retained_plantio.save(update_fields=["planner_divisoes", "modificado"])
    return [read_plantio(p) for p in result]


def validate_edited_geometry(p, data):
    if p.finalizado_colheita or p.plantio_descontinuado or p.talhao_desativado or not p.ativo:
        raise ValidationError("Plantio encerrado ou desativado.")
    if data.get("modificado") != p.modificado.isoformat():
        raise ValidationError("O plantio foi alterado. Recarregue os dados.")
    shape = polygon(data.get("map_geo_points"))
    existing = active_plantios(p.talhao.fazenda, p.safra, p.ciclo).select_related("talhao")
    check_overlap(shape, existing, exclude=p.pk)
    return serialize(shape)


def preview_geometry(pk, data):
    try:
        p = Plantio.objects.select_related("talhao").get(pk=pk, ativo=True)
    except Plantio.DoesNotExist:
        raise ValidationError("Plantio não encontrado.")
    return {"geometria": validate_edited_geometry(p, data)}


@transaction.atomic
def edit_geometry(pk, data):
    try:
        p = Plantio.objects.select_related("talhao").get(pk=pk, ativo=True)
    except Plantio.DoesNotExist:
        raise ValidationError("Plantio não encontrado.")
    Projeto.objects.select_for_update().get(pk=p.talhao.fazenda_id)
    p = Plantio.objects.select_for_update().select_related("talhao").get(pk=pk)
    geo = validate_edited_geometry(p, data)
    p.map_geo_points = geo["map_geo_points"]
    p.map_centro_id = geo["map_centro_id"]
    p.farmbox_update_geometry = False
    mode = data.get("area_mode", "none")
    if mode == "planned":
        p.area_planejamento_plantio = manual_area(data["area_ha"]) if "area_ha" in data else planned_area(None, geo["area_ha"])
        if not p.inicializado_plantio and not p.finalizado_plantio:
            p.area_colheita = p.area_planejamento_plantio
    elif mode == "planted":
        if not p.inicializado_plantio:
            raise ValidationError("Plantio ainda não iniciado.")
        p.area_colheita = manual_area(data["area_ha"]) if "area_ha" in data else planned_area(None, geo["area_ha"])
        if p.area_parcial and p.area_colheita < p.area_parcial:
            raise ValidationError("A área plantada não pode ser inferior à área colhida.")
    elif mode != "none":
        raise ValidationError("Modo de área inválido.")
    if mode == "planned" and p.area_parcial and p.area_colheita < p.area_parcial:
        raise ValidationError("A área plantada não pode ser inferior à área colhida.")
    p.full_clean()
    p.save()
    return read_plantio(p)
