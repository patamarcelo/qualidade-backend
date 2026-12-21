"""Physical stock ledger. Manual operations are atomic in PostgreSQL."""
from decimal import Decimal, InvalidOperation
from uuid import UUID, uuid5, NAMESPACE_URL
from datetime import date
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.db.models.functions import Coalesce, TruncDate
from rest_framework.exceptions import ValidationError, PermissionDenied, NotFound
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from diamante.models import FarmWarehouse, Defensivo, FarmStockBalance, FarmStockMovement, FarmStockPending, FarmWarehouseProject
from .services import UNITS
from .management import authenticated_user, access
from qualidade_project.mongo_api import conect_mongo_db
from django.utils.dateparse import parse_datetime
from django.utils import timezone
from .stock_bridge import pending_guard, finish
from .movements import is_operation

INCOMING = {"opening", "entry", "adjustment_in"}
OUTGOING = {"exit", "adjustment_out"}


def effective_date(value):
    if value is None:
        return None  # Retain compatibility with existing clients.
    try:
        day = date.fromisoformat(value)
        if day.isoformat() != value or day > timezone.localdate():
            raise ValueError()
        return day
    except (ValueError, TypeError):
        raise ValidationError("Informe uma data de movimentação válida, não futura (AAAA-MM-DD).")


def manual_editable(m):
    return (m.kind in INCOMING | OUTGOING and m.application_id is None
            and not m.reverses_id and not hasattr(m, "fiscal_receipt_item")
            and m.unit_cost is None and m.total_cost is None)


def quantity(value):
    try:
        n = Decimal(str(value))
        if not n.is_finite() or n <= 0 or n >= Decimal("1000000000000") or n != n.quantize(Decimal("0.000001")):
            raise ValueError()
        return n
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError("Informe quantidade positiva com até seis casas decimais.")


def linked_warehouse(warehouse_id, project_id, *, lock=False, active=False):
    qs = FarmWarehouse.objects.all()
    if lock:
        qs = qs.select_for_update()
    warehouse = qs.filter(pk=warehouse_id).first()
    if warehouse is None or (active and not warehouse.active):
        return None
    if not FarmWarehouseProject.objects.filter(warehouse=warehouse, projeto_id=project_id,
            projeto__fazenda_id=warehouse.fazenda_id, active=True).exists():
        return None
    return warehouse


def balance_queryset(warehouse):
    return FarmStockBalance.objects.filter(warehouse=warehouse).exclude(product__tipo="operacao").select_related("product").annotate(
        has_opening=Exists(FarmStockMovement.objects.filter(warehouse=warehouse, product_id=OuterRef("product_id"), kind="opening", reversal__isnull=True)))


def balance_data(b):
    return {"product_id": b.product_id, "product": b.product.produto,
            "category": b.product.get_tipo_display(), "unit": b.unit, "quantity": str(b.quantity),
            "has_opening": b.has_opening}


def mutation_data(warehouse, movement):
    # Current authoritative balance, including a retry of an older movement.
    movement = FarmStockMovement.objects.select_related("product", "projeto").annotate(
        is_reversed=Exists(FarmStockMovement.objects.filter(reverses_id=OuterRef("pk")))).get(pk=movement.pk)
    balance = balance_queryset(warehouse).filter(product_id=movement.product_id).first()
    return {"warehouse_id": warehouse.pk, "movement": movement_data(movement),
            "balance": balance_data(balance) if balance else None}


def movement_data(m):
    return {"id": m.pk, "product_id": m.product_id, "product": m.product.produto,
            "category": m.product.get_tipo_display(), "unit": m.unit, "kind": m.kind,
            "quantity": str(m.quantity), "balance_after": str(m.balance_after),
            "note": m.note, "actor_uid": m.actor_uid, "created_at": m.created_at.isoformat(),
            "movement_date": m.movement_date.isoformat() if m.movement_date else None,
            "can_edit": manual_editable(m) and m.projeto_id is not None and not getattr(m, "is_reversed", False),
            "operation_id": str(m.operation_id), "source": "stock", "affects_stock": True,
            "application": m.application_code or None, "project_id": m.projeto_id, "project": m.projeto.nome if m.projeto_id else None, "ap_movement_id": m.ap_movement_id,
            "reverses_id": m.reverses_id, "reversed": getattr(m, "is_reversed", False),
            "can_delete": m.kind in INCOMING | OUTGOING and m.application_id is None and not m.reverses_id and not getattr(m, "is_reversed", False) and not hasattr(m, "fiscal_receipt_item")}


@transaction.atomic
def post_manual(warehouse_id, project_id, data, actor_uid):
    # Serializing on warehouse also protects the first balance creation and opening.
    warehouse = linked_warehouse(warehouse_id, project_id, lock=True, active=True)
    if warehouse is None:
        raise NotFound("Almoxarifado ativo não encontrado.")
    pending_guard(warehouse)
    kind = data.get("kind")
    if kind not in INCOMING | OUTGOING:
        raise ValidationError("Tipo de movimentação inválido.")
    try:
        op = UUID(str(data.get("operation_id")))
        product_id = int(data.get("product_id"))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("Produto ou identificador da operação inválido.")
    n = quantity(data.get("quantity"))
    day = effective_date(data.get("movement_date"))
    note = data.get("note", "")
    if not isinstance(note, str) or len(note) > 2000:
        raise ValidationError("Observação deve ter até 2000 caracteres.")
    note = note.strip()
    old = FarmStockMovement.objects.filter(operation_id=op).select_related("product").first()
    if old:
        if (old.warehouse_id, old.projeto_id, old.product_id, old.kind, old.quantity, old.note, old.actor_uid, old.movement_date) != (warehouse_id, project_id, product_id, kind, n, note, actor_uid, day):
            raise ValidationError("Identificador já utilizado em outra operação.")
        return old
    product = Defensivo.objects.filter(pk=product_id, ativo=True).exclude(tipo="operacao").first()
    if product is None or product.unidade_medida not in UNITS:
        raise ValidationError("Produto ativo com unidade válida não encontrado.")
    unit = UNITS[product.unidade_medida]
    balance, created = FarmStockBalance.objects.get_or_create(warehouse=warehouse, product=product, defaults={"unit": unit})
    if balance.unit != unit:
        raise ValidationError("Unidade do produto divergente do saldo cadastrado.")
    if kind == "opening" and FarmStockMovement.objects.filter(warehouse=warehouse, product=product, kind="opening", reversal__isnull=True).exists():
        raise ValidationError("Saldo inicial já registrado; utilize ajuste ou entrada.")
    result = balance.quantity + (n if kind in INCOMING else -n)
    if abs(result) >= Decimal("1000000000000"):
        raise ValidationError("Saldo fora do limite permitido.")
    balance.quantity = result
    balance.save(update_fields=["quantity", "updated_at"])
    return FarmStockMovement.objects.create(warehouse=warehouse, projeto_id=project_id, product=product, unit=unit,
        kind=kind, quantity=n, balance_after=result, operation_id=op, actor_uid=actor_uid, note=note, movement_date=day)


def scope(request, project_id, warehouse_id):
    actor = authenticated_user(request)
    claims, projects = access(request, actor)
    if claims.get("canManageFarmStock") is not True:
        raise PermissionDenied("Gestão de estoque não liberada.")
    if not projects.filter(pk=project_id).exists():
        raise NotFound("Projeto não encontrado.")
    warehouse = linked_warehouse(warehouse_id, project_id)
    if warehouse is None:
        raise NotFound("Almoxarifado não encontrado.")
    return actor, warehouse


def application_history(warehouse):
    """Operational AP history, not a posting in the physical ledger."""
    storage = -warehouse.pk
    projects = dict(FarmWarehouseProject.objects.filter(warehouse=warehouse).values_list("projeto__nome", "projeto_id"))
    query = {"farmApplicacoes": True, "plantations.0.plantation.farm_name": {"$in": list(projects)},
             "input_movimentations.storage_id": storage}
    collection = conect_mongo_db()[0]
    result = []
    posted = set(FarmStockMovement.objects.filter(warehouse=warehouse, kind__in=("ap_exit", "ap_return")).values_list("application_id", "ap_movement_id"))
    try:
        docs = collection.find(query, {"_id": 0, "id": 1, "code": 1, "inputs.input": 1,
                                       "farm_removed_inputs.input": 1, "input_movimentations": 1, "plantations.plantation.farm_name": 1})
        for doc in docs:
            names = {row.get("plantation", {}).get("farm_name") for row in doc.get("plantations", [])}
            if len(names) != 1 or not names.issubset(projects):
                continue
            project = next(iter(names))
            products = {row["input"]["id"]: row["input"] for row in
                        doc.get("inputs", []) + doc.get("farm_removed_inputs", []) if row.get("input")}
            for m in doc.get("input_movimentations", []):
                if m.get("storage_id") != storage or m.get("kind") not in ("removed", "returned"):
                    continue
                if (doc["id"], m["id"]) in posted:
                    continue
                p = products.get(m.get("input_id"), {})
                if is_operation(p):
                    continue
                result.append({"id": "ap:" + str(doc["id"]) + ":" + str(m["id"]),
                    "product_id": None, "product": p.get("name") or str(m["input_id"]),
                    "category": p.get("input_type_name") or "", "unit": m["unit"],
                    "kind": "ap_exit" if m["kind"] == "removed" else "ap_return",
                    "quantity": str(m["value"]), "balance_after": None,
                    "note": "", "actor_uid": m.get("farm_uid"), "created_at": m["datetime"],
                    "application": doc.get("code"), "project": project, "project_id": projects[project], "source": "application", "affects_stock": False,
                    "stock_status": "historical" if not warehouse.stock_enabled_at or history_sort_key({"created_at": m["datetime"]}) < warehouse.stock_enabled_at.timestamp() else "pending"})
    finally:
        collection.database.client.close()
    return result


def history_sort_key(m):
    dt = parse_datetime(m.get("created_at") or "")
    if dt is None:
        return 0
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt)
    return dt.timestamp()


def effective_history_key(m):
    timestamp = history_sort_key(m)
    dt = parse_datetime(m.get("created_at") or "")
    if dt is not None and timezone.is_naive(dt):
        dt = timezone.make_aware(dt)
    day = m.get("movement_date") or (timezone.localtime(dt).date().isoformat() if dt else "")
    return day, timestamp


@api_view(["GET", "POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def stock(request, project_id, warehouse_id):
    actor, warehouse = scope(request, project_id, warehouse_id)
    if request.method == "POST":
        if not isinstance(request.data, dict):
            raise ValidationError("Informe os dados da movimentação.")
        m = post_manual(warehouse.pk, project_id, request.data, actor.uid)
        return Response(mutation_data(warehouse, m))
    balances = balance_queryset(warehouse).order_by("product__produto")
    moves = FarmStockMovement.objects.filter(warehouse=warehouse).exclude(product__tipo="operacao").select_related("product", "projeto").annotate(is_reversed=Exists(FarmStockMovement.objects.filter(reverses_id=OuterRef("pk"))))
    if request.query_params.get("product_id"):
        try:
            moves = moves.filter(product_id=int(request.query_params["product_id"]))
        except (TypeError, ValueError):
            raise ValidationError("Produto inválido.")
    moves = moves.annotate(effective_day=Coalesce("movement_date", TruncDate("created_at"))).order_by("-effective_day", "-created_at", "-id")
    history = [movement_data(m) for m in moves[:200]]
    history_error = False
    if not request.query_params.get("product_id"):
        try:
            history.extend(application_history(warehouse))
        except Exception:
            import logging
            logging.getLogger(__name__).exception("Unable to load application movement history")
            history_error = True
    history.sort(key=effective_history_key, reverse=True)
    _, allowed = access(request, actor)
    allowed_ids = set(allowed.values_list("pk", flat=True))
    for item in history:
        if item.get("project_id") is not None and item["project_id"] not in allowed_ids:
            if item["source"] == "application":
                from hashlib import sha256
                item["id"] = "restricted:" + sha256(item["id"].encode()).hexdigest()
            for key in ("application", "project", "project_id", "actor_uid", "ap_movement_id", "note", "operation_id"):
                item[key] = None
            item["can_delete"] = False
            item["can_edit"] = False
            item["restricted_project"] = True
    editable_projects = set(FarmWarehouseProject.objects.filter(warehouse=warehouse, active=True).values_list("projeto_id", flat=True))
    for item in history:
        item["can_edit"] = bool(item.get("can_edit") and warehouse.active and item.get("project_id") in editable_projects)
    pending = FarmStockPending.objects.filter(warehouse=warehouse, state="pending").first()
    links = FarmWarehouseProject.objects.filter(warehouse=warehouse, active=True)
    visible = links.filter(projeto_id__in=allowed_ids).values("projeto_id", "projeto__nome")
    return Response({"warehouse": {"id": warehouse.pk, "name": warehouse.name, "active": warehouse.active,
        "farm": warehouse.fazenda.nome, "filial": warehouse.filial, "armazem": warehouse.armazem,
        "shared": links.count() > 1, "projects": [{"id": p["projeto_id"], "name": p["projeto__nome"]} for p in visible],
        "stock_enabled_at": warehouse.stock_enabled_at.isoformat() if warehouse.stock_enabled_at else None},
        "pending": {"operation_id": str(pending.operation_id), "application": pending.application_code if pending.projeto_id in allowed_ids else None, "can_recover": pending.projeto_id in allowed_ids} if pending else None,
        "balances": [balance_data(b) for b in balances],
        "movements": history[:200], "movement_limit": 200, "application_history_error": history_error})


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def catalog(request, project_id, warehouse_id):
    scope(request, project_id, warehouse_id)
    products = Defensivo.objects.filter(ativo=True, unidade_medida__in=UNITS).exclude(tipo="operacao").order_by("produto")
    return Response({"products": [{"id": p.pk, "name": p.produto,
        "category": p.get_tipo_display(), "unit": UNITS[p.unidade_medida]} for p in products]})


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def activate(request, project_id, warehouse_id):
    actor, warehouse = scope(request, project_id, warehouse_id)
    if not isinstance(request.data, dict) or request.data.get("confirm_inventory") is not True:
        raise ValidationError("Confirme que os saldos cadastrados correspondem ao estoque físico atual.")
    with transaction.atomic():
        warehouse = linked_warehouse(warehouse.pk, project_id, lock=True, active=True)
        if warehouse is None:
            raise NotFound("Almoxarifado ativo não encontrado.")
        pending_guard(warehouse)
        if not warehouse.active:
            raise ValidationError("Almoxarifado inativo.")
        if not warehouse.stock_enabled_at:
            if not FarmStockBalance.objects.filter(warehouse=warehouse).exclude(product__tipo="operacao").exists():
                raise ValidationError("Cadastre o inventário inicial antes de ativar.")
            warehouse.stock_enabled_at = timezone.now()
            warehouse.save(update_fields=["stock_enabled_at"])
    return Response({"stock_enabled_at": warehouse.stock_enabled_at.isoformat()})


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def recover(request, project_id, warehouse_id):
    actor, warehouse = scope(request, project_id, warehouse_id)
    pending = FarmStockPending.objects.filter(warehouse=warehouse, state="pending").first()
    if not pending:
        return Response({"ok": True, "pending": False})
    _, allowed = access(request, actor)
    if not allowed.filter(pk=pending.projeto_id).exists():
        raise PermissionDenied("Recuperação exige acesso ao projeto original.")
    query = {"id": pending.application_id, "farmApplicacoes": True,
             "plantations.0.plantation.farm_name": pending.projeto.nome,
             "plantations": {"$not": {"$elemMatch": {"plantation.farm_name": {"$ne": pending.projeto.nome}}}}}
    collection = conect_mongo_db()[0]
    try:
        return Response(finish(collection, query, warehouse.pk, pending.operation_id))
    finally:
        collection.database.client.close()


@transaction.atomic
def reverse_manual(warehouse_id, project_id, movement_id, operation_id, actor_uid):
    warehouse = linked_warehouse(warehouse_id, project_id, lock=True)
    if warehouse is None:
        raise NotFound("Almoxarifado não encontrado.")
    pending_guard(warehouse)
    try:
        op = UUID(str(operation_id))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("Identificador da operação inválido.")
    original = FarmStockMovement.objects.filter(pk=movement_id, warehouse=warehouse).first()
    if original is None:
        raise NotFound("Movimentação não encontrada.")
    if hasattr(original, "fiscal_receipt_item"):
        raise ValidationError("Entrada fiscal vinculada a NF; solicite revisão administrativa.")
    if original.kind not in INCOMING | OUTGOING or original.application_id is not None or original.reverses_id:
        raise ValidationError("Somente lançamentos manuais podem ser excluídos aqui. Corrija retiradas e devoluções na AP.")
    existing = FarmStockMovement.objects.filter(reverses=original).first()
    if existing:
        return existing
    if FarmStockMovement.objects.filter(operation_id=op).exists():
        raise ValidationError("Identificador já utilizado em outra operação.")
    balance = FarmStockBalance.objects.filter(warehouse=warehouse, product=original.product).first()
    if balance is None or balance.unit != original.unit:
        raise ValidationError("Saldo físico inconsistente; regularize antes de estornar.")
    incoming = original.kind in INCOMING
    result = balance.quantity + (-original.quantity if incoming else original.quantity)
    if abs(result) >= Decimal("1000000000000"):
        raise ValidationError("Saldo fora do limite permitido.")
    balance.quantity = result
    balance.save(update_fields=["quantity", "updated_at"])
    return FarmStockMovement.objects.create(warehouse=warehouse, projeto_id=original.projeto_id, product=original.product,
        unit=original.unit, kind="manual_reverse_out" if incoming else "manual_reverse_in",
        quantity=original.quantity, balance_after=result, operation_id=op, actor_uid=actor_uid,
        reverses=original, note="Estorno do lançamento #" + str(original.pk) + " — " + original.get_kind_display())


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reverse(request, project_id, warehouse_id, movement_id):
    actor, warehouse = scope(request, project_id, warehouse_id)
    if not isinstance(request.data, dict) or request.data.get("confirm_delete") is not True:
        raise ValidationError("Confirme a exclusão do lançamento.")
    _, allowed = access(request, actor)
    original = FarmStockMovement.objects.filter(pk=movement_id, warehouse=warehouse).first()
    if original and original.projeto_id and not allowed.filter(pk=original.projeto_id).exists():
        raise PermissionDenied("Estorno exige acesso ao projeto original.")
    movement = reverse_manual(warehouse.pk, project_id, movement_id, request.data.get("operation_id"), actor.uid)
    return Response(mutation_data(warehouse, movement))


@transaction.atomic
def edit_manual(warehouse_id, project_id, movement_id, data, actor_uid, allowed):
    warehouse = linked_warehouse(warehouse_id, project_id, lock=True, active=True)
    if warehouse is None:
        raise NotFound("Almoxarifado ativo não encontrado.")
    pending_guard(warehouse)
    original = FarmStockMovement.objects.filter(pk=movement_id, warehouse=warehouse).first()
    if original is None:
        raise NotFound("Movimentação não encontrada.")
    if original.projeto_id not in allowed:
        raise PermissionDenied("Edição exige acesso ao projeto original.")
    if not manual_editable(original) or not original.projeto_id:
        raise ValidationError("Somente lançamentos manuais sem vínculo fiscal ou AP podem ser editados aqui.")
    if effective_date(data.get("movement_date")) is None:
        raise ValidationError("Informe a data efetiva da movimentação.")
    try:
        op = UUID(str(data.get("operation_id")))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("Identificador da operação inválido.")
    reverse_op = uuid5(NAMESPACE_URL, "farm-stock-edit:" + str(op))
    existing = FarmStockMovement.objects.filter(reverses=original).first()
    if existing:
        if existing.operation_id != reverse_op or not FarmStockMovement.objects.filter(operation_id=op).exists():
            raise ValidationError("O lançamento já foi estornado. Atualize o extrato.")
        # post_manual checks the full payload for idempotent retries.
        return post_manual(warehouse_id, original.projeto_id, data, actor_uid)
    if FarmStockMovement.objects.filter(operation_id__in=[op, reverse_op]).exists():
        raise ValidationError("Identificador já utilizado em outra operação.")
    reversal = reverse_manual(warehouse_id, project_id, original.pk, reverse_op, actor_uid)
    # A correction cancels the original on its effective day, not today's date.
    reversal.movement_date = original.movement_date or timezone.localtime(original.created_at).date()
    reversal.note = "Estorno para edição do lançamento #" + str(original.pk)
    reversal.save(update_fields=["movement_date", "note"])
    return post_manual(warehouse_id, original.projeto_id, data, actor_uid)


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def edit(request, project_id, warehouse_id, movement_id):
    actor, warehouse = scope(request, project_id, warehouse_id)
    if not isinstance(request.data, dict):
        raise ValidationError("Informe os dados da movimentação.")
    _, allowed = access(request, actor)
    movement = edit_manual(warehouse.pk, project_id, movement_id, request.data, actor.uid,
                           set(allowed.values_list("pk", flat=True)))
    return Response(mutation_data(warehouse, movement))
