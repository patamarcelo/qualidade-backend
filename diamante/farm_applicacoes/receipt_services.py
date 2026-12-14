"""Explicit fiscal staging; never posts inventory or calls FarmBox."""
import json
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from diamante.models import FarmStockReceipt, FarmStockReceiptItem, FarmWarehouse, Defensivo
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
    expected = None
    if unit and returned.get("quantity") is not None:
        n = decimal_value(returned["quantity"], "Quantidade FarmBox")
        if n == fiscal_qty:
            expected = n
    return {
        "item_index": index,
        "protheus_code": code(row.get("produto"), "Produto", 80),
        "description": code(row.get("produto_desc"), "Descrição", 300),
        "fiscal_quantity": fiscal_qty,
        "fiscal_value": decimal_value(row.get("nf_valor"), "Valor fiscal", nullable=True),
        "expected_quantity": expected, "unit": unit,
        "source": row,
    }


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
    if type(pid) is not int or pid <= 0 or not item.unit:
        return None
    candidates = Defensivo.objects.filter(id_farmbox=pid, ativo=True,
        unidade_medida__in=[k for k,v in UNITS.items() if v == item.unit]).exclude(tipo="operacao")
    matches = list(candidates[:2])
    return matches[0] if len(matches) == 1 else None


@transaction.atomic
def import_event(event, actor_uid):
    if event.event_type != "nf_received" or event.status != "completed":
        raise ValidationError("Selecione um evento de recebimento fiscal processado.")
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


@transaction.atomic
def redirect_receipt(receipt_id, warehouse_id, actor_uid, reason):
    receipt = FarmStockReceipt.objects.select_for_update().filter(pk=receipt_id).first()
    if not receipt:
        raise ValidationError("Recebimento não encontrado.")
    if receipt.status not in ("unassigned", "pending") or receipt.items.filter(confirmed_at__isnull=False).exists():
        raise ValidationError("Recebimento já conferido não pode ser redirecionado.")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ValidationError("Informe o motivo do direcionamento.")
    warehouse = FarmWarehouse.objects.filter(pk=warehouse_id, active=True).first()
    if warehouse is None:
        raise ValidationError("Almoxarifado ativo não encontrado.")
    receipt.destination_audit = [*receipt.destination_audit, {"actor": actor_uid,
        "at": timezone.now().isoformat(), "previous_warehouse_id": receipt.warehouse_id,
        "warehouse_id": warehouse.pk, "reason": reason.strip(), "action": "redirect"}]
    receipt.warehouse = warehouse
    receipt.status = "pending"
    receipt.save(update_fields=["warehouse", "status", "destination_audit"])
    return receipt
