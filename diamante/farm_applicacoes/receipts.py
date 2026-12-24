"""Manual fiscal receipt pilot, scoped to authorized projects."""
from uuid import uuid4
from django.db import transaction
from django.db.models import Count, F, Q
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.exceptions import PermissionDenied, ValidationError, NotFound
from rest_framework.response import Response
from diamante.models import (FarmStockReceipt, FarmStockReceiptItem, FarmWarehouse,
    FarmWarehouseProject, ProtheusIntegrationEvent, Defensivo, Projeto)
from .management import authenticated_user, access, can_admin_fiscal_receipts
from .receipt_services import import_event, redirect_receipt, decimal_value, reopen_receipt, receipt_units_compatible, receipt_reference, receipt_fiscal_unit, suggest_product
from .stock import post_manual, linked_warehouse, effective_date
from .stock_bridge import ensure_stock_enabled
from .services import UNITS


def administrator(request):
    actor = authenticated_user(request)
    access(request, actor)
    if not can_admin_fiscal_receipts(actor):
        raise PermissionDenied("Operação exclusiva do superadministrador.")
    return actor


def serialize(receipt, admin=False):
    rows = []
    unit_audit = {(e.get("item_id"), e.get("confirmed_at")): e.get("stock_unit")
                  for e in (receipt.destination_audit or []) if e.get("action") == "receipt_unit_1_to_1"}
    date_audit = {(e.get("item_id"), e.get("confirmed_at")): e.get("movement_date")
                  for e in (receipt.destination_audit or []) if e.get("action") == "receipt_confirmation"}
    for item in sorted(receipt.items.all(), key=lambda i: (i.item_index, i.pk)):
        confirmed_at = item.confirmed_at.isoformat() if item.confirmed_at else None
        received_unit = None
        movement_day = None
        if confirmed_at:
            if item.movement_id:
                movement_day = (item.movement.movement_date or timezone.localtime(item.movement.created_at).date()).isoformat()
            else:
                movement_day = date_audit.get((item.pk, confirmed_at)) or timezone.localtime(item.confirmed_at).date().isoformat()
            received_unit = item.movement.unit if item.movement_id else (unit_audit.get((item.pk, confirmed_at)) or item.unit)
        product = item.product if item.product_id else (suggest_product(item) if not confirmed_at else None)
        rows.append({"id": item.pk, "code": item.protheus_code, "description": item.description,
            "item_index": item.item_index, "fiscal_quantity": str(item.fiscal_quantity) if item.fiscal_quantity is not None else None,
            "requested_quantity": str(item.requested_quantity) if item.requested_quantity is not None else None,
            "fiscal_unit": receipt_fiscal_unit(item),
            "expected_quantity": str(receipt_reference(item)) if not confirmed_at or item.expected_quantity is not None else None,
            "unit": item.unit, "product_id": product.pk if product else None, "product": product.produto if product else None,
            "received_quantity": str(item.received_quantity) if item.received_quantity is not None else None,
            "received_unit": received_unit, "movement_date": movement_day,
            "confirmed": item.confirmed_at is not None, "confirmed_at": item.confirmed_at.isoformat() if item.confirmed_at else None, "note": item.note})
    result = {"id": receipt.pk, "document": receipt.document, "series": receipt.series,
        "origin": receipt.origin_branch, "destination": receipt.destination_branch + "/" + receipt.destination_storage,
        "warehouse_id": receipt.warehouse_id, "warehouse": str(receipt.warehouse) if receipt.warehouse_id else None,
        "stock_enabled": bool(receipt.warehouse.stock_enabled_at) if receipt.warehouse_id else False,
        "status": receipt.status, "source_type": receipt.source_type, "request_note": receipt.request_note,
        "date": (receipt.event.received_at if receipt.event_id else receipt.created_at).isoformat(), "items": rows}
    if receipt.status == "cancelled":
        cancellation = next((entry for entry in reversed(receipt.destination_audit or [])
                             if entry.get("action") == "cancel_fiscal_receipt"), None)
        if cancellation:
            result["cancellation_reason"] = cancellation.get("reason")
            result["cancelled_at"] = cancellation.get("at")
    if admin:
        result["destination_audit"] = receipt.destination_audit
    return result


def queryset():
    return FarmStockReceipt.objects.select_related("warehouse__fazenda", "event").prefetch_related("items__product", "items__movement").order_by("-id")


@api_view(["GET", "POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def admin_receipts(request):
    actor = administrator(request)
    if request.method == "POST":
        event = ProtheusIntegrationEvent.objects.filter(pk=request.data.get("event_id"), event_type="nf_received").first()
        if event is None:
            raise NotFound("Evento fiscal não encontrado.")
        return Response({"receipts": [serialize(r, True) for r in import_event(event, actor.uid)]})
    document = request.query_params.get("document", "").strip()
    events = ProtheusIntegrationEvent.objects.filter(event_type="nf_received", status="completed")
    if document:
        events = events.filter(document__regex=r"^0*" + document.lstrip("0") + r"$") if document.isascii() and document.isdigit() and document.strip("0") else events.filter(document=document)
    else:
        events = events.filter(stock_receipts__isnull=True)
    return Response({"receipts": [serialize(r, True) for r in queryset()[:200]],
        "events": [{"id": e.pk, "document": e.document, "origin": e.origin_branch,
                    "date": e.received_at.isoformat()} for e in events.order_by("-pk")[:50]],
        "warehouses": [{"id": w.pk, "name": str(w)} for w in FarmWarehouse.objects.filter(active=True).select_related("fazenda").order_by("fazenda__nome", "name")]})


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def redirect(request, receipt_id):
    actor = administrator(request)
    return Response(serialize(redirect_receipt(receipt_id, request.data.get("warehouse_id"), actor.uid, request.data.get("reason"), request.data.get("permanent") is True), True))


def project_scope(request, project_id):
    actor = authenticated_user(request)
    claims, allowed = access(request, actor)
    if not allowed.filter(pk=project_id).exists():
        raise NotFound("Projeto não encontrado.")
    links = FarmWarehouseProject.objects.filter(projeto_id=project_id, active=True,
        warehouse__active=True, warehouse__fazenda_id=F("projeto__fazenda_id"))
    return actor, claims, links.values_list("warehouse_id", flat=True)


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def project_receipts(request, project_id):
    _, claims, warehouses = project_scope(request, project_id)
    rows = queryset().filter(warehouse_id__in=warehouses)
    warehouse_id = request.query_params.get("warehouse_id")
    if warehouse_id is not None:
        try:
            warehouse_id = int(warehouse_id)
        except (TypeError, ValueError):
            raise ValidationError("Almoxarifado inválido.")
        rows = rows.filter(warehouse_id=warehouse_id)
    view = request.query_params.get("view")
    if view == "pending":
        rows = rows.exclude(status__in=("received", "review", "cancelled"))
    elif view == "history":
        rows = rows.filter(status__in=("received", "review", "cancelled"))
    catalog = FarmWarehouse.objects.filter(pk__in=warehouses).select_related("fazenda").order_by("name", "pk")
    return Response({"receipts": [serialize(r) for r in rows[:200]],
                     "warehouses": [{"id": w.pk, "name": str(w)} for w in catalog],
                     "can_confirm": claims.get("canManageFarmStock") is True})


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def pending_report(request, project_id):
    """Unpaginated physical checklist, scoped to the current project/warehouse."""
    _, _, warehouses = project_scope(request, project_id)
    scope_name = Projeto.objects.get(pk=project_id).nome
    warehouse_id = request.query_params.get("warehouse_id")
    if warehouse_id is not None:
        try:
            warehouse_id = int(warehouse_id)
        except (TypeError, ValueError):
            raise ValidationError("Almoxarifado inválido.")
        if warehouse_id not in warehouses:
            raise NotFound("Almoxarifado não encontrado.")
        warehouses = [warehouse_id]
        scope_name = str(FarmWarehouse.objects.get(pk=warehouse_id))
    rows = queryset().filter(warehouse_id__in=warehouses, status__in=("pending", "partial")).order_by("warehouse_id", "created_at", "pk")
    # The report is independent of the 200-row UI limit and text search.
    result = []
    for receipt in rows:
        data = serialize(receipt)
        data["total_items"] = len(data["items"])
        data["confirmed_items"] = sum(1 for item in data["items"] if item["confirmed"])
        if data["confirmed_items"] < data["total_items"]:
            result.append(data)
    return Response({"scope": scope_name, "receipts": result})


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def confirm(request, project_id, receipt_id):
    actor, claims, warehouses = project_scope(request, project_id)
    if claims.get("canManageFarmStock") is not True:
        raise PermissionDenied("Gestão de estoque não liberada.")
    if request.data.get("confirm_physical") is not True:
        raise ValidationError("Confirme a conferência física.")
    # Older clients that omit a date retain the current-day behavior.
    movement_day = effective_date(request.data.get("movement_date")) or timezone.localdate()
    with transaction.atomic():
        receipt = FarmStockReceipt.objects.select_for_update().filter(pk=receipt_id, warehouse_id__in=warehouses).first()
        if receipt is None:
            raise NotFound("Recebimento não encontrado.")
        if request.data.get("warehouse_id") != receipt.warehouse_id:
            raise ValidationError("Destino alterado. Atualize a nota antes de confirmar.")
        warehouse = linked_warehouse(receipt.warehouse_id, project_id, lock=True, active=True)
        if warehouse is None:
            raise ValidationError("Almoxarifado ativo não encontrado.")
        ensure_stock_enabled(warehouse)
        if receipt.status not in ("pending", "partial", "review"):
            raise ValidationError("Recebimento indisponível para conferência.")
        # Cancellation handling is not automated in the pilot. Block known later cancellations.
        if receipt.source_type == "fiscal":
            cancellations = ProtheusIntegrationEvent.objects.filter(event_type="nf_deleted")
            if receipt.event.payload.get("source") == "manual_nfe_xml":
                from .nfe_xml import document_filter
                cancellations = cancellations.filter(document__regex=document_filter(receipt.document))
            else:
                cancellations = cancellations.filter(document=receipt.document,
                    origin_branch=receipt.origin_branch, received_at__gte=receipt.event.received_at)
            if cancellations.exists():
                raise ValidationError("Existe evento de cancelamento para esta NF. Solicite revisão administrativa.")
        item = receipt.items.filter(pk=request.data.get("item_id")).first()
        if item is None or item.confirmed_at is not None:
            raise ValidationError("Item inexistente ou já conferido.")
        product = Defensivo.objects.filter(pk=request.data.get("product_id"), ativo=True,
            unidade_medida__in=UNITS).exclude(tipo="operacao").first()
        if product is None:
            raise ValidationError("Defensivo inválido.")
        unit = UNITS[product.unidade_medida]
        if receipt.source_type == "requisition" and (item.product_id != product.pk or item.unit != unit):
            raise ValidationError("Produto ou unidade diferente da requisição. Solicite correção administrativa.")
        if not receipt_units_compatible(item.unit, unit):
            raise ValidationError("Unidade do defensivo inválida para estoque.")
        expected = receipt_reference(item)
        fiscal_unit = receipt_fiscal_unit(item)
        unit_mismatch = receipt.source_type == "fiscal" and (fiscal_unit.strip().lower() != unit or item.unit != unit)
        n = decimal_value(request.data.get("quantity"), "Quantidade recebida")
        if n > expected:
            raise ValidationError("Quantidade superior à fiscal exige revisão administrativa." if receipt.source_type == "fiscal" else "Quantidade superior à requisitada exige revisão administrativa.")
        note = request.data.get("note", "")
        if not isinstance(note, str) or len(note) > 1000 or (n != expected and not note.strip()):
            raise ValidationError("Informe a justificativa da divergência (até 1000 caracteres).")
        if n:
            movement = post_manual(warehouse.pk, project_id, {"kind": "entry",
                "operation_id": str(uuid4()), "product_id": product.pk, "quantity": str(n),
                "movement_date": movement_day.isoformat(),
                "note": (f"NF {receipt.document} / série {receipt.series}" if receipt.source_type == "fiscal" else f"Requisição {receipt.document}") + f" / item {item.item_index}"
                        + (f" — Regra 1:1 ({fiscal_unit[:30] or 'NF'} → {unit})" if unit_mismatch else "")
                        + (" — " + note.strip() if note.strip() else "")}, actor.uid)
            item.movement = movement
        item.product = product
        item.expected_quantity = expected
        item.received_quantity = n
        item.confirmed_by = actor.uid
        item.confirmed_at = timezone.now()
        item.note = note.strip()
        item.save(update_fields=["movement", "product", "expected_quantity", "received_quantity", "confirmed_by", "confirmed_at", "note"])
        if receipt.items.filter(confirmed_at__isnull=True).exists():
            receipt.status = "partial"
        elif receipt.items.exclude(received_quantity=F("expected_quantity")).exists():
            receipt.status = "review"
        else:
            receipt.status = "received"
        audit = list(receipt.destination_audit or [])
        audit.append({"action": "receipt_confirmation", "actor": actor.uid,
            "at": item.confirmed_at.isoformat(), "confirmed_at": item.confirmed_at.isoformat(),
            "item_id": item.pk, "product_id": product.pk, "stock_unit": unit,
            "movement_date": movement_day.isoformat(), "received_quantity": str(n),
            "movement_id": item.movement_id})
        if unit_mismatch:
            audit.append({
                "action": "receipt_unit_1_to_1", "actor": actor.uid, "at": item.confirmed_at.isoformat(),
                "confirmed_at": item.confirmed_at.isoformat(), "item_id": item.pk,
                "product_id": product.pk, "fiscal_unit": fiscal_unit, "stock_unit": unit,
                "expected_quantity": str(item.expected_quantity), "received_quantity": str(n),
                "movement_id": item.movement_id,
            })
        receipt.destination_audit = audit
        receipt.save(update_fields=["status", "destination_audit"])
        return Response(serialize(receipt))


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def revise_item(request, project_id, receipt_id):
    """Correct a staged physical reference, never convert automatically or rewrite the fiscal source."""
    actor, claims, warehouses = project_scope(request, project_id)
    if claims.get("canManageFarmStock") is not True or not can_admin_fiscal_receipts(actor):
        raise PermissionDenied("Revisão fiscal exclusiva do superadministrador com gestão de estoque.")
    if request.data.get("confirm_reference") is not True:
        raise ValidationError("Confirme a unidade e quantidade mediante conferência da NF e do produto.")
    reason = request.data.get("reason")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ValidationError("Informe a justificativa da revisão (até 1000 caracteres).")
    n = decimal_value(request.data.get("expected_quantity"), "Quantidade física esperada")
    if n <= 0:
        raise ValidationError("Quantidade física esperada deve ser positiva.")
    with transaction.atomic():
        receipt = FarmStockReceipt.objects.select_for_update().filter(pk=receipt_id, warehouse_id__in=warehouses).first()
        if receipt is None:
            raise NotFound("Recebimento não encontrado.")
        if request.data.get("warehouse_id") != receipt.warehouse_id:
            raise ValidationError("Destino alterado. Atualize a nota antes de revisar.")
        if receipt.source_type != "fiscal":
            raise ValidationError("Para corrigir uma requisição, remova o item pendente e gere outro.")
        if receipt.status not in ("pending", "partial"):
            raise ValidationError("Somente itens pendentes podem ser revisados.")
        item = receipt.items.filter(pk=request.data.get("item_id"), confirmed_at__isnull=True).first()
        if item is None:
            raise ValidationError("Item inexistente ou já conferido.")
        product = Defensivo.objects.filter(pk=request.data.get("product_id"), ativo=True,
            unidade_medida__in=UNITS).exclude(tipo="operacao").first()
        if product is None:
            raise ValidationError("Defensivo inválido.")
        unit = UNITS[product.unidade_medida]
        if request.data.get("unit") != unit:
            raise ValidationError("Unidade do produto alterada. Atualize o cadastro antes de revisar.")
        before = {"product_id": item.product_id, "unit": item.unit,
                  "expected_quantity": str(item.expected_quantity) if item.expected_quantity is not None else None}
        item.product = product
        item.unit = unit
        item.expected_quantity = n
        item.save(update_fields=["product", "unit", "expected_quantity"])
        receipt.destination_audit = (receipt.destination_audit or []) + [{
            "action": "revise_physical_reference", "actor": actor.uid, "at": timezone.now().isoformat(),
            "item_id": item.pk, "reason": reason.strip(), "before": before,
            "after": {"product_id": product.pk, "unit": unit, "expected_quantity": str(n)},
        }]
        receipt.save(update_fields=["destination_audit"])
        return Response(serialize(receipt))


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reopen(request, receipt_id):
    actor = administrator(request)
    if request.data.get("confirm_reverse") is not True:
        raise ValidationError("Confirme o estorno e a reabertura da NF.")
    return Response(serialize(reopen_receipt(receipt_id, actor.uid, request.data.get("reason"),
        request.data.get("expected_confirmations")), True))


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reopen_item(request, receipt_id, item_id):
    actor = administrator(request)
    if request.data.get("confirm_reverse") is not True:
        raise ValidationError("Confirme o estorno do item.")
    return Response(serialize(reopen_receipt(receipt_id, actor.uid, request.data.get("reason"),
        request.data.get("expected_confirmations"), item_id=item_id), True))


def accessible_warehouse_links(allowed):
    return FarmWarehouseProject.objects.filter(
        projeto_id__in=allowed.values("pk"), active=True,
        warehouse__active=True, warehouse__fazenda_id=F("projeto__fazenda_id"),
    )


def accessible_pending_receipts(allowed):
    """One receipt per physical destination, even for shared warehouses."""
    return FarmStockReceipt.objects.filter(
        warehouse_id__in=accessible_warehouse_links(allowed).values("warehouse_id"),
        status__in=("pending", "partial"))


def pending_receipt_summary(allowed):
    """Count physical receipts once globally, but expose them in every authorized linked project."""
    by_warehouse = {
        str(row["warehouse_id"]): row["total"]
        for row in accessible_pending_receipts(allowed).order_by().values("warehouse_id").annotate(total=Count("pk"))
    }
    project_warehouses = {}
    for project_id, warehouse_id in accessible_warehouse_links(allowed).order_by().values_list("projeto_id", "warehouse_id").distinct():
        project_warehouses.setdefault(str(project_id), []).append(str(warehouse_id))
    by_project = {
        project_id: sum(by_warehouse.get(warehouse_id, 0) for warehouse_id in warehouse_ids)
        for project_id, warehouse_ids in project_warehouses.items()
    }
    return {"count": sum(by_warehouse.values()), "by_project": by_project,
            "by_warehouse": by_warehouse, "project_warehouses": project_warehouses}


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def global_pending_count(request):
    _, allowed = access(request)
    return Response(pending_receipt_summary(allowed))


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def pending_count(request, project_id):
    _, _, warehouses = project_scope(request, project_id)
    return Response({"count": FarmStockReceipt.objects.filter(warehouse_id__in=warehouses,
        status__in=("pending", "partial")).count()})


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def xml_preview(request):
    administrator(request)
    from .nfe_xml import parse_xml, read_upload
    return Response(parse_xml(read_upload(request.FILES.get("xml"))))


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def xml_import(request):
    actor = administrator(request)
    from .nfe_xml import import_xml, read_upload
    if request.data.get("confirm") not in (True, "true"):
        raise ValidationError("Confirme o destino e a importação.")
    try:
        warehouse_id = int(request.data.get("warehouse_id"))
    except (TypeError, ValueError):
        raise ValidationError("Almoxarifado inválido.")
    receipt = import_xml(read_upload(request.FILES.get("xml")), warehouse_id,
        request.data.get("origin_branch"), request.data.get("reason"), actor.uid)
    return Response(serialize(receipt, True), status=201)
