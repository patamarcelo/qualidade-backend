"""Internal application opening; no Farmbox API calls or sync changes."""
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from diamante.models import AppFarmboxIntegration, Defensivo, FarmApplicacoesSequence, Plantio, Projeto
from opscheckin.models import Manager
from qualidade_project.mongo_api import conect_mongo_db

UNITS = {"l_ha": "l", "kg_ha": "kg", "un_ha": "un"}
FORMULATIONS = {"liquido": "liquid", "solido": "solid", "unidade": "unity"}


def operational_id(obj, field="id_farmbox"):
    if obj is None:
        return None
    value = getattr(obj, field, None)
    return value if value is not None else obj.pk


def positive_decimal(value, label):
    try:
        result = Decimal(str(value))
        if not result.is_finite() or result <= 0:
            raise ValueError()
        return result
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError(f"{label}: informe um número positivo.")


def iso(value):
    return value.isoformat() if value is not None else None


def manager_snapshot(pk):
    manager = Manager.objects.filter(pk=pk, is_active=True).first()
    if manager is None:
        raise ValidationError("Responsável ou encarregado inválido.")
    return {"id": operational_id(manager, "id_responsavel_farmbox"),
            "name": manager.name, "username": "", "email": "", "crea": ""}


def default_storage_id(project_id):
    from diamante.models import FarmWarehouse
    pk = FarmWarehouse.objects.filter(project_links__projeto_id=project_id, project_links__active=True, project_links__is_default=True, active=True).values_list('pk', flat=True).first()
    return -pk if pk is not None else None


def plantation_snapshot(p):
    project, plot = p.talhao.fazenda, p.talhao
    variety = p.variedade
    culture = variety.cultura if variety else None
    farm_id = operational_id(project)
    farm_name = project.nome
    return {
        "id": operational_id(p),
        "variety_id": operational_id(variety),
        "planned_variety_id": operational_id(variety),
        "culture_id": operational_id(culture),
        "planned_culture_id": operational_id(culture),
        "state": "closed" if p.finalizado_colheita else ("active" if p.data_plantio else "planned"),
        "date": iso(p.data_plantio), "planned_date": iso(p.data_prevista_plantio),
        "emergence_date": iso(p.data_emergencia), "activation_date": iso(p.data_plantio),
        "area": float(p.area_colheita), "name": plot.id_talhao,
        "farm_name": farm_name,
        "closed_date": None,
        "variety_name": variety.variedade if variety else None,
        "planned_variety_name": variety.variedade if variety else None,
        "culture_name": culture.cultura if culture else None,
        "planned_culture_name": culture.cultura if culture else None,
        "culture_unit": None, "culture_unit_per_ha": None,
        "harvest_name": p.safra.safra, "cycle": p.ciclo.ciclo,
        "centroid": p.map_centro_id or plot.map_centro_id,
        "harvest_prediction_date": iso(p.data_prevista_colheita_real or p.data_prevista_colheita),
        "observations": p.observacao, "irrigated": None,
        "updated_at": iso(p.modificado), "productivity": None,
        "farm": {"id": farm_id, "name": farm_name, "cnpj_cpf": "", "ie": "", "city": None, "storage_id": default_storage_id(project.pk)},
        "plot": {"id": plot.pk, "name": plot.id_talhao, "farm_id": farm_id,
                 "area": float(plot.area_total), "updated_at": iso(plot.modificado),
                 "disabled_at": None, "geo_points": plot.map_geo_points or []},
        "harvest": {"id": operational_id(p.safra), "name": p.safra.safra,
                    "start_date": None, "end_date": None, "rain_start_date": None, "rain_end_date": None},
        "geo_points": p.map_geo_points or plot.map_geo_points or [],
    }


def build_document(data, application_id, code, plantations, products, responsible, charge):
    now = timezone.localtime().isoformat()
    total = sum((area for _, area in plantations), Decimal("0"))
    rows = [{"id": application_id * 1000 - i, "sought_area": float(area),
             "applied_area": 0, "updated_at": now, "plantation": plantation_snapshot(p)}
            for i, (p, area) in enumerate(plantations, 1)]
    inputs = []
    for i, (product, dose) in enumerate(products, 1):
        unit = product.unidade_medida
        inputs.append({
            "id": application_id * 1000 - 500 - i,
            "applied": 0, "consumed": 0, "updated_at": now, "position": i,
            "farm_estimated_applied": 0, "farm_estimated_dosage": 0,
            "farm_forecast_quantity": float(dose * total), "farm_net_withdrawn": 0, "farm_preview_dosage": None,
            "applied_unit": UNITS[unit], "applied_dosage_value": 0,
            "applied_dosage_unit": unit, "sought_dosage_value": float(dose),
            "sought_dosage_unit": unit, "sought_quantity": float(dose * total),
            "sought_quantity_unit": UNITS[unit], "cost_on_harvest": 0,
            "input": {"id": operational_id(product), "name": product.produto,
                      "formulation": FORMULATIONS.get(product.formulacao),
                      "input_type_name": product.get_tipo_display(),
                      "input_type_id": None, "manufacturer": None, "register": None, "updated_at": iso(product.modificado),
                      "dosage_unit": unit},
            "plantations_costs": [{"plantation_id": row["plantation"]["id"], "cost": 0}
                                  for row in rows],
        })
    return {"id": application_id, "code": code, "farmApplicacoes": True,
            "date": data["date"], "end_date": data["end_date"], "status": "sought",
            "closed_date": None, "created_at": now, "updated_at": now,
            "activity_type": None, "finisher": None, "mixer": None, "operator": None,
            "operation_type": "pulverization", "farm_schema_version": 2, "observations": data.get("observations") or "",
            "reopened_reference_id": None, "retroactive": False,
            "charge": charge, "responsible": responsible,
            "first_movimentation_date": None, "last_movimentation_date": None,
            "equipments": [], "plantations": rows, "inputs": inputs,
            "progresses": [], "input_movimentations": [], "farm_movement_sequence": 0,
            "farm_progress_sequence": 0, "farm_inputs_reconciled_at": None}


def open_internal_application(data):
    if not isinstance(data, dict):
        raise ValidationError("Informe os dados da aplicação.")
    try:
        start = date.fromisoformat(data["date"])
        end = date.fromisoformat(data["end_date"])
    except (KeyError, ValueError, TypeError):
        raise ValidationError("Datas inválidas; utilize AAAA-MM-DD.")
    if end < start:
        raise ValidationError("O prazo não pode anteceder a abertura.")
    if not isinstance(data.get("plantations"), list) or not data["plantations"]:
        raise ValidationError("Selecione pelo menos um plantio.")
    if not isinstance(data.get("inputs"), list) or not data["inputs"]:
        raise ValidationError("Selecione pelo menos um produto.")
    if len(data["plantations"]) >= 500 or len(data["inputs"]) >= 500:
        raise ValidationError("Limite de 499 parcelas e 499 produtos por aplicação.")
    plantations, products, seen = [], [], set()
    for item in data["plantations"]:
        if not isinstance(item, dict):
            raise ValidationError("Plantio inválido.")
        try:
            pk = int(item["plantio_id"])
        except (KeyError, ValueError, TypeError):
            raise ValidationError("Informe o ID interno do plantio.")
        p = Plantio.objects.select_related("talhao__fazenda", "safra", "ciclo", "variedade__cultura").filter(pk=pk, ativo=True, plantio_descontinuado=False, talhao_desativado=False).first()
        if p is None or pk in seen:
            raise ValidationError("Plantio inválido ou repetido.")
        seen.add(pk)
        area = positive_decimal(item.get("sought_area"), "Área")
        if area > p.area_colheita:
            raise ValidationError(f"Área solicitada superior à área do plantio {p.talhao.id_talhao}.")
        plantations.append((p, area))
    first = plantations[0][0]
    context = (first.talhao.fazenda_id, first.safra_id, first.ciclo_id)
    if any((p.talhao.fazenda_id, p.safra_id, p.ciclo_id) != context for p, _ in plantations):
        raise ValidationError("Selecione plantios do mesmo projeto, safra e ciclo.")
    if len({operational_id(p) for p, _ in plantations}) != len(plantations):
        raise ValidationError("Identificadores operacionais de plantios em conflito.")
    for item in data["inputs"]:
        if not isinstance(item, dict):
            raise ValidationError("Produto inválido.")
        try:
            pk = int(item["defensivo_id"])
        except (KeyError, ValueError, TypeError):
            raise ValidationError("Informe o ID interno do defensivo.")
        product = Defensivo.objects.filter(pk=pk, ativo=True).first()
        if product is None or product.unidade_medida not in UNITS:
            raise ValidationError("Produto ou unidade inválida.")
        if item.get("dosage_unity") != product.unidade_medida:
            raise ValidationError(f"Unidade de dosagem inválida para {product.produto}.")
        products.append((product, positive_decimal(item.get("dosage_value"), "Dosagem")))
    if len({operational_id(p) for p, _ in products}) != len(products):
        raise ValidationError("Produtos repetidos na aplicação.")
    try:
        responsible = manager_snapshot(int(data["responsible_id"]))
        charge = manager_snapshot(int(data["charge_id"]))
    except (KeyError, ValueError, TypeError):
        raise ValidationError("Informe responsável e encarregado.")
    collection = conect_mongo_db()[0]
    inserted_id = None
    try:
        with transaction.atomic():
            project = Projeto.objects.select_for_update().get(pk=context[0])
            if not project.farm_applicacoes_enabled:
                raise ValidationError("FarmApplicacoes não habilitado para este projeto.")
            # The existing integration PK supplies a unique positive sequence;
            # negative application IDs reserve a separate namespace from Farmbox.
            record = AppFarmboxIntegration.objects.create(provider="farmapplicacoes",
                                                           app_fazenda=project.nome)
            application_id = -record.pk
            sequence, _ = FarmApplicacoesSequence.objects.select_for_update().get_or_create(
                projeto=project, safra_id=context[1]
            )
            sequence.last_number += 1
            sequence.save(update_fields=["last_number"])
            code = f"AP{sequence.last_number}"
            if collection.find_one({"id": application_id}, {"_id": 1}):
                raise ValidationError("Identificador de aplicação já utilizado.")
            document = build_document(data, application_id, code, plantations, products, responsible, charge)
            record.app_nuumero = f"{code} - {products[0][0].produto}"
            record.app = document
            record.save(update_fields=["app_nuumero", "app", "modificado"])
            inserted_id = collection.insert_one(dict(document)).inserted_id
        return document
    except Exception:
        if inserted_id is not None:
            collection.delete_one({"_id": inserted_id, "farmApplicacoes": True})
        raise
    finally:
        collection.database.client.close()
