"""Explicit fiscal staging; never posts inventory or calls FarmBox."""
import json
from uuid import uuid4
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from django.db import transaction, IntegrityError, connection
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from diamante.models import ProtheusIntegrationEvent, FarmStockReceipt, FarmStockReceiptItem, FarmWarehouse, Defensivo, FarmStockMovement, FarmStockBalance, FarmWarehouseProject
from .services import UNITS


def decimal_value(value, label, nullable=False):
    if value is None and nullable:
        return None
    try:
        n = Decimal(str(value))
        if not n.is_finite() or n < 0 or n >= Decimal("1000000000000") or n != n.quantize(Decimal("0.000001")):
            raise ValueError
        return n
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError(f"{label}: valor inválido.")


def code(value, label, limit):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValidationError(f"{label}: código ausente ou inválido.")
    return value.strip()


def normalize_item(row, index):
    if not isinstance(row, dict):
        raise ValidationError("Item fiscal inválido.")
    returned = row.get("retorno_parsed", row.get("retorno"))
    if isinstance(returned, str):
        try:
            returned = json.loads(returned)
        except ValueError:
            returned = {}
    if not isinstance(returned, dict) or row.get("sucesso") is not True:
        returned = {}
    fiscal_qty = decimal_value(row.get("nf_quantidade"), "Quantidade fiscal")
    if fiscal_qty <= 0:
        raise ValidationError("Quantidade fiscal deve ser positiva.")
    unit = returned.get("unit")
    unit = unit if unit in UNITS.values() else ""
    # Operational convention: the NF numeric quantity is the reference,
    # regardless of packaging unit or an external conversion/multiplier.
    expected = fiscal_qty
    return {
        "item_index": index,
        "protheus_code": code(row.get("produto"), "Produto", 80),
        "description": code(row.get("produto_desc"), "Descrição", 300),
        "fiscal_quantity": fiscal_qty,
        "fiscal_value": decimal_value(row.get("nf_valor"), "Valor fiscal", nullable=True),
        "expected_quantity": expected, "unit": unit,
        "source": row,
    }


def receipt_reference(item):
    """Older pending rows may have NULL reference; preserve explicit revisions."""
    return item.expected_quantity if item.expected_quantity is not None else (item.requested_quantity if item.requested_quantity is not None else item.fiscal_quantity)


def receipt_fiscal_unit(item):
    source = item.source if isinstance(item.source, dict) else {}
    for key in ("fiscal_unit", "nf_unidade", "unidade_fiscal", "unidade", "unit"):
        value = source.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    returned = source.get("retorno_parsed", source.get("retorno"))
    if isinstance(returned, str):
        try:
            returned = json.loads(returned)
        except ValueError:
            returned = {}
    if isinstance(returned, dict) and isinstance(returned.get("unit"), str):
        return returned["unit"] or item.unit
    return item.unit


def receipt_units_compatible(fiscal_unit, stock_unit):
    """Receipt quantities follow the registered stock unit; no package conversion."""
    return stock_unit in UNITS.values()


def suggest_product(item):
    source = item.source
    returned = source.get("retorno_parsed", source.get("retorno"))
    if isinstance(returned, str):
        try:
            returned = json.loads(returned)
        except ValueError:
            returned = {}
    if not isinstance(returned, dict) or source.get("sucesso") is not True:
        return None
    pid = returned.get("input_id")
    if type(pid) is not int or pid <= 0:
        return None
    products = Defensivo.objects.filter(id_farmbox=pid, ativo=True,
        unidade_medida__in=[k for k,v in UNITS.items() if receipt_units_compatible(item.unit, v)]).exclude(tipo="operacao")
    # Preserve exact-unit preference. Only fall back to the other unit if
    # the FarmBox ID maps unambiguously to one active product.
    matches = list(products.filter(unidade_medida__in=[k for k,v in UNITS.items() if v == item.unit])[:2])
    if matches:
        return matches[0] if len(matches) == 1 else None
    matches = list(products[:2])
    return matches[0] if len(matches) == 1 else None


def lock_fiscal_imports():
    # Serialize manual and callback staging in PostgreSQL, including absent rows.
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [741852963])


@transaction.atomic
def import_event(event, actor_uid):
    if event.event_type != "nf_received" or event.status != "completed":
        raise ValidationError("Selecione um evento de recebimento fiscal processado.")
    lock_fiscal_imports()
    if isinstance(event.payload, dict) and event.payload.get("source") == "manual_nfe_xml":
        raise ValidationError("XML manual já possui recebimento próprio.")
    payload = event.enriched_payload or event.payload
    if not isinstance(payload, dict) or not isinstance(payload.get("itens"), list) or not payload["itens"]:
        raise ValidationError("Evento sem itens fiscais válidos.")
    origin = code(payload.get("filial_origem"), "Origem", 40)
    groups = defaultdict(list)
    for index, row in enumerate(payload["itens"], 1):
        item = normalize_item(row, index)
        key = (
            code(row.get("nf_doc"), "NF", 80),
            code(row.get("nf_serie"), "Série", 20),
            origin,
            code(row.get("filial_destino"), "Filial destino", 20),
            code(row.get("armazem_destino"), "Armazém destino", 20),
        )
        groups[key].append(item)
    result = []
    for key, items in sorted(groups.items()):
        fields = dict(zip(("document", "series", "origin_branch", "destination_branch", "destination_storage"), key))
        document = key[0]
        if document.isascii() and document.isdigit():
            if FarmStockReceipt.objects.filter(document__regex=r"^0*" + str(int(document)) + r"$",
                    event__payload__source="manual_nfe_xml").exists():
                raise ValidationError("NF já importada por XML. Conciliação administrativa necessária.")
        # Cancellation is a tombstone for this fiscal identity. Existing sibling
        # destinations remain intact, but a replay cannot create a new receipt
        # under another destination or different zero-padding of the NF number.
        cancelled = FarmStockReceipt.objects.filter(source_type="fiscal", status="cancelled",
            series=key[1], origin_branch=key[2])
        if document.isascii() and document.isdigit():
            cancelled = cancelled.filter(document__regex=r"^0*" + str(int(document)) + r"$")
        else:
            cancelled = cancelled.filter(document=document)
        if cancelled.exists() and not FarmStockReceipt.objects.filter(**fields).exists():
            raise ValidationError("NF cancelada administrativamente. Não é permitido criar novo recebimento.")
        warehouse = FarmWarehouse.objects.filter(filial=key[3], armazem=key[4], active=True).first()
        receipt, created = FarmStockReceipt.objects.get_or_create(**fields, defaults={
            "event": event, "warehouse": warehouse,
            "status": "pending" if warehouse else "unassigned",
            "destination_audit": [{"actor": actor_uid, "at": timezone.now().isoformat(),
                "warehouse_id": warehouse.pk if warehouse else None, "action": "import"}],
        })
        if not created:
            if receipt.event_id != event.pk:
                raise ValidationError("Já existe recebimento desta NF vinculado a outro evento. Revise o reenvio administrativamente.")
            result.append(receipt)
            continue
        for data in items:
            item = FarmStockReceiptItem(receipt=receipt, **data)
            item.product = suggest_product(item)
            item.save()
        result.append(receipt)
    return result


def fiscal_cancellation_block_reason(receipt):
    """Only never-conferred fiscal receipts may be cancelled without a reversal."""
    if receipt.source_type != "fiscal" or not receipt.event_id:
        return "Somente recebimentos de notas fiscais podem ser cancelados nesta operação."
    if receipt.status == "cancelled":
        return "Recebimento já cancelado."
    if receipt.status not in ("pending", "unassigned"):
        return "Recebimento já conferido ou indisponível para cancelamento."
    if receipt.items.filter(Q(confirmed_at__isnull=False) | Q(movement_id__isnull=False)
                            | Q(received_quantity__isnull=False)).exists():
        return "Existe conferência ou movimentação vinculada. Não é permitido cancelar."
    if any(entry.get("action") in ("receipt_confirmation", "receipt_unit_1_to_1", "reopen", "reopen_item")
           for entry in (receipt.destination_audit or [])):
        return "Existe histórico de conferência ou estorno. Solicite revisão administrativa."
    return None


@transaction.atomic
def cancel_fiscal_receipt(event_id, receipt_id, actor_uid, reason):
    """Keep the event and lines immutable; remove the receipt from the pending queue."""
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ValidationError("Informe o motivo do cancelamento (até 1000 caracteres).")
    lock_fiscal_imports()
    receipt = FarmStockReceipt.objects.select_for_update().filter(
        pk=receipt_id, event_id=event_id, event__event_type="nf_received", source_type="fiscal").first()
    if receipt is None:
        raise ValidationError("Recebimento fiscal não encontrado neste evento.")
    blocked = fiscal_cancellation_block_reason(receipt)
    if blocked:
        raise ValidationError(blocked)
    receipt.destination_audit = [*(receipt.destination_audit or []), {
        "action": "cancel_fiscal_receipt", "actor": actor_uid, "at": timezone.now().isoformat(),
        "event_id": event_id, "receipt_id": receipt.pk, "warehouse_id": receipt.warehouse_id,
        "previous_status": receipt.status, "reason": reason.strip(),
    }]
    receipt.status = "cancelled"
    receipt.save(update_fields=["status", "destination_audit"])
    return receipt


@transaction.atomic
def redirect_receipt(receipt_id, warehouse_id, actor_uid, reason, permanent=False):
    receipt = FarmStockReceipt.objects.select_for_update().filter(pk=receipt_id).first()
    if not receipt:
        raise ValidationError("Recebimento não encontrado.")
    if receipt.status not in ("unassigned", "pending") or receipt.items.filter(confirmed_at__isnull=False).exists():
        raise ValidationError("Recebimento já conferido não pode ser redirecionado.")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ValidationError("Informe o motivo do direcionamento.")
    warehouse = FarmWarehouse.objects.select_for_update().filter(pk=warehouse_id, active=True).first()
    if warehouse is None:
        raise ValidationError("Almoxarifado ativo não encontrado.")
    if not FarmWarehouseProject.objects.filter(warehouse=warehouse, active=True,
            projeto__fazenda_id=warehouse.fazenda_id, projeto__farm_applicacoes_enabled=True).exists():
        raise ValidationError("Destino sem projeto ativo vinculado.")
    if permanent and receipt.source_type != "fiscal":
        raise ValidationError("Requisição não comprova vínculo fiscal permanente.")
    if permanent and receipt.event.payload.get("source") == "manual_nfe_xml":
        raise ValidationError("XML não comprova vínculo fiscal permanente.")
    if permanent:
        if (warehouse.filial or warehouse.armazem) and (warehouse.filial, warehouse.armazem) != (receipt.destination_branch, receipt.destination_storage):
            raise ValidationError("Almoxarifado já possui outro vínculo fiscal. Revise o cadastro.")
        if FarmWarehouse.objects.exclude(pk=warehouse.pk).filter(filial=receipt.destination_branch, armazem=receipt.destination_storage).exists():
            raise ValidationError("Destino fiscal já vinculado a outro almoxarifado.")
        try:
            with transaction.atomic():
                warehouse.filial = receipt.destination_branch
                warehouse.armazem = receipt.destination_storage
                warehouse.save(update_fields=["filial", "armazem"])
        except IntegrityError:
            raise ValidationError("Vínculo fiscal em conflito. Atualize e tente novamente.")
    receipt.destination_audit = [*receipt.destination_audit, {"actor": actor_uid,
        "at": timezone.now().isoformat(), "previous_warehouse_id": receipt.warehouse_id,
        "warehouse_id": warehouse.pk, "reason": reason.strip(), "action": "redirect", "permanent": permanent}]
    receipt.warehouse = warehouse
    receipt.status = "pending"
    receipt.save(update_fields=["warehouse", "status", "destination_audit"])
    return receipt


@transaction.atomic
def reopen_receipt(receipt_id, actor_uid, reason, expected_confirmations, *, item_id=None):
    """Reverse all confirmed lines, or one explicitly selected line, preserving history."""
    from .stock_bridge import pending_guard
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ValidationError("Informe a justificativa do estorno (até 1000 caracteres).")
    receipt = FarmStockReceipt.objects.select_for_update().filter(pk=receipt_id).first()
    if receipt is None or not receipt.warehouse_id:
        raise ValidationError("Recebimento sem destino válido.")
    confirmed = receipt.items.filter(confirmed_at__isnull=False)
    if item_id is not None:
        confirmed = confirmed.filter(pk=item_id)
    items = list(confirmed.order_by("pk"))
    if not items:
        raise ValidationError("Nenhum item conferido para estornar.")
    current = {str(i.pk): i.confirmed_at.isoformat() for i in items}
    if expected_confirmations != current:
        raise ValidationError("Conferência alterada. Atualize a NF antes de estornar.")
    warehouse = FarmWarehouse.objects.select_for_update().get(pk=receipt.warehouse_id)
    pending_guard(warehouse)
    audit = []
    for item in items:
        original = item.movement
        reversed_id = None
        if original:
            if (original.warehouse_id != warehouse.pk or original.kind != "entry"
                    or original.product_id != item.product_id or original.quantity != item.received_quantity
                    or FarmStockMovement.objects.filter(reverses=original).exists()):
                raise ValidationError("Movimentação fiscal inconsistente ou já estornada.")
            balance = FarmStockBalance.objects.filter(warehouse=warehouse, product_id=original.product_id).first()
            if balance is None or balance.unit != original.unit:
                raise ValidationError("Saldo físico inconsistente. Regularize antes do estorno.")
            result = balance.quantity - original.quantity
            if abs(result) >= Decimal("1000000000000"):
                raise ValidationError("Saldo fora do limite permitido.")
            balance.quantity = result
            balance.save(update_fields=["quantity", "updated_at"])
            reversal = FarmStockMovement.objects.create(warehouse=warehouse, projeto_id=original.projeto_id,
                product_id=original.product_id, unit=original.unit, kind="manual_reverse_out",
                quantity=original.quantity, balance_after=result, operation_id=uuid4(), actor_uid=actor_uid,
                movement_date=original.movement_date or timezone.localtime(original.created_at).date(),
                reverses=original, note=f"Estorno {'NF' if receipt.source_type == 'fiscal' else 'requisição'} {receipt.document} / item {item.item_index} — {reason.strip()}")
            reversed_id = reversal.pk
        elif item.received_quantity != 0:
            raise ValidationError("Item conferido sem movimentação correspondente.")
        audit.append({"item_id": item.pk, "product_id": item.product_id,
            "quantity": str(item.received_quantity), "confirmed_by": item.confirmed_by,
            "confirmed_at": item.confirmed_at.isoformat(), "note": item.note,
            "movement_id": item.movement_id, "reversal_id": reversed_id})
        item.movement = None
        item.received_quantity = None
        item.confirmed_by = ""
        item.confirmed_at = None
        item.note = ""
        fields = ["movement", "received_quantity", "confirmed_by", "confirmed_at", "note"]
        if item_id is not None and receipt.source_type == "fiscal":
            # Drop the previous manual product association. The normal fiscal
            # suggestion may be offered again, but must be physically reconfirmed.
            item.product = None
            fields.append("product")
        item.save(update_fields=fields)
    receipt.status = "partial" if receipt.items.filter(confirmed_at__isnull=False).exists() else "pending"
    receipt.destination_audit = [*receipt.destination_audit, {"action": "reopen_item" if item_id is not None else "reopen",
        "actor": actor_uid, "at": timezone.now().isoformat(), "warehouse_id": warehouse.pk,
        "reason": reason.strip(), "items": audit}]
    receipt.save(update_fields=["status", "destination_audit"])
    return receipt
