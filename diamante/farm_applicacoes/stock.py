"""Physical stock ledger. Manual operations are atomic in PostgreSQL."""
from decimal import Decimal, InvalidOperation
from uuid import UUID
from django.db import transaction
from rest_framework.exceptions import ValidationError, PermissionDenied, NotFound
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from diamante.models import FarmWarehouse, Defensivo, FarmStockBalance, FarmStockMovement
from .services import UNITS
from .management import authenticated_user, access
from qualidade_project.mongo_api import conect_mongo_db
from django.utils.dateparse import parse_datetime
from django.utils import timezone

INCOMING = {"opening", "entry", "adjustment_in"}
OUTGOING = {"exit", "adjustment_out"}


def quantity(value):
    try:
        n = Decimal(str(value))
        if not n.is_finite() or n <= 0 or n >= Decimal("1000000000000") or n != n.quantize(Decimal("0.000001")):
            raise ValueError()
        return n
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError("Informe quantidade positiva com até seis casas decimais.")


def movement_data(m):
    return {"id": m.pk, "product_id": m.product_id, "product": m.product.produto,
            "category": m.product.get_tipo_display(), "unit": m.unit, "kind": m.kind,
            "quantity": str(m.quantity), "balance_after": str(m.balance_after),
            "note": m.note, "actor_uid": m.actor_uid, "created_at": m.created_at.isoformat(),
            "operation_id": str(m.operation_id), "source": "stock", "affects_stock": True}


@transaction.atomic
def post_manual(warehouse_id, project_id, data, actor_uid):
    # Serializing on warehouse also protects the first balance creation and opening.
    warehouse = FarmWarehouse.objects.select_for_update().filter(pk=warehouse_id, projeto_id=project_id, active=True).first()
    if warehouse is None:
        raise NotFound("Almoxarifado ativo não encontrado.")
    kind = data.get("kind")
    if kind not in INCOMING | OUTGOING:
        raise ValidationError("Tipo de movimentação inválido.")
    try:
        op = UUID(str(data.get("operation_id")))
        product_id = int(data.get("product_id"))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("Produto ou identificador da operação inválido.")
    n = quantity(data.get("quantity"))
    note = data.get("note", "")
    if not isinstance(note, str) or len(note) > 2000:
        raise ValidationError("Observação deve ter até 2000 caracteres.")
    note = note.strip()
    old = FarmStockMovement.objects.filter(operation_id=op).select_related("product").first()
    if old:
        if (old.warehouse_id, old.product_id, old.kind, old.quantity, old.note, old.actor_uid) != (warehouse_id, product_id, kind, n, note, actor_uid):
            raise ValidationError("Identificador já utilizado em outra operação.")
        return old
    product = Defensivo.objects.filter(pk=product_id, ativo=True).first()
    if product is None or product.unidade_medida not in UNITS:
        raise ValidationError("Produto ativo com unidade válida não encontrado.")
    unit = UNITS[product.unidade_medida]
    balance, created = FarmStockBalance.objects.get_or_create(warehouse=warehouse, product=product, defaults={"unit": unit})
    if balance.unit != unit:
        raise ValidationError("Unidade do produto divergente do saldo cadastrado.")
    if kind == "opening" and not created:
        raise ValidationError("Saldo inicial já registrado; utilize ajuste ou entrada.")
    result = balance.quantity + (n if kind in INCOMING else -n)
    if result < 0:
        raise ValidationError("Saldo físico insuficiente.")
    if result >= Decimal("1000000000000"):
        raise ValidationError("Saldo acima do limite permitido.")
    balance.quantity = result
    balance.save(update_fields=["quantity", "updated_at"])
    return FarmStockMovement.objects.create(warehouse=warehouse, product=product, unit=unit,
        kind=kind, quantity=n, balance_after=result, operation_id=op, actor_uid=actor_uid, note=note)


def scope(request, project_id, warehouse_id):
    actor = authenticated_user(request)
    claims, projects = access(request, actor)
    if claims.get("canManageFarmStock") is not True:
        raise PermissionDenied("Gestão de estoque não liberada.")
    if not projects.filter(pk=project_id).exists():
        raise NotFound("Projeto não encontrado.")
    warehouse = FarmWarehouse.objects.filter(pk=warehouse_id, projeto_id=project_id).first()
    if warehouse is None:
        raise NotFound("Almoxarifado não encontrado.")
    return actor, warehouse


def application_history(warehouse):
    """Operational AP history, not a posting in the physical ledger."""
    storage = -warehouse.pk
    project = warehouse.projeto.nome
    query = {"farmApplicacoes": True, "plantations.0.plantation.farm_name": project,
             "plantations": {"$not": {"$elemMatch": {"plantation.farm_name": {"$ne": project}}}},
             "input_movimentations.storage_id": storage}
    collection = conect_mongo_db()[0]
    result = []
    try:
        docs = collection.find(query, {"_id": 0, "id": 1, "code": 1, "inputs.input": 1,
                                       "farm_removed_inputs.input": 1, "input_movimentations": 1})
        for doc in docs:
            products = {row["input"]["id"]: row["input"] for row in
                        doc.get("inputs", []) + doc.get("farm_removed_inputs", []) if row.get("input")}
            for m in doc.get("input_movimentations", []):
                if m.get("storage_id") != storage or m.get("kind") not in ("removed", "returned"):
                    continue
                p = products.get(m.get("input_id"), {})
                result.append({"id": "ap:" + str(doc["id"]) + ":" + str(m["id"]),
                    "product_id": None, "product": p.get("name") or str(m["input_id"]),
                    "category": p.get("input_type_name") or "", "unit": m["unit"],
                    "kind": "ap_exit" if m["kind"] == "removed" else "ap_return",
                    "quantity": str(m["value"]), "balance_after": None,
                    "note": "", "actor_uid": m.get("farm_uid"), "created_at": m["datetime"],
                    "application": doc.get("code"), "source": "application", "affects_stock": False})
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


@api_view(["GET", "POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def stock(request, project_id, warehouse_id):
    actor, warehouse = scope(request, project_id, warehouse_id)
    if request.method == "POST":
        if not isinstance(request.data, dict):
            raise ValidationError("Informe os dados da movimentação.")
        m = post_manual(warehouse.pk, project_id, request.data, actor.uid)
        return Response({"movement": movement_data(m)})
    balances = FarmStockBalance.objects.filter(warehouse=warehouse).select_related("product").order_by("product__produto")
    moves = FarmStockMovement.objects.filter(warehouse=warehouse).select_related("product")
    if request.query_params.get("product_id"):
        try:
            moves = moves.filter(product_id=int(request.query_params["product_id"]))
        except (TypeError, ValueError):
            raise ValidationError("Produto inválido.")
    history = [movement_data(m) for m in moves[:200]]
    history_error = False
    if not request.query_params.get("product_id"):
        try:
            history.extend(application_history(warehouse))
        except Exception:
            import logging
            logging.getLogger(__name__).exception("Unable to load application movement history")
            history_error = True
    history.sort(key=history_sort_key, reverse=True)
    return Response({"warehouse": {"id": warehouse.pk, "name": warehouse.name, "active": warehouse.active},
        "balances": [{"product_id": b.product_id, "product": b.product.produto,
            "category": b.product.get_tipo_display(), "unit": b.unit, "quantity": str(b.quantity)} for b in balances],
        "movements": history[:200], "movement_limit": 200, "application_history_error": history_error})


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def catalog(request, project_id, warehouse_id):
    scope(request, project_id, warehouse_id)
    products = Defensivo.objects.filter(ativo=True, unidade_medida__in=UNITS).order_by("produto")
    return Response({"products": [{"id": p.pk, "name": p.produto,
        "category": p.get_tipo_display(), "unit": UNITS[p.unidade_medida]} for p in products]})
