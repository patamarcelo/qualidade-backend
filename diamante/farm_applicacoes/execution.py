"""Mongo-only execution for internal applications. Single-document CAS, no stock movement."""
from copy import deepcopy
from datetime import date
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


def recompute(doc, now):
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
    total = sum(totals.values(), Decimal(0))
    for item in doc.get("inputs", []):
        dose = decimal(item.get("sought_dosage_value", 0))
        excluded = set(item.get("farm_excluded_progress_ids", []))
        eligible = sum((area(p["applied_area"]) for p in progresses
                        if p["id"] not in excluded), Decimal(0))
        item["applied"] = float(eligible * dose)
        item["applied_dosage_value"] = float(dose if eligible else 0)
        item["updated_at"] = now
    dates = sorted(p["date"] for p in progresses)
    doc["first_movimentation_date"] = dates[0] if dates else None
    doc["last_movimentation_date"] = dates[-1] if dates else None


def change_document(original, data, uid, now):
    doc = deepcopy(original)
    action = data["action"]
    status = doc.get("status")
    if status not in ("sought", "active", "closed"):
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
    progress = doc.setdefault("progresses", [])
    entry = {"operation_id": operation_id, "action": action, "uid": uid, "at": now}
    if action in ("progress", "delete_progress"):
        if status == "closed":
            fail("Reabra a aplicação antes de alterar progressões.")
        # Never recalculate an application with preexisting untracked execution.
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
                validated.append({"id": key, "plantation_id": r["plantation"]["id"], "name": r["plantation"]["name"], "applied_area": float(n)})
            note = data.get("observations", "")
            if not isinstance(note, str) or len(note) > 2000:
                fail("Observações inválidas.")
            total = sum((area(i["applied_area"]) for i in validated), Decimal(0))
            progress.append({"id": operation_id, "source": "farmapplicacoes", "date": day.isoformat(), "created_at": now, "created_by": uid, "observations": note, "plantations": validated, "applied_area": float(total)})
        else:
            target = next((p for p in progress if p.get("id") == data.get("progress_id")), None)
            if not target:
                raise NotFound("Progressão não encontrada.")
            entry["deleted_progress"] = deepcopy(target)
            progress.remove(target)
        recompute(doc, now)
        doc["status"] = "sought"
    elif action in ("edit_plantations", "edit_inputs"):
        if status == "closed":
            fail("Reabra a aplicação antes de editar.")
        from .maintenance import edit_plantations, edit_inputs
        if action == "edit_plantations":
            edit_plantations(doc, data, now, entry)
        else:
            edit_inputs(doc, data, now, entry)
    elif action == "close":
        if status == "closed":
            fail("Aplicação já encerrada.")
        remaining = sum((area(r["sought_area"]) - area(r.get("applied_area", 0)) for r in doc["plantations"]), Decimal(0))
        if remaining > 0 and data.get("confirm_remaining") is not True:
            fail("Confirme o encerramento com área pendente.")
        doc["status"] = "closed"
        doc["closed_date"] = timezone.localdate().isoformat()
        entry["remaining_area"] = float(remaining)
    elif action == "reopen":
        if status != "closed":
            fail("Aplicação não está encerrada.")
        doc["status"] = "sought"
        doc["closed_date"] = None
    else:
        fail("Operação inválida.")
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
