"""Atomic physical warehouse-to-warehouse transfers; no independent half-posting."""
from decimal import Decimal
from uuid import UUID, uuid5, NAMESPACE_URL
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.exceptions import ValidationError, PermissionDenied, NotFound
from rest_framework.response import Response
from diamante.models import FarmWarehouse, FarmWarehouseProject, FarmStockBalance, FarmStockMovement, Defensivo
from .management import authenticated_user, access
from .stock import linked_warehouse, quantity, effective_date
from .stock_bridge import pending_guard, ensure_stock_enabled
from .services import UNITS


def destination_ids(allowed):
    return FarmWarehouseProject.objects.filter(projeto_id__in=allowed.values("pk"), active=True,
        warehouse__active=True, warehouse__fazenda_id=F("projeto__fazenda_id")).values_list("warehouse_id", flat=True)


@api_view(["GET", "POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def transfer(request, project_id, warehouse_id):
    actor = authenticated_user(request)
    claims, allowed = access(request, actor)
    if claims.get("canManageFarmStock") is not True:
        raise PermissionDenied("Gestão de estoque não liberada.")
    if not allowed.filter(pk=project_id).exists() or linked_warehouse(warehouse_id, project_id, active=True) is None:
        raise NotFound("Almoxarifado de origem não encontrado.")
    destinations = destination_ids(allowed)
    if request.method == "GET":
        return Response({"warehouses": [{"id": w.pk, "name": w.name, "farm": w.fazenda.nome}
            for w in FarmWarehouse.objects.filter(pk__in=destinations).exclude(pk=warehouse_id)
                .select_related("fazenda").order_by("fazenda__nome", "name", "pk")]})
    try:
        dest = int(request.data.get("destination_id"))
        product_id = int(request.data.get("product_id"))
        op = UUID(str(request.data.get("operation_id")))
    except (TypeError, ValueError):
        raise ValidationError("Destino, produto ou identificador inválido.")
    if dest == warehouse_id:
        raise ValidationError("Origem e destino devem ser diferentes.")
    if not destinations.filter(warehouse_id=dest).exists():
        raise PermissionDenied("Almoxarifado de destino não autorizado.")
    n = quantity(request.data.get("quantity"))
    day = effective_date(request.data.get("movement_date")) or timezone.localdate()
    note = request.data.get("note", "")
    if not isinstance(note, str) or len(note) > 1000:
        raise ValidationError("Observação de até 1000 caracteres.")
    note = note.strip()
    with transaction.atomic():
        # Every transfer takes warehouse locks in one canonical order. All
        # other posting mechanisms also serialize on the warehouse row.
        warehouses = {w.pk:w for w in FarmWarehouse.objects.select_for_update()
            .filter(pk__in=[warehouse_id, dest], active=True).order_by("pk")}
        if len(warehouses) != 2 or linked_warehouse(warehouse_id, project_id, active=True) is None:
            raise ValidationError("Almoxarifado inativo ou não encontrado.")
        if not destination_ids(allowed).filter(warehouse_id=dest).exists():
            raise PermissionDenied("Almoxarifado de destino não autorizado.")
        source, target = warehouses[warehouse_id], warehouses[dest]
        in_op = uuid5(NAMESPACE_URL, "farm-stock-transfer-in:" + str(op))
        reference = "Transferência " + str(op)
        out_note = reference + " — saída" + (" — " + note if note else "")
        in_note = reference + " — entrada" + (" — " + note if note else "")
        old = FarmStockMovement.objects.filter(operation_id=op).first()
        if old:
            pair = FarmStockMovement.objects.filter(operation_id=in_op, transfer_id=op, kind="transfer_in").first()
            if (old.transfer_id != op or old.kind != "transfer_out" or
                (old.warehouse_id, old.product_id, old.quantity, old.actor_uid, old.movement_date, old.note) !=
                (warehouse_id, product_id, n, actor.uid, day, out_note) or not pair or
                (pair.warehouse_id, pair.product_id, pair.quantity, pair.actor_uid, pair.movement_date, pair.note) !=
                (dest, product_id, n, actor.uid, day, in_note)):
                raise ValidationError("Identificador já utilizado em outra operação.")
            return Response({"transfer_id": str(op), "source_id": warehouse_id, "destination_id": dest})
        for w in (source, target):
            pending_guard(w)
            ensure_stock_enabled(w)
        product = Defensivo.objects.filter(pk=product_id, ativo=True, unidade_medida__in=UNITS).exclude(tipo="operacao").first()
        if product is None:
            raise ValidationError("Produto ativo com unidade válida não encontrado.")
        unit = UNITS[product.unidade_medida]
        origin_balance = FarmStockBalance.objects.filter(warehouse=source, product=product).first()
        if origin_balance is None or origin_balance.unit != unit or origin_balance.quantity < n:
            raise ValidationError("Quantidade superior ao saldo disponível ou unidade divergente. Atualize o almoxarifado.")
        destination_balance, _ = FarmStockBalance.objects.get_or_create(warehouse=target, product=product, defaults={"unit": unit})
        if destination_balance.unit != unit:
            raise ValidationError("Unidade incompatível no destino.")
        if abs(destination_balance.quantity + n) >= Decimal("1000000000000"):
            raise ValidationError("Saldo de destino fora do limite permitido.")
        origin_balance.quantity -= n
        destination_balance.quantity += n
        for balance in (origin_balance, destination_balance):
            balance.save(update_fields=["quantity", "updated_at"])
        # Warehouse-level movements intentionally have no arbitrarily assigned AP/project.
        for w, balance, kind, movement_op, movement_note in (
            (source, origin_balance, "transfer_out", op, out_note),
            (target, destination_balance, "transfer_in", in_op, in_note),
        ):
            FarmStockMovement.objects.create(warehouse=w, product=product, unit=unit, kind=kind,
                quantity=n, balance_after=balance.quantity, operation_id=movement_op, transfer_id=op,
                actor_uid=actor.uid, movement_date=day, note=movement_note)
        return Response({"transfer_id": str(op), "source_id": warehouse_id, "destination_id": dest}, status=201)
