"""Manual receiving requests, without fabricated fiscal events."""
from uuid import UUID
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.exceptions import ValidationError, NotFound
from rest_framework.response import Response
from diamante.models import FarmStockReceipt, FarmStockReceiptItem, FarmWarehouse, FarmWarehouseProject, Defensivo
from .receipts import administrator, serialize, queryset
from .stock import quantity
from .services import UNITS


def available_warehouses():
    links = FarmWarehouseProject.objects.filter(active=True, projeto__farm_applicacoes_enabled=True,
        warehouse__active=True, warehouse__fazenda_id=F("projeto__fazenda_id"))
    return FarmWarehouse.objects.filter(pk__in=links.values("warehouse_id")).select_related("fazenda").order_by("fazenda__nome", "name", "pk")


@api_view(["GET", "POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def requisitions(request):
    actor = administrator(request)
    if request.method == "GET":
        return Response({"warehouses": [{"id": w.pk, "name": str(w)} for w in available_warehouses()],
            "products": [{"id": p.pk, "name": p.produto, "unit": UNITS[p.unidade_medida], "category": p.get_tipo_display()}
                for p in Defensivo.objects.filter(ativo=True, unidade_medida__in=UNITS).exclude(tipo="operacao").order_by("produto")]})
    try:
        operation = UUID(str(request.data.get("operation_id")))
        warehouse_id = int(request.data.get("warehouse_id"))
    except (ValueError, TypeError):
        raise ValidationError("Identificador ou destino inválido.")
    note = request.data.get("note", "")
    rows = request.data.get("items")
    if not isinstance(note, str) or len(note) > 1000 or not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        raise ValidationError("Informe de 1 a 100 produtos e uma observação de até 1000 caracteres.")
    items = {}
    for row in rows:
        try:
            product_id = int(row["product_id"])
            if product_id in items:
                raise ValidationError("Produto repetido na requisição.")
            items[product_id] = quantity(row["quantity"])
        except (TypeError, ValueError, KeyError):
            raise ValidationError("Produto ou quantidade inválida.")
    with transaction.atomic():
        warehouse = available_warehouses().filter(pk=warehouse_id).first()
        if warehouse is None:
            raise ValidationError("Selecione um almoxarifado ativo vinculado a projeto.")
        FarmWarehouse.objects.select_for_update().get(pk=warehouse.pk)
        if not available_warehouses().filter(pk=warehouse_id).exists():
            raise ValidationError("Almoxarifado de destino indisponível.")
        old = FarmStockReceipt.objects.filter(request_id=operation).first()
        signature = {"warehouse_id": warehouse_id, "note": note.strip(), "items": {str(k): format(v.normalize(), "f") for k,v in items.items()}}
        if old:
            if old.created_by != actor.uid or not any(a.get("action") == "create_requisition" and a.get("request") == signature for a in old.destination_audit):
                raise ValidationError("Identificador já utilizado em outra requisição.")
            return Response(serialize(queryset().get(pk=old.pk), True))
        products = Defensivo.objects.filter(pk__in=items, ativo=True, unidade_medida__in=UNITS).exclude(tipo="operacao").in_bulk()
        if len(products) != len(items):
            raise ValidationError("Um ou mais produtos não estão disponíveis.")
        receipt = FarmStockReceipt.objects.create(source_type="requisition", request_id=operation,
            created_by=actor.uid, request_note=note.strip(), warehouse=warehouse, document=str(operation),
            series="", origin_branch="", destination_branch="", destination_storage="", status="pending",
            destination_audit=[{"action":"create_requisition", "actor":actor.uid, "at":timezone.now().isoformat(), "request":signature}])
        receipt.document = "REQ-" + timezone.localtime(receipt.created_at).strftime("%Y%m%d-%H%M") + "-" + str(receipt.pk)
        receipt.save(update_fields=["document"])
        FarmStockReceiptItem.objects.bulk_create([
            FarmStockReceiptItem(receipt=receipt, item_index=index, protheus_code="", description=products[pid].produto,
                requested_quantity=n, expected_quantity=n, unit=UNITS[products[pid].unidade_medida], product=products[pid])
            for index, (pid, n) in enumerate(items.items(), 1)])
        return Response(serialize(queryset().get(pk=receipt.pk), True), status=201)


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def remove_item(request, receipt_id, item_id):
    actor = administrator(request)
    reason = request.data.get("reason", "")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ValidationError("Informe o motivo da remoção (até 1000 caracteres).")
    with transaction.atomic():
        receipt = FarmStockReceipt.objects.select_for_update().filter(pk=receipt_id, source_type="requisition").first()
        if receipt is None:
            raise NotFound("Requisição não encontrada.")
        item = receipt.items.filter(pk=item_id).first()
        if item is None:
            if any(a.get("action") == "remove_requisition_item" and a.get("item_id") == item_id for a in receipt.destination_audit):
                return Response(serialize(queryset().get(pk=receipt.pk), True))
            raise NotFound("Item não encontrado.")
        if receipt.status not in ("pending", "partial") or item.confirmed_at or item.movement_id:
            raise ValidationError("Somente produtos ainda não conferidos podem ser removidos. Estorne antes, se necessário.")
        receipt.destination_audit = [*receipt.destination_audit, {"action":"remove_requisition_item", "actor":actor.uid,
            "at":timezone.now().isoformat(), "reason":reason.strip(), "item_id":item.pk, "product_id":item.product_id,
            "description":item.description, "quantity":str(item.requested_quantity), "unit":item.unit}]
        item.delete()
        if not receipt.items.exists():
            receipt.status = "cancelled"
        elif receipt.items.filter(confirmed_at__isnull=True).exists():
            receipt.status = "partial" if receipt.items.filter(confirmed_at__isnull=False).exists() else "pending"
        else:
            receipt.status = "review" if receipt.items.exclude(received_quantity=F("expected_quantity")).exists() else "received"
        receipt.save(update_fields=["status", "destination_audit"])
        return Response(serialize(queryset().get(pk=receipt.pk), True))
