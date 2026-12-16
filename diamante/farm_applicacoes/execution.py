"""Mongo-only execution for internal applications. Single-document CAS, no stock movement."""
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, ValidationError
from qualidade_project.mongo_api import conect_mongo_db


class Conflict(APIException):
    status_code = 409
    default_detail = "A aplicação mudou. Atualize os dados antes de repetir."


def fail(message):
    raise ValidationError({"detail": message})


def decimal(value):
    try:
        n = Decimal(str(value))
        if not n.is_finite() or n < 0:
            raise ValueError()
        return n
    except (ValueError, InvalidOperation, TypeError):
        fail("Valor numérico inválido.")


def area(value):
    n = decimal(value)
    if n > Decimal("999999.99") or n != n.quantize(Decimal(".01")):
        fail("Área inválida; utilize até duas casas decimais.")
    return n


def input_snapshot(item, applied_area):
    dose = decimal(item["sought_dosage_value"])
    return {"row_id": item["id"], "input": deepcopy(item["input"]),
            "dose": float(dose), "unit": item["sought_dosage_unit"],
            "quantity": float(dose * applied_area)}


def freeze_input_history(doc):
    """Backfill older internal progressions with their previously effective recipe."""
    for p in doc.get("progresses", []):
        if p.get("source") != "farmapplicacoes" or not p.get("id"):
            fail("Histórico de progressões incompatível com este módulo.")
        if "farm_inputs" not in p:
            p["farm_inputs"] = [
                input_snapshot(item, area(p["applied_area"]))
                for item in doc.get("inputs", [])
                if p["id"] not in item.get("farm_excluded_progress_ids", [])
            ]


def progress_id(doc):
    # Negative integer namespace, unique per AP; never reuse deleted IDs.
    seq = doc.get("farm_progress_sequence", 0) + 1
    if seq >= 1000000:
        fail("Limite de progressões atingido.")
    doc["farm_progress_sequence"] = seq
    return doc["id"] * 1000000 - seq


def recompute(doc, now):
    freeze_input_history(doc)
    rows = {r["id"]: r for r in doc["plantations"]}
    totals = {k: Decimal(0) for k in rows}
    progresses = doc.get("progresses", [])
    for progress in progresses:
        if progress.get("source") != "farmapplicacoes":
            fail("Histórico de progressões incompatível com este módulo.")
        for item in progress["plantations"]:
            key = item["id"]
            if key not in rows:
                fail("Parcela do histórico não encontrada.")
            totals[key] += area(item["applied_area"])
    for key, row in rows.items():
        if totals[key] > area(row["sought_area"]):
            fail("Área acumulada superior à área solicitada.")
        row["applied_area"] = float(totals[key])
        row["updated_at"] = now
    # Keep applied quantities as calculated execution, not warehouse consumption.
    remaining = sum((area(r["sought_area"]) - totals[r["id"]]
                     for r in rows.values()), Decimal(0))
    quantities, hectares = {}, {}
    for p in progresses:
        for item in p["farm_inputs"]:
            identity = item["row_id"]
            quantities[identity] = quantities.get(identity, Decimal(0)) + decimal(item["quantity"])
            hectares[identity] = hectares.get(identity, Decimal(0)) + area(p["applied_area"])
    for item in doc.get("inputs", []) + doc.get("farm_removed_inputs", []):
        identity = item["id"]
        applied = quantities.get(identity, Decimal(0))
        executed = hectares.get(identity, Decimal(0))
        if doc.get("farm_schema_version") == 2:
            item["farm_estimated_applied"] = float(applied)
            item["farm_estimated_dosage"] = float(applied / executed) if executed else 0
            item["farm_forecast_quantity"] = float(applied + (Decimal(0) if item.get("farm_removed_at")
                else remaining * decimal(item["sought_dosage_value"])))
            if not item.get("farm_removed_at"):
                item["sought_quantity"] = float(sum((area(r["sought_area"]) for r in rows.values()), Decimal(0))
                    * decimal(item["sought_dosage_value"]))
        else:
            item["applied"] = float(applied)
            item["applied_dosage_value"] = float(applied / executed) if executed else 0
            item["sought_quantity"] = float(applied + (Decimal(0) if item.get("farm_removed_at")
                else remaining * decimal(item["sought_dosage_value"])))
        item["updated_at"] = now
    if doc.get("farm_schema_version") != 2:
        dates = sorted(p["date"] for p in progresses)
        doc["first_movimentation_date"] = dates[0] if dates else None
        doc["last_movimentation_date"] = dates[-1] if dates else None


def upgrade_ouro_branco_ap1(doc, now):
    """One-time upgrade of the sole known legacy AP, on an authorized write."""
    if doc.get("farm_schema_version") == 2:
        return
    if (doc.get("id") != -4573 or doc.get("farmApplicacoes") is not True
            or doc.get("code") != "AP1" or not doc.get("plantations")
            or any(r["plantation"].get("farm_name") != "Projeto Ouro Branco"
                   for r in doc["plantations"])):
        return
    if (doc.get("farm_schema_version") not in (None, 1)
            or doc.get("status") not in ("sought", "active")
            or doc.get("progresses") or doc.get("input_movimentations")
            or any(decimal(r.get("applied_area", 0)) for r in doc["plantations"])
            or any(decimal(i.get("applied", 0)) or decimal(i.get("consumed", 0))
                   for i in doc.get("inputs", []) + doc.get("farm_removed_inputs", []))):
        fail("A AP antiga mudou e precisa de revisão antes da atualização.")
    from .services import default_storage_id
    from diamante.models import Projeto
    project = Projeto.objects.filter(nome="Projeto Ouro Branco").first()
    if project is None:
        fail("Projeto da AP antiga não encontrado.")
    storage = default_storage_id(project.pk)
    doc.update(farm_schema_version=2, farm_progress_sequence=0,
               farm_movement_sequence=0, farm_inputs_reconciled_at=None,
               farm_legacy_upgraded_at=now)
    for k in ("activity_type", "finisher", "mixer", "operator"):
        doc.setdefault(k, None)
    doc.setdefault("operation_type", "pulverization")
    for position, row in enumerate(doc["plantations"], 1):
        row.setdefault("position", position)
        p = row["plantation"]
        p.setdefault("closed_date", None)
        p["farm"].setdefault("storage_id", storage)
        for k in ("rain_start_date", "rain_end_date"):
            p["harvest"].setdefault(k, None)
    for item in doc.get("inputs", []) + doc.get("farm_removed_inputs", []):
        product = item["input"]
        product.setdefault("manufacturer", None)
        product.setdefault("register", None)
        if product.get("formulation") == "unit":
            product["formulation"] = "unity"
        item.update(farm_net_withdrawn=0, farm_preview_dosage=None)
    recompute(doc, now)


def change_document(original, data, uid, now):
    doc = deepcopy(original)
    action = data["action"]
    status = doc.get("status")
    if status not in ("sought", "active", "closed", "finalized"):
        fail("Status da aplicação incompatível com esta operação.")
    try:
        operation_id = str(UUID(str(data.get("operation_id"))))
    except (ValueError, TypeError, AttributeError):
        fail("Identificador da operação inválido.")
    audit = doc.setdefault("farm_execution_audit", [])
    if any(a["operation_id"] == operation_id for a in audit):
        return None
    if data.get("version") != original.get("updated_at"):
        raise Conflict()
    if action == "register_movement":
        upgrade_ouro_branco_ap1(doc, now)
    progress = doc.setdefault("progresses", [])
    entry = {"operation_id": operation_id, "action": action, "uid": uid, "at": now}
    if action in ("register_movement", "delete_movement", "reconcile_inputs", "reopen_inputs"):
        from .movements import register, reconcile, delete_movement
        if action == "register_movement":
            register(doc, data, now, uid, entry)
        elif action == "delete_movement":
            delete_movement(doc, data, now, entry)
        elif action == "reconcile_inputs":
            reconcile(doc, now)
        else:
            doc["farm_inputs_reconciled_at"] = None
            for item in doc.get("inputs", []) + doc.get("farm_removed_inputs", []):
                item["applied"] = item["consumed"] = item["applied_dosage_value"] = 0
    elif action == "edit_observations":
        note = data.get("observations")
        if not isinstance(note, str) or len(note) > 2000:
            fail("Observações inválidas; utilize até 2000 caracteres.")
        entry["previous_observations"] = doc.get("observations")
        doc["observations"] = note.strip()
    elif action in ("progress", "delete_progress"):
        if status in ("closed", "finalized"):
            fail("Reabra a aplicação antes de alterar progressões.")
        # Never recalculate an application with preexisting untracked execution.
        freeze_input_history(doc)
        check = deepcopy(doc)
        recompute(check, now)
        if any(area(a.get("applied_area", 0)) != area(b["applied_area"]) for a,b in zip(doc["plantations"], check["plantations"])):
            fail("Áreas anteriores não correspondem ao histórico. Regularize antes de alterar.")
        if action == "progress":
            try:
                day = date.fromisoformat(data.get("date"))
            except (ValueError, TypeError):
                fail("Data de execução inválida.")
            if day > timezone.localdate():
                fail("A data de execução não pode estar no futuro.")
            items = data.get("plantations")
            if not isinstance(items, list) or not items or len(items) > len(doc["plantations"]):
                fail("Selecione pelo menos um talhão válido.")
            rows = {r["id"]: r for r in doc["plantations"]}
            used = set()
            validated = []
            for item in items:
                if not isinstance(item, dict) or type(item.get("id")) is not int:
                    fail("Talhão inválido.")
                key = item["id"]
                if key not in rows or key in used:
                    fail("Talhão inválido ou repetido.")
                used.add(key)
                n = area(item.get("applied_area"))
                r = rows[key]
                if n <= 0 or n > area(r["sought_area"]) - area(r.get("applied_area", 0)):
                    fail("Área da progressão deve ser positiva e não exceder o saldo.")
                validated.append({"id": key, "plantation_id": r["plantation"]["id"], "name": r["plantation"]["name"], "applied_area": float(n), "area": float(n)})
            note = data.get("observations", "")
            if not isinstance(note, str) or len(note) > 2000:
                fail("Observações inválidas.")
            total = sum((area(i["applied_area"]) for i in validated), Decimal(0))
            record = {"id": operation_id, "source": "farmapplicacoes", "date": day.isoformat(),
                      "created_at": now, "created_by": uid, "observations": note,
                      "plantations": validated, "applied_area": float(total),
                      "farm_inputs": [input_snapshot(item, total) for item in doc["inputs"]]}
            actor_name = (data.get("_farm_actor") or {}).get("name")
            if isinstance(actor_name, str) and actor_name.strip():
                record["created_by_name"] = actor_name.strip()
            if doc.get("farm_schema_version") == 2:
                # Only the execution day is collected; midnight is a date-only convention.
                local = datetime.fromisoformat(now)
                executed_at = local.replace(year=day.year, month=day.month, day=day.day,
                                            hour=0, minute=0, second=0, microsecond=0)
                record.update(id=progress_id(doc), farm_operation_id=operation_id,
                              date=executed_at.isoformat(timespec="milliseconds"),
                              area=float(total), comment=note or None, updated_at=now,
                              equipment=None, final_hour_meter=None, initial_hour_meter=None,
                              humidity=None, pressure=None, solution=None, temperature=None,
                              velocity=None, wind_direction=None, wind_speed=None)
            progress.append(record)
        else:
            target = next((p for p in progress if p.get("id") == data.get("progress_id")), None)
            if not target:
                raise NotFound("Progressão não encontrada.")
            entry["deleted_progress"] = deepcopy(target)
            progress.remove(target)
        recompute(doc, now)
        doc["status"] = "sought"
    elif action in ("edit_plantations", "edit_inputs"):
        if status in ("closed", "finalized"):
            fail("Reabra a aplicação antes de editar.")
        from .maintenance import edit_plantations, edit_inputs
        if action == "edit_plantations":
            edit_plantations(doc, data, now, entry)
        else:
            edit_inputs(doc, data, now, entry)
        recompute(doc, now)
    elif action == "close":
        if status in ("closed", "finalized"):
            fail("Aplicação já encerrada.")
        remaining = sum((area(r["sought_area"]) - area(r.get("applied_area", 0)) for r in doc["plantations"]), Decimal(0))
        if remaining > 0 and data.get("confirm_remaining") is not True:
            fail("Confirme o encerramento com área pendente.")
        if doc.get("farm_schema_version") == 2:
            doc["status"] = "finalized"
            doc["closed_date"] = now
            doc["finisher"] = deepcopy(data.get("_farm_actor"))
        else:
            doc["status"] = "closed"
            doc["closed_date"] = timezone.localdate().isoformat()
        entry["remaining_area"] = float(remaining)
    elif action == "reopen":
        if status not in ("closed", "finalized"):
            fail("Aplicação não está encerrada.")
        doc["status"] = "sought"
        doc["closed_date"] = None
        if doc.get("farm_schema_version") == 2:
            doc["finisher"] = None
    else:
        fail("Operação inválida.")
    if doc.get("input_movimentations") and action in ("progress", "delete_progress", "edit_plantations", "edit_inputs", "close", "reopen"):
        from .movements import summarize
        if doc.get("farm_inputs_reconciled_at") and action != "close":
            fail("Reabra a conciliação de insumos antes de alterar a aplicação.")
        summarize(doc, now)
    entry["previous_status"] = status
    entry["status"] = doc["status"]
    audit.append(entry)
    doc["updated_at"] = now
    return doc


def application_summary(doc):
    """Return the committed application without Mongo identifiers or geometry."""
    result = {k: deepcopy(v) for k, v in doc.items()
              if k not in ("_id", "plantations")}
    result["plantations"] = []
    for row in doc.get("plantations", []):
        item = {k: deepcopy(v) for k, v in row.items() if k != "plantation"}
        plantation = row.get("plantation", {})
        item["plantation"] = {k: deepcopy(v) for k, v in plantation.items()
                              if k not in ("geo_points", "plot")}
        if "plot" in plantation:
            item["plantation"]["plot"] = {k: deepcopy(v) for k, v in plantation["plot"].items()
                                          if k != "geo_points"}
        result["plantations"].append(item)
    return result


def mutate_application(project, app_id, data, uid):
    if app_id >= 0:
        raise NotFound("Aplicação não encontrada.")
    query = {"id": app_id, "farmApplicacoes": True,
             "plantations.0.plantation.farm_name": project,
             "plantations": {"$not": {"$elemMatch": {"plantation.farm_name": {"$ne": project}}}}}
    collection = conect_mongo_db()[0]
    try:
        original = collection.find_one(query)
        if original is None:
            raise NotFound("Aplicação não encontrada.")
        if data.get("action") in ("register_movement", "delete_movement"):
            from .stock_bridge import mutate_stock_application
            return mutate_stock_application(collection, query, original, data, uid)
        if data.get("action") == "delete_application":
            if data.get("version") != original.get("updated_at"):
                raise Conflict()
            if data.get("confirm_delete") is not True:
                fail("Confirme a exclusão da aplicação.")
            if original.get("status") not in ("sought", "active"):
                fail("Somente aplicações abertas podem ser excluídas.")
            if (original.get("input_movimentations") or
                    any(decimal(r.get("consumed", 0) or 0) > 0 or
                        (original.get("farm_schema_version") == 2 and decimal(r.get("applied", 0) or 0) > 0)
                        for r in original.get("inputs", []) + original.get("farm_removed_inputs", []))):
                fail("Aplicação com movimentação ou consumo de insumos não pode ser excluída.")
            try:
                operation_id = str(UUID(str(data.get("operation_id"))))
            except (ValueError, TypeError, AttributeError):
                fail("Identificador da operação inválido.")
            # Preserve the complete original in a separate audit collection, invisible to legacy readers.
            archive = collection.database["farm_applicacoes_deleted"]
            archive.update_one({"_id": operation_id}, {"$setOnInsert": {
                "application": original, "application_id": app_id, "project": project,
                "deleted_by": uid, "requested_at": timezone.localtime().isoformat(),
                "state": "pending"}}, upsert=True)
            saved = archive.find_one({"_id": operation_id})
            if saved.get("application_id") != app_id or saved.get("project") != project or saved.get("deleted_by") != uid or saved["application"].get("updated_at") != original.get("updated_at"):
                raise Conflict()
            guard = {**query, "_id": original["_id"], "updated_at": original.get("updated_at")}
            result = collection.delete_one(guard)
            if result.deleted_count != 1:
                raise Conflict()
            archive.update_one({"_id": operation_id}, {"$set": {"state": "deleted"}})
            return {"ok": True, "deleted_id": app_id}
        changed = change_document(original, data, uid, timezone.localtime().isoformat())
        if changed is None:
            return {"ok": True, "already_processed": True, "application": application_summary(original)}
        # Compare original version and scope; one atomic document replacement.
        guard = {**query, "_id": original["_id"], "updated_at": original.get("updated_at")}
        result = collection.replace_one(guard, changed)
        if result.modified_count != 1:
            raise Conflict()
        return {"ok": True, "status": changed["status"], "updated_at": changed["updated_at"],
                "application": application_summary(changed)}
    finally:
        collection.database.client.close()
