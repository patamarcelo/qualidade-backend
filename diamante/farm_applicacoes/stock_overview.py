"""Read-only physical stock overview. Scope and deduplication are enforced server-side."""
from datetime import date
from decimal import Decimal
from django.db.models import Exists, F, OuterRef, Q, Sum
from django.db.models.functions import Coalesce, TruncDate
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from diamante.models import Defensivo, FarmWarehouse, FarmWarehouseProject, FarmStockBalance, FarmStockMovement
from .management import access


PAGE_SIZE = 100


def selection(raw, allowed, label):
    if raw is None:
        return set(allowed)
    if raw == "":
        return set()
    try:
        ids = {int(value) for value in raw.split(",")}
        if any(value <= 0 for value in ids):
            raise ValueError()
    except (TypeError, ValueError):
        raise ValidationError(f"{label}: seleção inválida.")
    if not ids.issubset(allowed):
        raise PermissionDenied(f"{label}: seleção não autorizada.")
    return ids


def date_filter(raw):
    if not raw:
        return None
    try:
        value = date.fromisoformat(raw)
        if value.isoformat() != raw:
            raise ValueError()
        return value
    except (TypeError, ValueError):
        raise ValidationError("Data inválida. Utilize AAAA-MM-DD.")


def aggregate_balances(rows):
    """Each row is one unique warehouse/product/unit; Decimal preserves exact totals."""
    totals = {}
    for row in rows:
        key = row["product_id"], row["unit"]
        if key not in totals:
            totals[key] = {"product_id": key[0], "unit": key[1], "product": row["product__produto"],
                           "category_code": row["product__tipo"], "quantity": Decimal(0), "locations": []}
        result = totals[key]
        quantity = row["quantity"]
        result["quantity"] += quantity
        result["locations"].append({"warehouse_id": row["warehouse_id"], "quantity": str(quantity)})
    for result in totals.values():
        result["quantity"] = str(result["quantity"])
    return list(totals.values())


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def consolidated(request):
    claims, allowed = access(request)
    if claims.get("canManageFarmStock") is not True:
        raise PermissionDenied("Gestão de estoque não liberada.")
    allowed_ids = set(allowed.values_list("pk", flat=True))
    farms = list(allowed.order_by().values("fazenda_id", "fazenda__nome").distinct())
    farms = sorted([{"id": f["fazenda_id"], "name": f["fazenda__nome"]} for f in farms], key=lambda f: (f["name"].casefold(), f["id"]))
    farm_ids = selection(request.query_params.get("farm_ids"), {f["id"] for f in farms}, "Fazendas")
    # A physical warehouse is included once even if many authorized projects use it.
    wh_ids = FarmWarehouseProject.objects.filter(projeto_id__in=allowed_ids, active=True,
        warehouse__fazenda_id=F("projeto__fazenda_id")).values_list("warehouse_id", flat=True).distinct()
    warehouses = list(FarmWarehouse.objects.filter(pk__in=wh_ids).select_related("fazenda").order_by("fazenda__nome", "name", "pk"))
    warehouse_ids = selection(request.query_params.get("warehouse_ids"), {w.pk for w in warehouses}, "Almoxarifados")
    chosen = [w for w in warehouses if w.fazenda_id in farm_ids and w.pk in warehouse_ids]
    ids = [w.pk for w in chosen]
    meta = {w.pk: {"id": w.pk, "name": w.name, "farm_id": w.fazenda_id, "farm": w.fazenda.nome, "active": w.active} for w in warehouses}
    categories = dict(Defensivo._meta.get_field("tipo").flatchoices)
    categories.pop("operacao", None)
    q = request.query_params.get("q", "").strip()[:200]
    category = request.query_params.get("category", "").strip()
    if category and category not in categories:
        raise ValidationError("Categoria inválida.")
    start = date_filter(request.query_params.get("start_date"))
    end = date_filter(request.query_params.get("end_date"))
    if start and end and start > end:
        raise ValidationError("Data inicial superior à data final.")
    try:
        page = int(request.query_params.get("page", "1"))
        if page < 1 or page > 1000000:
            raise ValueError()
    except (TypeError, ValueError):
        raise ValidationError("Página inválida.")
    filters = {}
    if q:
        filters["product__produto__icontains"] = q
    if category:
        filters["product__tipo"] = category
    balances = FarmStockBalance.objects.filter(warehouse_id__in=ids, **filters).exclude(product__tipo="operacao")
    rows = balances.order_by("product__produto", "product_id", "unit", "warehouse_id").values(
        "warehouse_id", "product_id", "product__produto", "product__tipo", "unit").annotate(quantity=Sum("quantity"))
    result = [item for item in aggregate_balances(rows) if Decimal(item["quantity"]) != 0]
    for item in result:
        item["category"] = categories.get(item["category_code"], item["category_code"])
    # The physical balance belongs to the warehouse, but the extract is scoped
    # to authorized projects and warehouse-level (unassigned) movements only.
    moves = FarmStockMovement.objects.filter(warehouse_id__in=ids, **filters).filter(
        Q(projeto_id__in=allowed_ids) | Q(projeto__isnull=True)).exclude(product__tipo="operacao").select_related("product", "projeto").annotate(
        effective_day=Coalesce("movement_date", TruncDate("created_at")),
        is_reversed=Exists(FarmStockMovement.objects.filter(reverses_id=OuterRef("pk"))))
    if start:
        moves = moves.filter(effective_day__gte=start)
    if end:
        moves = moves.filter(effective_day__lte=end)
    count = moves.count()
    page = min(page, max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE))
    history = []
    for m in moves.order_by("-effective_day", "-created_at", "-id")[(page-1)*PAGE_SIZE:page*PAGE_SIZE]:
        history.append({"id": m.pk, "warehouse_id": m.warehouse_id, "product_id": m.product_id,
                        "product": m.product.produto, "category": m.product.get_tipo_display(), "unit": m.unit,
                        "kind": m.kind, "transfer_id": str(m.transfer_id) if m.transfer_id else None, "quantity": str(m.quantity), "effective_date": m.effective_day.isoformat(),
                        "created_at": m.created_at.isoformat(), "project": m.projeto.nome if m.projeto_id else None,
                        "restricted_project": False, "application": m.application_code,
                        "note": m.note, "reversed": m.is_reversed, "reverses_id": m.reverses_id})
    return Response({"farms": farms, "warehouses": list(meta.values()), "selected_warehouse_ids": ids,
                     "categories": [{"id": k, "name": v} for k, v in categories.items()],
                     "balances": result, "movements": history, "page": page, "page_size": PAGE_SIZE, "movement_count": count})
