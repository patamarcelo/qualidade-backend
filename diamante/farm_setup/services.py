"""Incremental, preview-first setup. Never replaces existing official areas or contours."""
import hashlib
import json
from decimal import Decimal, InvalidOperation
from itertools import combinations

from django.core import signing
from django.core.exceptions import ValidationError as ModelValidationError
from django.db import connection, transaction
from rest_framework.exceptions import ValidationError

from ..models import Fazenda, Projeto, Talhao, FarmSetupEvent
from ..planner.geometry import polygon, serialize, area_m2, TOLERANCE_M2
from ..planner import base_geometry
from ..services.plantio_geometry import sync_missing_plantio_geometry

MAX_ROWS = 1000
MAX_VERTICES = 100000
SALT = "diamante.farm_setup.v1"


def fail(message):
    raise ValidationError({"detail": message})


def name(value, label, required=True, maximum=100):
    if value is None:
        value = ""
    if not isinstance(value, str):
        fail(f"{label}: informe um texto.")
    value = value.strip()
    if (required and not value) or len(value) > maximum:
        fail(f"{label}: nome obrigatório ou acima de {maximum} caracteres.")
    return value


def code(value, label):
    if value in (None, ""):
        return None
    if isinstance(value, bool) or not str(value).isdigit():
        fail(f"{label}: código inteiro positivo esperado.")
    result = int(value)
    if not 0 < result <= 2147483647:
        fail(f"{label}: código fora do intervalo.")
    return result


def official_area(value, label):
    try:
        result = Decimal(str(value).strip().replace(",", "."))
        if not result.is_finite() or not 0 < result <= Decimal("9999.99") or result != result.quantize(Decimal(".01")):
            raise InvalidOperation()
        return result.quantize(Decimal(".01"))
    except (InvalidOperation, ValueError, TypeError):
        fail(f"{label}: área oficial deve ser positiva, até 9.999,99 ha e com até duas casas decimais.")


def lookup(records, key):
    result = {}
    for obj in records:
        normalized = key(obj).strip().casefold()
        result.setdefault(normalized, []).append(obj)
    return result


def unique_match(index, value, label):
    matches = index.get(value.casefold(), [])
    if len(matches) > 1:
        fail(f"{label}: cadastro existente ambíguo ({value}).")
    return matches[0] if matches else None


def allocate(groups, index, existing, label):
    """Validate explicit codes before allocating suggested ones."""
    used = {obj.id_d for obj in existing}
    reserved = set()
    result = {}
    for key, group in groups.items():
        obj = unique_match(index, group["name"], label)
        explicit = group["code"]
        if obj:
            if not obj.ativo:
                fail(f"{label} {obj.nome}: cadastro inativo.")
            if explicit is not None and explicit != obj.id_d:
                fail(f"{label} {obj.nome}: código existente é {obj.id_d}.")
            result[key] = (obj, obj.id_d)
        elif explicit is not None:
            if explicit in used or explicit in reserved:
                fail(f"{label}: código {explicit} já utilizado.")
            reserved.add(explicit)
            result[key] = (None, explicit)
    next_code = max({0, *used, *reserved}) + 1
    for key in groups:
        if key not in result:
            if next_code > 2147483647:
                fail(f"{label}: informe um código livre manualmente.")
            result[key] = (None, next_code)
            next_code += 1
    return result


def group_add(groups, value, explicit, label, parent=None):
    key = value.casefold()
    if key not in groups:
        groups[key] = {"name": value, "code": explicit, "parent": parent}
    else:
        group = groups[key]
        if group["parent"] != parent or (explicit is not None and group["code"] not in (None, explicit)):
            fail(f"{label} {value}: dados conflitantes no lote.")
        if explicit is not None:
            group["code"] = explicit
    return key


def stamp(obj):
    return obj.modificado.isoformat() if obj else None


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def plan(data, lock=False):
    rows = data.get("rows") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
        fail(f"Informe de 1 a {MAX_ROWS} linhas.")
    farms, projects, parsed, seen = {}, {}, [], set()
    vertices = 0
    for i, row in enumerate(rows, 1):
        label = f"Linha {i}"
        if not isinstance(row, dict):
            fail(f"{label}: linha inválida.")
        farm = name(row.get("farm"), f"{label} • Fazenda")
        project = name(row.get("project"), f"{label} • Projeto", False)
        plot = name(row.get("plot"), f"{label} • Talhão", False)
        fkey = group_add(farms, farm, code(row.get("farm_code"), label), "Fazenda")
        if not project and (plot or row.get("project_code") not in (None, "")):
            fail(f"{label}: informe o projeto.")
        pkey = group_add(projects, project, code(row.get("project_code"), label), "Projeto", fkey) if project else None
        points = row.get("points")
        area = row.get("area")
        if not plot and (points not in (None, []) or area not in (None, "")):
            fail(f"{label}: informe o nome do talhão.")
        if plot:
            key = (pkey, plot.casefold())
            if key in seen:
                fail(f"{label}: talhão {plot} duplicado neste projeto.")
            seen.add(key)
        if points not in (None, []):
            if not isinstance(points, list):
                fail(f"{label}: geometria inválida.")
            vertices += len(points)
            if vertices > MAX_VERTICES:
                fail("Lote excede o limite de vértices. Divida a importação.")
            try:
                shape = polygon(points)
                geo = serialize(shape)
            except ValidationError as exc:
                fail(f"{label}: {exc.detail[0] if isinstance(exc.detail, list) else exc.detail}")
        else:
            shape, geo = None, None
        parsed.append((i, fkey, pkey, plot, area, shape, geo))

    def records(model):
        query = model.objects.order_by("pk")
        return list(query.select_for_update() if lock else query)

    farm_records = records(Fazenda)
    project_records = records(Projeto)
    farm_alloc = allocate(farms, lookup(farm_records, lambda o: o.nome), farm_records, "Fazenda")
    project_alloc = allocate(projects, lookup(project_records, lambda o: o.nome), project_records, "Projeto")
    farm_plan = {}
    project_plan = {}
    for key, group in farms.items():
        obj, identifier = farm_alloc[key]
        farm_plan[key] = {"name": obj.nome if obj else group["name"], "code": identifier,
                          "id": obj.pk if obj else None, "version": stamp(obj)}
    for key, group in projects.items():
        obj, identifier = project_alloc[key]
        farm = farm_plan[group["parent"]]
        if obj and obj.fazenda_id != farm["id"]:
            fail(f"Projeto {obj.nome} já pertence a outra fazenda. Use o nome completo e único do projeto.")
        project_plan[key] = {"name": obj.nome if obj else group["name"], "code": identifier,
                             "id": obj.pk if obj else None, "version": stamp(obj),
                             "farm_key": group["parent"]}

    project_ids = [p["id"] for p in project_plan.values() if p["id"]]
    talhoes_qs = Talhao.objects.filter(fazenda_id__in=project_ids).order_by("pk")
    existing = list(talhoes_qs.select_for_update() if lock else talhoes_qs)
    by_project = {}
    for t in existing:
        by_project.setdefault(t.fazenda_id, []).append(t)
    all_ids = set(Talhao.objects.values_list("id_unico", flat=True))
    used_ids = {x.casefold() for x in all_ids}
    new_ids = set()
    result = []
    check_shapes = {}
    warnings = []
    stats = {"farms_created": sum(not f["id"] for f in farm_plan.values()),
             "projects_created": sum(not p["id"] for p in project_plan.values()),
             "plots_created": 0, "geometry_added": 0, "preserved": 0,
             "without_geometry": 0, "plantings_synced": 0}
    for i, fkey, pkey, plot, area, shape, geo in parsed:
        if not plot:
            continue
        project = project_plan[pkey]
        label = f"Linha {i} • {project['name']} / {plot}"
        neighbors = by_project.get(project["id"], [])
        t = unique_match(lookup(neighbors, lambda o: o.id_talhao), plot, label)
        row_warnings = []
        if t:
            if not t.ativo or t.talhao_origem_id:
                fail(f"{label}: talhão inativo ou derivado. Não será alterado pelo assistente.")
            identifier = t.id_unico
            official = t.area_total
            action = "preserve"
            if area not in (None, "") and official_area(area, label) != official:
                row_warnings.append("Área oficial existente preservada.")
            if geo and not t.map_geo_points:
                action = "geometry"
                if not t.draw_default:
                    row_warnings.append("Talhão fora do mapa base: a condição atual será mantida.")
            elif geo and t.map_geo_points:
                row_warnings.append("Geometria existente preservada.")
        else:
            identifier = f"{project['code']}{plot}"
            if len(identifier) > 10 or identifier.casefold() in used_ids or identifier.casefold() in new_ids:
                fail(f"{label}: ID interno {identifier} duplicado ou acima de 10 caracteres.")
            new_ids.add(identifier.casefold())
            official = official_area(area, label)
            action = "create"
        if geo and action in ("create", "geometry"):
            if action == "create" or t.draw_default:
                check_shapes.setdefault(pkey, []).append((plot, shape, t.pk if t else None))
            geometric = Decimal(str(geo["area_ha"]))
            if abs(geometric - official) > max(Decimal("0.05"), official * Decimal("0.02")):
                row_warnings.append("Diferença entre área oficial e área geométrica superior à tolerância de revisão (2% ou 0,05 ha).")
        has_geometry = bool((t and t.map_geo_points) or geo)
        stats["without_geometry"] += not has_geometry
        stats[{"create": "plots_created", "geometry": "geometry_added", "preserve": "preserved"}[action]] += 1
        eligible = 0
        # Repeated import may still fill eligible plantings without modifying base geometry.
        if t and (action == "geometry" or t.map_geo_points):
            if action == "geometry":
                original = (t.map_geo_points, t.map_centro_id)
                t.map_geo_points, t.map_centro_id = geo["map_geo_points"], geo["map_centro_id"]
                eligible = sync_missing_plantio_geometry(t, confirmar=False)
                t.map_geo_points, t.map_centro_id = original
            else:
                # Only use a validated contour; do not propagate an invalid legacy geometry.
                try:
                    polygon(t.map_geo_points)
                except ValidationError:
                    pass
                else:
                    eligible = sync_missing_plantio_geometry(t, confirmar=False) if geo else 0
        stats["plantings_synced"] += eligible
        result.append({"row": i, "project_key": pkey, "farm": farm_plan[fkey]["name"], "project": project["name"],
                       "plot": t.id_talhao if t else plot, "unique_code": identifier,
                       "area": str(official), "geometric_area": geo["area_ha"] if geo else None,
                       "action": action, "id": t.pk if t else None, "version": stamp(t),
                       "geometry": geo if action != "preserve" else None,
                       "has_geometry": has_geometry, "plantings": eligible, "warnings": row_warnings})
    for pkey, incoming in check_shapes.items():
        project = project_plan[pkey]
        neighbors = by_project.get(project["id"], [])
        incoming_ids = {item[2] for item in incoming if item[2] is not None}
        previous = []
        for t in neighbors:
            if t.pk in incoming_ids or not t.ativo or not t.draw_default or t.talhao_origem_id or not t.map_geo_points:
                continue
            try:
                previous.append((t.id_talhao, polygon(t.map_geo_points)))
            except ValidationError:
                warnings.append(f"{project['name']} / {t.id_talhao}: geometria anterior inválida, não foi possível verificar sobreposição com ela.")
        for a, b in combinations(incoming, 2):
            if area_m2(a[1].intersection(b[1])) > TOLERANCE_M2:
                fail(f"{project['name']}: sobreposição entre {a[0]} e {b[0]}.")
        for plot, shape, _ in incoming:
            for other, boundary in previous:
                if area_m2(shape.intersection(boundary)) > TOLERANCE_M2:
                    fail(f"{project['name']}: sobreposição entre {plot} e {other}.")
    return {"farms": farm_plan, "projects": project_plan, "rows": result, "stats": stats, "warnings": warnings}


def preview(data, uid):
    result = plan(data)
    token = signing.dumps({"uid": uid, "digest": digest([data, result])}, salt=SALT)
    return {**result, "token": token, "supports_creation_options": True}


def audit(actor, operation, summary):
    return FarmSetupEvent.objects.create(actor_uid=actor.uid, actor_email=actor.email or "",
                                        operation=operation, summary=summary)


@transaction.atomic
def confirm(data, token, actor, project_settings=None):
    try:
        signed = signing.loads(token, salt=SALT, max_age=1800)
    except (signing.BadSignature, TypeError, ValueError):
        fail("Prévia inválida ou expirada. Valide novamente.")
    if signed.get("uid") != actor.uid:
        fail("Prévia pertence a outra sessão.")
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [48081, 163])
    result = plan(data, lock=True)
    if signed.get("digest") != digest([data, result]):
        fail("Os dados ou cadastros mudaram desde a revisão. Valide novamente.")
    settings = {} if project_settings is None else project_settings
    if not isinstance(settings, dict):
        fail("Configurações de projetos inválidas.")
    new_keys = {key for key, row in result["projects"].items() if not row["id"]}
    fields = {"farmbox_enabled", "farm_applicacoes_enabled"}
    for key, values in settings.items():
        if key not in new_keys or not isinstance(values, dict) or not values or set(values) - fields:
            fail("Configure apenas projetos novos deste lote.")
        if any(type(value) is not bool for value in values.values()):
            fail("As integrações devem ser verdadeiro ou falso.")
    farms, projects = {}, {}
    for key, row in result["farms"].items():
        if row["id"]:
            farms[key] = Fazenda.objects.get(pk=row["id"])
        else:
            farms[key] = Fazenda.objects.create(nome=row["name"], id_d=row["code"])
    for key, row in result["projects"].items():
        if row["id"]:
            projects[key] = Projeto.objects.get(pk=row["id"])
        else:
            # Only explicitly selected integrations are enabled. No external ID is invented.
            values = {"farmbox_enabled": False, "farm_applicacoes_enabled": False, **settings.get(key, {})}
            projects[key] = Projeto.objects.create(nome=row["name"], id_d=row["code"], fazenda=farms[row["farm_key"]], **values)
    synced = 0
    changed = []
    for row in result["rows"]:
        project = projects[row["project_key"]]
        geo = row["geometry"] or {}
        if row["action"] == "create":
            t = Talhao.objects.create(fazenda=project, id_talhao=row["plot"], id_unico=row["unique_code"],
                                      area_total=row["area"], draw_default=True,
                                      map_geo_points=geo.get("map_geo_points"), map_centro_id=geo.get("map_centro_id"))
        else:
            t = Talhao.objects.get(pk=row["id"])
            if row["action"] == "geometry":
                t.map_geo_points = geo["map_geo_points"]
                t.map_centro_id = geo["map_centro_id"]
                t.save(update_fields=["map_geo_points", "map_centro_id", "modificado"])
        if row["action"] == "geometry" or row["plantings"]:
            synced += sync_missing_plantio_geometry(t)
        if row["action"] != "preserve" or row["plantings"]:
            changed.append({"id": t.pk, "project": project.nome, "plot": t.id_talhao, "action": row["action"]})
    stats = {**result["stats"], "plantings_synced": synced}
    event = audit(actor, "import", {"stats": stats, "plots": changed,
                  "farms": [f.nome for f in farms.values()], "projects": [p.nome for p in projects.values()]})
    return {"stats": stats, "event_id": event.pk,
            "created_projects": {key: {"id": projects[key].pk, "name": projects[key].nome} for key in new_keys}}


CONFIG_FIELDS = {
    "farm": ("capacidade_plantio_ha_dia", "observacao", "responsavel_farmbox_id", "encarregado_farmbox_id"),
    "project": ("capacidade_plantio_ha_dia", "observacao", "quantidade_area_produtiva",
                "quantidade_area_total", "quantidade_area_carr", "farmbox_enabled", "farm_applicacoes_enabled",
                "id_farmbox", "storage_id_farmbox", "protheus_enabled", "protheus_filial", "protheus_armazem"),
    "plot": ("modulo", "observacao", "area_total"),
}


def read_config(obj, kind):
    return {"id": obj.pk, "version": stamp(obj), **{field: str(value) if isinstance(value, Decimal) else value
                    for field in CONFIG_FIELDS[kind] for value in [getattr(obj, field)]}}


@transaction.atomic
def edit_config(kind, pk, data, actor):
    model = {"farm": Fazenda, "project": Projeto, "plot": Talhao}.get(kind)
    if not model:
        fail("Tipo de cadastro inválido.")
    # Geometry edits must acquire the project lock before plot locks, just
    # like the Planner, so simultaneous edits cannot introduce overlaps.
    if kind == "plot":
        project_id = Talhao.objects.filter(pk=pk, ativo=True).values_list("fazenda_id", flat=True).first()
        if project_id is None or not Projeto.objects.select_for_update().filter(pk=project_id, ativo=True, fazenda__ativo=True).first():
            fail("Cadastro ativo não encontrado.")
    obj = model.objects.select_for_update().filter(pk=pk, ativo=True).first()
    if not obj:
        fail("Cadastro ativo não encontrado.")
    if not isinstance(data, dict) or data.get("version") != stamp(obj):
        fail("Cadastro alterado. Atualize a página antes de editar.")
    updates = data.get("values")
    if not isinstance(updates, dict) or not updates or set(updates) - (set(CONFIG_FIELDS[kind]) | ({"map_geo_points"} if kind == "plot" else set())):
        fail("Campos de edição inválidos.")
    before = read_config(obj, kind)
    geometry_audit = None
    save_fields = list(updates)
    for field, value in updates.items():
        if field == "map_geo_points":
            if obj.talhao_origem_id:
                fail("O desenho de um talhão derivado deve ser gerenciado pelo Planner.")
            if obj.draw_default:
                neighbors = list(base_geometry.base_rows(obj.fazenda_id).exclude(pk=obj.pk).select_for_update())
                result = base_geometry.evaluate(obj, {"modificado": stamp(obj), "map_geo_points": value}, neighbors)
                if result["conflitos"]:
                    names = ", ".join(c["talhoes"][1]["nome"] for c in result["conflitos"])
                    fail("Área sobreposta aos talhões base: " + names + ". Corrija antes de salvar.")
                geo = result["geometria"]
            else:
                geo = serialize(polygon(value))
            geometry_audit = {"previous_vertices": len(obj.map_geo_points or []),
                              "new_vertices": len(geo["map_geo_points"]), "area_ha": geo["area_ha"]}
            obj.map_geo_points = geo["map_geo_points"]
            obj.map_centro_id = geo["map_centro_id"]
            save_fields.append("map_centro_id")
            continue
        if field.endswith("_enabled") and type(value) is not bool:
            fail(f"{field}: informe verdadeiro ou falso.")
        if field in ("responsavel_farmbox_id", "encarregado_farmbox_id"):
            from opscheckin.models import Manager
            if value is not None and (type(value) is not int or not Manager.objects.filter(pk=value, is_active=True).exists()):
                fail("Selecione um responsável ou encarregado ativo.")
        if field == "area_total":
            if obj.talhao_origem_id:
                fail("A área de um talhão derivado deve ser gerenciada pelo Planner.")
            value = official_area(value, "Área oficial")
        if field.startswith("quantidade_area_") and value is not None:
            try:
                amount = Decimal(str(value))
                if not amount.is_finite() or amount < 0:
                    raise InvalidOperation()
            except (InvalidOperation, TypeError, ValueError):
                fail("Área do projeto deve ser não negativa.")
        if field == "capacidade_plantio_ha_dia" and (type(value) is not int or value < 1):
            fail("A capacidade de plantio deve ser um inteiro positivo.")
        setattr(obj, field, value)
    try:
        obj.full_clean()
    except ModelValidationError as exc:
        fail("; ".join(exc.messages))
    obj.save(update_fields=[*save_fields, "modificado"])
    after = read_config(obj, kind)
    audit(actor, "edit", {"kind": kind, "id": pk, "before": before, "after": after,
                          **({"geometry": geometry_audit} if geometry_audit else {})})
    return after
