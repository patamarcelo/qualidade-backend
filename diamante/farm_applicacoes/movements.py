"""Phase 1: AP movements, without physical stock accounting."""
from decimal import Decimal
from .execution import decimal, fail

def is_operation(product):
    from unicodedata import normalize
    value = normalize("NFKD", str(product.get("input_type_name") or ""))
    return "".join(ch for ch in value if not __import__("unicodedata").combining(ch)).strip().casefold() == "operacao"


def net_quantities(doc):
    totals = {}
    for m in doc.get("input_movimentations", []):
        key = (m["input_id"], m["storage_id"], m["unit"])
        sign = 1 if m["kind"] == "removed" else -1 if m["kind"] == "returned" else None
        if sign is None:
            fail("Tipo de movimentação desconhecido.")
        totals[key] = totals.get(key, Decimal(0)) + sign * decimal(m["value"])
    return totals

def summarize(doc, now):
    totals = net_quantities(doc)
    area = sum((decimal(p["applied_area"]) for p in doc["plantations"]), Decimal(0))
    movements = doc.get("input_movimentations", [])
    for item in doc.get("inputs", []) + doc.get("farm_removed_inputs", []):
        if is_operation(item["input"]):
            continue
        pid = item["input"]["id"]
        unit = item["sought_quantity_unit"]
        net = sum((v for (p, s, u), v in totals.items() if p == pid and u == unit), Decimal(0))
        item["farm_net_withdrawn"] = float(net)
        item["farm_preview_dosage"] = float(net / area) if area else None
        if doc.get("farm_inputs_reconciled_at"):
            item["applied"] = item["consumed"] = float(net)
            item["applied_dosage_value"] = float(net / area) if area else 0
        item["updated_at"] = now
    dates = sorted(m["datetime"] for m in movements)
    doc["first_movimentation_date"] = dates[0] if dates else None
    doc["last_movimentation_date"] = dates[-1] if dates else None

def register(doc, data, now, uid, entry):
    if doc.get("farm_schema_version") != 2:
        fail("Versão de aplicação incompatível com movimentações.")
    kind = data.get("kind")
    if kind not in ("removed", "returned"):
        fail("Tipo de movimentação inválido.")
    storage = data.get("_validated_storage_id")
    if type(storage) is not int or storage >= 0:
        fail("Almoxarifado inválido.")
    if doc.get("farm_inputs_reconciled_at"):
        fail("Reabra a conciliação antes de movimentar insumos.")
    rows = data.get("items")
    if not isinstance(rows, list) or not rows or len(rows) > 499:
        fail("Selecione os produtos.")
    inputs = {}
    for item in doc.get("inputs", []) + doc.get("farm_removed_inputs", []):
        pid = item["input"]["id"]
        if pid in inputs:
            fail("Produtos repetidos na AP: regularize antes de movimentar.")
        inputs[pid] = item
    active = {i["input"]["id"] for i in doc["inputs"]}
    totals = net_quantities(doc)
    seen = set()
    movements = doc.setdefault("input_movimentations", [])
    seq = doc.get("farm_movement_sequence", 0)
    created = []
    actor_name = (data.get("_farm_actor") or {}).get("name")
    author_name = actor_name.strip() if isinstance(actor_name, str) else ""
    for row in rows:
        if not isinstance(row, dict):
            fail("Produto inválido.")
        pid = row.get("input_id")
        if type(pid) is not int or pid not in inputs or pid in seen:
            fail("Produto inválido ou repetido.")
        seen.add(pid)
        item = inputs[pid]
        if is_operation(item["input"]):
            fail("Itens de operação não possuem movimentação de estoque.")
        unit = item["sought_quantity_unit"]
        value = decimal(row.get("value"))
        if value <= 0 or value > Decimal("999999999") or value != value.quantize(Decimal("0.000001")):
            fail("Quantidade inválida; utilize até seis casas decimais.")
        key = (pid, storage, unit)
        if kind == "returned" and value > totals.get(key, Decimal(0)):
            fail("Devolução superior ao saldo retirado deste almoxarifado.")
        if kind == "removed" and pid not in active:
            fail("Produto removido da receita.")
        if kind == "removed":
            net = sum((v for (p,s,u),v in totals.items() if p == pid and u == unit), Decimal(0))
            if net + value > decimal(item["sought_quantity"]) and data.get("confirm_excess") is not True:
                fail("Confirme a retirada superior à quantidade solicitada.")
        seq += 1
        if seq >= 1000000:
            fail("Limite de movimentações atingido.")
        created.append({"id": doc["id"] * 1000000 - seq,
            "input_id": pid, "storage_id": storage, "value": float(value),
            "kind": kind, "unit": unit, "datetime": now,
            "batch_info": {"batch_id": None, "validity": None, "batch_number": None},
            "farm_uid": uid, "farm_operation_id": entry["operation_id"]})
        if author_name:
            created[-1]["created_by_name"] = author_name
    movements.extend(created)
    doc["farm_movement_sequence"] = seq
    entry["movement_ids"] = [m["id"] for m in created]
    summarize(doc, now)

def reconcile(doc, now):
    if doc.get("status") not in ("closed", "finalized"):
        fail("Finalize a execução agronômica antes de conciliar.")
    if not doc.get("input_movimentations"):
        fail("Nenhuma movimentação registrada.")
    area = sum((decimal(p["applied_area"]) for p in doc["plantations"]), Decimal(0))
    if not area:
        fail("Área aplicada deve ser positiva.")
    doc["farm_inputs_reconciled_at"] = now
    summarize(doc, now)


def delete_movement(doc, data, now, entry):
    """Remove one active record, preserving it in the existing execution audit."""
    if doc.get("farm_schema_version") != 2:
        fail("Versão de aplicação incompatível com movimentações.")
    if doc.get("farm_inputs_reconciled_at"):
        fail("Reabra a conciliação antes de excluir movimentações.")
    if data.get("confirm_delete") is not True:
        fail("Confirme a exclusão da movimentação.")
    movement_id = data.get("movement_id")
    if type(movement_id) is not int:
        fail("Movimentação inválida.")
    movements = doc.get("input_movimentations", [])
    target = next((m for m in movements if m.get("id") == movement_id), None)
    if target is None:
        fail("Movimentação não encontrada.")
    remaining = [m for m in movements if m.get("id") != movement_id]
    # Preserve chronological validity as well as final balance, per product/warehouse/unit.
    balances = {}
    for m in remaining:
        key = (m["input_id"], m["storage_id"], m["unit"])
        if m["kind"] not in ("removed", "returned"):
            fail("Tipo de movimentação desconhecido.")
        sign = 1 if m["kind"] == "removed" else -1
        balances[key] = balances.get(key, Decimal(0)) + sign * decimal(m["value"])
        if balances[key] < 0:
            fail("Exclusão deixaria uma devolução sem retirada suficiente. Exclua primeiro a devolução correspondente.")
    doc["input_movimentations"] = remaining
    entry["deleted_movement"] = target
    summarize(doc, now)
