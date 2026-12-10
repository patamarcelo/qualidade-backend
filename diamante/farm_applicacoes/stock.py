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
            "operation_id": str(m.operation_id)}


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
    if not isinstance(note, str) or len(note) > 2000 or not note.strip():
        raise ValidationError("Informe uma justificativa de até 2000 caracteres.")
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
    return Response({"warehouse": {"id": warehouse.pk, "name": warehouse.name, "active": warehouse.active},
        "balances": [{"product_id": b.product_id, "product": b.product.produto,
            "category": b.product.get_tipo_display(), "unit": b.unit, "quantity": str(b.quantity)} for b in balances],
        "movements": [movement_data(m) for m in moves[:200]], "movement_limit": 200})


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def catalog(request, project_id, warehouse_id):
    scope(request, project_id, warehouse_id)
    products = Defensivo.objects.filter(ativo=True, unidade_medida__in=UNITS).order_by("produto")
    return Response({"products": [{"id": p.pk, "name": p.produto,
        "category": p.get_tipo_display(), "unit": UNITS[p.unidade_medida]} for p in products]})
