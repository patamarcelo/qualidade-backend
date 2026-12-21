"""Durable AP-to-stock bridge. PostgreSQL intent precedes Mongo CAS.

Pending intents reserve the warehouse for writes; a retry resumes the same
operation. Stock ledger and balance updates commit together, exactly once.
"""
from decimal import Decimal
from uuid import UUID, uuid5
from django.db import transaction
from django.db.models import Q
from rest_framework.exceptions import ValidationError, NotFound
from diamante.models import FarmWarehouse, FarmStockPending, FarmStockBalance, FarmStockMovement, Defensivo, Projeto, FarmWarehouseProject
from .services import UNITS
from .execution import Conflict, change_document, application_summary
from django.utils import timezone
from django.utils.dateparse import parse_datetime

NAMESPACE = UUID("6b132291-877e-4f41-8ad0-44222d8965a0")


def audit_entry(doc, op):
    return next((a for a in doc.get("farm_execution_audit", []) if a.get("operation_id") == str(op)), None)


def pending_guard(warehouse):
    if FarmStockPending.objects.filter(warehouse=warehouse, state="pending").exists():
        raise Conflict("Há uma movimentação de AP pendente neste almoxarifado. Recupere-a antes de movimentar o estoque.")


def ensure_stock_enabled(warehouse):
    """Compatibility for a legacy NULL during rollout; caller holds warehouse row lock."""
    if warehouse.stock_enabled_at is None:
        warehouse.stock_enabled_at = timezone.now()
        warehouse.save(update_fields=["stock_enabled_at"])
    return warehouse.stock_enabled_at


def get_product(m, snapshot=None):
    pid = m["input_id"]
    candidates = Defensivo.objects.filter(Q(id_farmbox=pid) | Q(pk=pid, id_farmbox__isnull=True))
    # A shared external ID is not a unique product key. Match the AP's
    # physical unit before considering activity, so a return never gets
    # redirected to a different product merely because it is active.
    dosage_units = [key for key, unit in UNITS.items() if unit == m["unit"]]
    rows = list(candidates.filter(unidade_medida__in=dosage_units).exclude(tipo="operacao"))
    if not rows:
        raise ValidationError("Vínculo do defensivo da AP inexistente ou unidade incompatível: " + str(pid))
    if len(rows) > 1:
        # Exact normalized snapshot name only; never guess by similarity
        # or choose an arbitrary active product among duplicate IDs.
        from unicodedata import normalize
        def name_key(value):
            return " ".join(normalize("NFKC", str(value or "")).casefold().split())
        name = name_key((snapshot or {}).get("name"))
        matches = [p for p in rows if name and name_key(p.produto) == name]
        if len(matches) != 1:
            raise ValidationError("Vínculo do defensivo da AP ambíguo: " + str(pid) + ". Revise o cadastro.")
        rows = matches
    product = rows[0]
    if m["kind"] == "removed" and not product.ativo:
        raise ValidationError("Defensivo inativo: " + product.produto)
    return product


def ledger_entries(warehouse, original, changed, action):
    entries = []
    if action == "register_movement":
        old_ids = {m["id"] for m in original.get("input_movimentations", [])}
        for m in changed.get("input_movimentations", []):
            if m["id"] in old_ids:
                continue
            snapshot = next((item["input"] for item in changed.get("inputs", []) + changed.get("farm_removed_inputs", [])
                             if item["input"]["id"] == m["input_id"]), None)
            product = get_product(m, snapshot)
            entries.append({"product_id": product.pk, "unit": m["unit"], "quantity": str(m["value"]),
                            "kind": "ap_exit" if m["kind"] == "removed" else "ap_return", "movement_id": m["id"]})
    else:
        removed = changed["farm_execution_audit"][-1]["deleted_movement"]
        posted = FarmStockMovement.objects.filter(warehouse=warehouse, application_id=original["id"],
            ap_movement_id=removed["id"], kind__in=("ap_exit", "ap_return")).first()
        if posted:
            entries.append({"product_id": posted.product_id, "unit": posted.unit, "quantity": str(posted.quantity),
                            "kind": "ap_reverse_in" if posted.kind == "ap_exit" else "ap_reverse_out",
                            "movement_id": removed["id"]})
        else:
            # Only verified pre-activation movements may be removed without a physical reversal.
            dt = parse_datetime(removed.get("datetime") or "")
            if dt is not None and timezone.is_naive(dt):
                dt = timezone.make_aware(dt)
            if dt is None or dt >= warehouse.stock_enabled_at:
                raise ValidationError("Movimentação posterior à ativação sem lançamento físico. Verifique a integração antes de excluir.")
            changed["farm_execution_audit"][-1]["farm_stock_effect"] = "historical_no_reversal"
    return entries


def check_balances(warehouse, entries):
    totals = {}
    for e in entries:
        pid = e["product_id"]
        n = Decimal(e["quantity"])
        balance = FarmStockBalance.objects.filter(warehouse=warehouse, product_id=pid).first()
        if balance and balance.unit != e["unit"]:
            raise ValidationError("Unidade do saldo físico incompatível.")
        current = totals.get(pid, balance.quantity if balance else Decimal(0))
        current += -n if e["kind"] in ("ap_exit", "ap_reverse_out") else n
        if abs(current) >= Decimal("1000000000000"):
            raise ValidationError("Saldo físico fora do limite permitido.")
        totals[pid] = current


def apply_ledger(intent):
    for i, e in enumerate(intent.entries):
        balance, _ = FarmStockBalance.objects.get_or_create(warehouse=intent.warehouse,
            product_id=e["product_id"], defaults={"unit": e["unit"]})
        n = Decimal(e["quantity"])
        balance.quantity += -n if e["kind"] in ("ap_exit", "ap_reverse_out") else n
        balance.save(update_fields=["quantity", "updated_at"])
        FarmStockMovement.objects.create(warehouse=intent.warehouse, projeto_id=intent.projeto_id, product_id=e["product_id"],
            unit=e["unit"], quantity=n, kind=e["kind"], balance_after=balance.quantity,
            operation_id=uuid5(NAMESPACE, str(intent.operation_id) + ":" + str(i)),
            actor_uid=intent.actor_uid, application_id=intent.application_id,
            application_code=intent.application_code, ap_movement_id=e["movement_id"], note="")
    intent.state = "applied"
    intent.save(update_fields=["state"])


def response(doc, repeat=False):
    return {"ok": True, "already_processed": repeat, "application": application_summary(doc),
            "status": doc["status"], "updated_at": doc["updated_at"]}


def lock_project(project_name):
    return Projeto.objects.select_for_update().get(nome=project_name)


def request_payload(data):
    return {k: data[k] for k in ("action", "operation_id", "version", "kind", "items",
            "confirm_excess", "_validated_storage_id", "movement_id", "confirm_delete", "_farm_actor") if k in data}


def finish(collection, query, warehouse_id, op):
    conflict = False
    with transaction.atomic():
        project = lock_project(query["plantations.0.plantation.farm_name"])
        warehouse = FarmWarehouse.objects.select_for_update().get(pk=warehouse_id, fazenda_id=project.fazenda_id)
        intent = FarmStockPending.objects.select_for_update().get(operation_id=op, warehouse=warehouse, projeto=project)
        original = collection.find_one(query)
        if original is None:
            raise NotFound("Aplicação não encontrada; regularize a operação pendente.")
        if intent.state == "applied":
            return response(original, True)
        if intent.state != "pending":
            raise Conflict("Operação cancelada. Atualize a aplicação.")
        entry = audit_entry(original, op)
        if entry is None:
            if original.get("updated_at") != intent.expected_version:
                intent.state = "canceled"
                intent.save(update_fields=["state"])
                conflict = True
            else:
                check_balances(warehouse, intent.entries)
                changed = change_document(original, intent.payload, intent.actor_uid, timezone.localtime().isoformat())
                # Validate that the recovered operation is identical to the prepared intent.
                if ledger_entries(warehouse, original, changed, intent.payload["action"]) != intent.entries:
                    raise Conflict("Dados do estoque ou cadastro mudaram. Regularize a operação pendente.")
                guard = {**query, "_id": original["_id"], "updated_at": original.get("updated_at")}
                if collection.replace_one(guard, changed).modified_count != 1:
                    raise Conflict("Aplicação alterada. Tente recuperar a operação.")
                original = changed
        if not conflict:
            entry = audit_entry(original, op)
            if entry is None or entry.get("uid") != intent.actor_uid or entry.get("action") != intent.payload["action"]:
                raise Conflict("Auditoria da AP divergente da operação pendente.")
            expected_ids = {e["movement_id"] for e in intent.entries}
            actual_ids = set(entry.get("movement_ids", [])) if entry["action"] == "register_movement" else {entry.get("deleted_movement", {}).get("id")}
            if expected_ids != actual_ids:
                raise Conflict("Identificadores das movimentações divergentes.")
            check_balances(warehouse, intent.entries)
            apply_ledger(intent)
            return response(original, True)
    if conflict:
        raise Conflict("Aplicação alterada; operação de estoque cancelada sem baixa.")


def mutate_stock_application(collection, query, original, data, uid):
    try:
        op = UUID(str(data.get("operation_id")))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("Identificador da operação inválido.")
    previous = FarmStockPending.objects.filter(operation_id=op).first()
    if previous:
        if (previous.projeto.nome != query["plantations.0.plantation.farm_name"] or previous.application_id != original["id"] or previous.actor_uid != uid or
                {k: v for k, v in previous.payload.items() if k != "_farm_actor"} !=
                {k: v for k, v in request_payload(data).items() if k != "_farm_actor"}):
            raise Conflict("Identificador de operação já utilizado.")
        return finish(collection, query, previous.warehouse_id, op)
    if audit_entry(original, op):
        return response(original, True)
    if data["action"] == "register_movement":
        storage = data.get("_validated_storage_id")
    else:
        movement = next((m for m in original.get("input_movimentations", []) if m["id"] == data.get("movement_id")), None)
        if not movement:
            raise ValidationError("Movimentação não encontrada.")
        storage = movement["storage_id"]
    if type(storage) is not int or storage >= 0:
        raise ValidationError("Almoxarifado inválido.")
    with transaction.atomic(durable=True):
        project = lock_project(query["plantations.0.plantation.farm_name"])
        warehouse = FarmWarehouse.objects.select_for_update().filter(pk=-storage, fazenda_id=project.fazenda_id).first()
        if warehouse is None:
            raise ValidationError("Almoxarifado não encontrado.")
        link = FarmWarehouseProject.objects.filter(warehouse=warehouse, projeto=project).first()
        if link is None:
            raise ValidationError("Almoxarifado não vinculado ao projeto.")
        if data["action"] == "register_movement" and data.get("kind") == "removed" and (not link.active or not warehouse.active):
            raise ValidationError("Almoxarifado ou vínculo inativo.")
        pending_guard(warehouse)
        ensure_stock_enabled(warehouse)
        if FarmStockPending.objects.filter(projeto=project, application_id=original["id"], state="pending").exists():
            raise Conflict("A aplicação possui uma movimentação pendente. Recupere-a antes de alterar a AP.")
        original = collection.find_one(query)
        if original is None:
            raise NotFound("Aplicação não encontrada.")
        if audit_entry(original, op):
            return response(original, True)
        changed = change_document(original, data, uid, timezone.localtime().isoformat())
        entries = ledger_entries(warehouse, original, changed, data["action"])
        if not entries:
            # Historical correction only: no physical balance was changed by the original.
            guard = {**query, "_id": original["_id"], "updated_at": original.get("updated_at")}
            if collection.replace_one(guard, changed).modified_count != 1:
                raise Conflict()
            return response(changed)
        check_balances(warehouse, entries)
        payload = request_payload(data)
        FarmStockPending.objects.create(operation_id=op, warehouse=warehouse, projeto=project, application_id=original["id"],
            application_code=original["code"], actor_uid=uid, expected_version=original["updated_at"],
            entries=entries, payload=payload)
    # Intent is committed before touching Mongo. Any interruption leaves a recoverable record.
    return finish(collection, query, warehouse.pk, op)
