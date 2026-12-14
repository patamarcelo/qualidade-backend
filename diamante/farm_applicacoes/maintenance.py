"""Edit internal AP scope; existing executions are never rewritten."""
from copy import deepcopy
from decimal import Decimal
from diamante.models import Plantio, Defensivo
from .services import operational_id, plantation_snapshot, UNITS, FORMULATIONS, iso
from .execution import area, decimal, fail, freeze_input_history

def context(doc):
    contexts = {(r["plantation"]["farm_name"], r["plantation"]["harvest_name"],
                 r["plantation"]["cycle"]) for r in doc["plantations"]}
    if len(contexts) != 1:
        fail("Contexto da aplicação inconsistente.")
    return next(iter(contexts))

def plantings(doc):
    project, harvest, cycle = context(doc)
    return Plantio.objects.filter(talhao__fazenda__nome=project, safra__safra=harvest,
        ciclo__ciclo=cycle, ativo=True, plantio_descontinuado=False,
        talhao_desativado=False).select_related("talhao__fazenda", "safra", "ciclo", "variedade__cultura")

def key(p):
    return (p.get("plot", {}).get("id"), p.get("id"))

def locked_ids(doc):
    return {r["id"] for p in doc.get("progresses", []) for r in p.get("plantations", [])} | {
        r["id"] for r in doc["plantations"] if area(r.get("applied_area", 0)) > 0}

def product_catalog(search=""):
    qs = Defensivo.objects.filter(ativo=True, unidade_medida__in=UNITS)
    if search:
        qs = qs.filter(produto__icontains=search[:100])
    return [{"id": p.pk, "operational_id": operational_id(p), "name": p.produto,
             "category": p.get_tipo_display(), "category_code": p.tipo,
             "unit": p.unidade_medida, "stock_unit": UNITS[p.unidade_medida]}
            for p in qs.order_by("produto", "pk").iterator(chunk_size=1000)]


def catalog(doc, kind, search=""):
    if kind == "plantations":
        existing = {key(r["plantation"]): r for r in doc["plantations"]}
        locked = locked_ids(doc)
        result = []
        for p in plantings(doc).order_by("talhao__id_talhao"):
            r = existing.get((p.talhao_id, operational_id(p)))
            result.append({"plantio_id": p.pk, "row_id": r["id"] if r else None,
                "name": p.talhao.id_talhao, "area": float(p.area_colheita),
                "culture": p.variedade.cultura.cultura if p.variedade and p.variedade.cultura else None,
                "locked": bool(r and r["id"] in locked)})
        return {"plantations": result}
    if kind == "inputs":
        return {"inputs": product_catalog(search)}
    fail("Catálogo inválido.")

def next_id(doc):
    # Never reuse IDs, including deleted rows recorded in the audit.
    ids = [doc["id"] * 1000 - 1000]
    ids.extend(r["id"] for r in doc.get("plantations", []) + doc.get("inputs", []) + doc.get("farm_removed_inputs", []))
    ids.append(doc.get("farm_next_row_id", ids[0]))
    value = min(ids) - 1
    doc["farm_next_row_id"] = value
    return value

def edit_plantations(doc, data, now, entry):
    remove = data.get("remove", [])
    add = data.get("add", [])
    if not isinstance(remove, list) or not isinstance(add, list) or any(type(x) is not int for x in remove):
        fail("Seleção de talhões inválida.")
    existing = {r["id"]: r for r in doc["plantations"]}
    if len(set(remove)) != len(remove) or not set(remove) <= set(existing):
        fail("Talhão inválido.")
    if set(remove) & locked_ids(doc):
        fail("Não é possível remover talhão com progressão registrada.")
    updates = data.get("update", [])
    if not isinstance(updates, list) or len(updates) > len(existing):
        fail("Alterações de área inválidas.")
    if updates:
        reason = data.get("area_change_reason", "")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
            fail("Informe o motivo da alteração de área (até 2000 caracteres).")
        entry["area_change_reason"] = reason.strip()
    changes = []
    used = set()
    # Resolve current SQL planting by the same identity used by the catalog.
    live = {}
    if updates:
        for p in plantings(doc):
            identity = (p.talhao_id, operational_id(p))
            live.setdefault(identity, []).append(p)
    tracked = {}
    for progress in doc.get("progresses", []):
        for row in progress.get("plantations", []):
            tracked[row["id"]] = tracked.get(row["id"], Decimal(0)) + area(row["applied_area"])
    for item in updates:
        if not isinstance(item, dict) or type(item.get("row_id")) is not int:
            fail("Talhão inválido.")
        row_id = item["row_id"]
        if row_id not in existing or row_id in used or row_id in remove:
            fail("Talhão inválido, repetido ou marcado para remoção.")
        used.add(row_id)
        row = existing[row_id]
        matches = live.get(key(row["plantation"]), [])
        if len(matches) != 1:
            fail("Plantio atual indisponível ou ambíguo para alteração de área.")
        planting = matches[0]
        n = area(item.get("sought_area"))
        previous = area(row["sought_area"])
        applied = area(row.get("applied_area", 0))
        if applied != tracked.get(row_id, Decimal(0)):
            fail("Área aplicada não corresponde ao histórico de progressões.")
        if n <= 0 or n < applied or n > planting.area_colheita:
            fail("Área solicitada deve ser positiva, não inferior à aplicada e não superior à área atual do plantio.")
        if n != previous:
            changes.append({"id": row_id, "name": row["plantation"]["name"],
                "previous_area": float(previous), "new_area": float(n),
                "planting_area": float(planting.area_colheita), "applied_area": float(applied)})
            row["sought_area"] = float(n)
            row["updated_at"] = now
    if changes:
        entry["updated_plantation_areas"] = changes
    rows = [r for r in doc["plantations"] if r["id"] not in remove]
    # Also disallow re-adding a row in the same operation.
    seen = {key(r["plantation"]) for r in doc["plantations"]}
    available = plantings(doc)
    for item in add:
        if not isinstance(item, dict) or type(item.get("plantio_id")) is not int:
            fail("Plantio inválido.")
        p = available.filter(pk=item["plantio_id"]).first()
        if p is None or (p.talhao_id, operational_id(p)) in seen:
            fail("Plantio indisponível ou repetido.")
        n = area(item.get("sought_area"))
        if n <= 0 or n > p.area_colheita:
            fail("Área solicitada inválida.")
        seen.add((p.talhao_id, operational_id(p)))
        rows.append({"id": next_id(doc), "sought_area": float(n), "applied_area": 0,
                     "updated_at": now, "plantation": plantation_snapshot(p)})
    if not rows or len(rows) >= 500:
        fail("Mantenha entre 1 e 499 talhões.")
    if len({r["plantation"]["id"] for r in rows}) != len(rows):
        fail("Identificadores de plantios em conflito.")
    entry["removed_plantations"] = [{"id": existing[x]["id"], "name": existing[x]["plantation"]["name"],
        "sought_area": existing[x]["sought_area"]} for x in remove]
    entry["added_plantations"] = [r["id"] for r in rows if r["id"] not in existing]
    doc["plantations"] = rows
    total = sum((area(r["sought_area"]) for r in rows), Decimal(0))
    for item in doc["inputs"]:
        item["sought_quantity"] = float(total * decimal(item["sought_dosage_value"]))
        costs = {r["plantation_id"]: r for r in item.get("plantations_costs", [])}
        item["plantations_costs"] = [costs.get(r["plantation"]["id"], {"plantation_id": r["plantation"]["id"], "cost": 0}) for r in rows]
        item["updated_at"] = now

def edit_inputs(doc, data, now, entry):
    history = doc.get("progresses", [])
    freeze_input_history(doc)
    # No stock movement is generated here; refuse untracked execution instead of rewriting it.
    tracked = {}
    for p in history:
        for r in p["plantations"]:
            tracked[r["id"]] = tracked.get(r["id"], Decimal(0)) + area(r["applied_area"])
    if any(area(r.get("applied_area", 0)) != tracked.get(r["id"], Decimal(0))
           for r in doc["plantations"]):
        fail("Áreas anteriores não correspondem ao histórico.")
    items = data.get("inputs")
    if not isinstance(items, list) or not items or len(items) >= 500:
        fail("Mantenha entre 1 e 499 insumos.")
    existing = {r["id"]: r for r in doc["inputs"]}
    total = sum((area(r["sought_area"]) for r in doc["plantations"]), Decimal(0))
    result, seen = [], set()
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            fail("Insumo inválido.")
        dose = decimal(item.get("dose"))
        if dose <= 0 or dose > Decimal("999999") or dose != dose.quantize(Decimal(".000001")):
            fail("Dosagem inválida; utilize até seis casas decimais.")
        if "row_id" in item:
            if type(item["row_id"]) is not int or item["row_id"] not in existing:
                fail("Insumo inválido.")
            row = deepcopy(existing[item["row_id"]])
        else:
            if type(item.get("defensivo_id")) is not int:
                fail("Defensivo inválido.")
            p = Defensivo.objects.filter(pk=item["defensivo_id"], ativo=True, unidade_medida__in=UNITS).first()
            if p is None:
                fail("Defensivo indisponível.")
            unit = p.unidade_medida
            row = {"id": next_id(doc), "applied": 0, "consumed": 0, "applied_unit": UNITS[unit],
                "applied_dosage_value": 0, "applied_dosage_unit": unit, "sought_dosage_unit": unit,
                "sought_quantity_unit": UNITS[unit], "cost_on_harvest": 0,
                "input": {"id": operational_id(p), "name": p.produto, "formulation": FORMULATIONS.get(p.formulacao),
                    "input_type_name": p.get_tipo_display(), "input_type_id": None, "manufacturer": None, "register": None, "updated_at": iso(p.modificado), "dosage_unit": unit},
                "plantations_costs": [{"plantation_id": r["plantation"]["id"], "cost": 0} for r in doc["plantations"]]}
            row["farm_excluded_progress_ids"] = [p["id"] for p in history]
        identity = row["input"]["id"]
        if identity in seen:
            fail("Insumo repetido.")
        seen.add(identity)
        row.update(position=i, sought_dosage_value=float(dose), sought_quantity=float(dose*total), updated_at=now)
        result.append(row)
    removed = set(existing) - {r["id"] for r in result}
    archive = doc.setdefault("farm_removed_inputs", [])
    for identity in removed:
        row = deepcopy(existing[identity])
        row["farm_removed_at"] = now
        archive.append(row)
    entry["previous_inputs"] = deepcopy(doc["inputs"])
    doc["inputs"] = result
