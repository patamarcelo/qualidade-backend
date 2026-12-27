"""Read-only management API; deny by default and enforce project scope server-side."""
import logging
from firebase_admin import auth
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, NotFound, APIException, ValidationError
from diamante.models import Projeto, Plantio
from .services import operational_id
from .application_counts import count_open_applications
from qualidade_project.mongo_api import conect_mongo_db
from .firebase import get_farm_firebase_app

logger = logging.getLogger(__name__)


def application_author_names(applications):
    """Resolve legacy author UIDs only within the already authorized response."""
    pending = {}
    def collect(record, uid):
        if (not record.get("created_by_name") and isinstance(uid, str)
                and 0 < len(uid) <= 128):
            pending.setdefault(uid, []).append(record)

    for application in applications:
        for progress in application.get("progresses") or []:
            if progress.get("source") == "farmapplicacoes":
                collect(progress, progress.get("created_by"))
        for movement in application.get("input_movimentations") or []:
            collect(movement, movement.get("farm_uid"))
    uids = list(pending)
    if not uids:
        return
    for start in range(0, len(uids), 100):
        try:
            users = auth.get_users([auth.UidIdentifier(uid) for uid in uids[start:start + 100]],
                                   app=get_farm_firebase_app()).users
        except Exception:
            logger.warning("Não foi possível consultar autores de progressões e movimentações.", exc_info=True)
            continue
        for user in users:
            name = user.display_name or next((p.display_name for p in user.provider_data if p.display_name), None)
            if isinstance(name, str) and name.strip():
                for record in pending.get(user.uid, []):
                    record["created_by_name"] = name.strip()


def application_action_response(result):
    application = result.get("application")
    if isinstance(application, dict):
        application_author_names([application])
    return Response(result)


CLAIMS = ("canAccessFarmApplicacoes", "canExecuteFarmApplicacoes", "canEditFarmApplicacoes", "canCloseFarmApplicacoes", "canCancelFarmApplicacoes")


# Current Firebase UID of the owner; ordinary administrators cannot delete APs.
AP_DELETION_OWNER_UID = "EL9jzYEVpXa0F4IGO3kCiG2slGU2"
# Keep fiscal access independent from AP deletion permissions.
FISCAL_RECEIPT_ADMIN_UIDS = frozenset(("FQWCzNnIteOofQDdodTR1W1ADSH3", "EL9jzYEVpXa0F4IGO3kCiG2slGU2"))


def can_delete_application(user):
    return user.uid == AP_DELETION_OWNER_UID and (user.custom_claims or {}).get("admin") is True


def can_admin_fiscal_receipts(user):
    # Independent fiscal administration; do not grant AP deletion.
    claims = user.custom_claims or {}
    return (claims.get("admin") is True and claims.get("canAccessFarmApplicacoes") is True
            and claims.get("farmApplicacoesOnly") is not True
            and user.uid in FISCAL_RECEIPT_ADMIN_UIDS)


def authenticated_user(request):
    header = request.headers.get("Authorization", "").split()
    if len(header) != 2 or header[0].lower() != "bearer":
        raise AuthenticationFailed("Entre com sua conta.")
    try:
        app = get_farm_firebase_app()
    except Exception:
        raise APIException("Autenticação indisponível.")
    try:
        decoded = auth.verify_id_token(header[1], app=app, check_revoked=True)
        user = auth.get_user(decoded["uid"], app=app)
    except Exception:
        raise AuthenticationFailed("Sessão inválida.")
    if user.disabled or (user.custom_claims or {}).get("isActive") is False:
        raise PermissionDenied("Usuário desativado.")
    return user


def access(request, user=None):
    user = user or authenticated_user(request)
    claims = user.custom_claims or {}
    if claims.get(CLAIMS[0]) is not True:
        raise PermissionDenied("Acesso ao FarmApplicacoes não liberado.")
    names = claims.get("projetosLiberados")
    names = [x for x in names if isinstance(x, str)] if isinstance(names, list) else []
    projects = Projeto.objects.filter(nome__in=names, farm_applicacoes_enabled=True).select_related("fazenda")
    return claims, projects


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def projects(request):
    actor = authenticated_user(request)
    claims, allowed = access(request, actor)
    permissions = {key: claims.get(key) is True for key in CLAIMS}
    permissions["canMoveFarmInputs"] = claims.get("canMoveFarmInputs") is True
    permissions["canManageFarmStock"] = claims.get("canManageFarmStock") is True
    permissions["canDeleteFarmApplicacoes"] = can_delete_application(actor)
    permissions["canAdminFiscalReceipts"] = can_admin_fiscal_receipts(actor)
    permissions["farmApplicacoesOnly"] = claims.get("farmApplicacoesOnly") is True
    return Response({"permissions": permissions,
                     "projects": [{"id": p.pk, "name": p.nome, "farm": str(p.fazenda)} for p in allowed]})


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def application_counts(request):
    _, allowed = access(request)
    projects = list(allowed.values_list("pk", "nome"))
    if not projects:
        return Response({"by_project": {}})
    collection = conect_mongo_db()[0]
    try:
        counts = count_open_applications(collection, projects)
    finally:
        collection.database.client.close()
    return Response({"by_project": counts})


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def applications(request, project_id):
    _, allowed = access(request)
    project = allowed.filter(pk=project_id).first()
    if project is None:
        raise NotFound("Projeto não encontrado.")
    # Match exact project name as stored by the internal provider; avoid overlapping external/local IDs.
    query = {"farmApplicacoes": True, "plantations.0.plantation.farm_name": project.nome,
             "plantations": {"$not": {"$elemMatch": {"plantation.farm_name": {"$ne": project.nome}}}}}
    collection = conect_mongo_db()[0]
    try:
        rows = list(collection.find(query, {"_id": 0, "plantations.plantation.geo_points": 0,
                  "plantations.plantation.plot.geo_points": 0}).sort("date", -1).limit(200))
    finally:
        collection.database.client.close()
    application_author_names(rows)
    return Response({"applications": rows, "limit": 200})


MANAGED_CLAIMS = CLAIMS + ("farmApplicacoesOnly", "canMoveFarmInputs", "canManageFarmStock")


@api_view(["GET", "PATCH"])
@authentication_classes([])
@permission_classes([AllowAny])
def user_permissions(request, uid):
    actor = authenticated_user(request)
    actor_claims = actor.custom_claims or {}
    if actor_claims.get("admin") is not True or actor_claims.get("farmApplicacoesOnly") is True:
        raise PermissionDenied("Permissão administrativa necessária.")
    try:
        target = auth.get_user(uid, app=get_farm_firebase_app())
    except auth.UserNotFoundError:
        raise NotFound("Usuário não encontrado.")
    claims = dict(target.custom_claims or {})
    if request.method == "PATCH":
        data = request.data
        if not isinstance(data, dict) or not data or any(k not in MANAGED_CLAIMS or type(v) is not bool for k, v in data.items()):
            raise ValidationError("Informe somente permissões FarmApplicacoes booleanas.")
        next_claims = {**claims, **data}
        if next_claims.get("farmApplicacoesOnly") is True and next_claims.get("admin") is True:
            raise ValidationError("Remova a permissão administrativa antes de configurar acesso exclusivo.")
        if next_claims.get("farmApplicacoesOnly") is True and next_claims.get(CLAIMS[0]) is not True:
            raise ValidationError("Acesso exclusivo exige acesso ao FarmApplicacoes.")
        auth.set_custom_user_claims(uid, next_claims, app=get_farm_firebase_app())
        claims = next_claims
    return Response({key: claims.get(key) is True for key in MANAGED_CLAIMS})


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def project_catalog(request):
    """Administrative project catalog; does not grant access or mutate claims."""
    actor = authenticated_user(request)
    claims = actor.custom_claims or {}
    if claims.get("admin") is not True or claims.get("farmApplicacoesOnly") is True:
        raise PermissionDenied("Permissão administrativa necessária.")
    projects = Projeto.objects.select_related("fazenda").order_by("nome")
    return Response({"projects": [
        {"id": project.pk, "name": project.nome, "farm": str(project.fazenda),
         "farmApplicacoesEnabled": project.farm_applicacoes_enabled}
        for project in projects
    ]})


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def application_map(request, project_id, application_id):
    """Read the selected internal AP and its project/harvest/cycle plantings."""
    _, allowed = access(request)
    project = allowed.filter(pk=project_id).first()
    if project is None:
        raise NotFound("Projeto não encontrado.")
    try:
        app_id = int(application_id)
    except (ValueError, TypeError):
        raise NotFound("Aplicação não encontrada.")
    if app_id >= 0:
        raise NotFound("Aplicação não encontrada.")
    query = {"id": app_id, "farmApplicacoes": True,
             "plantations.0.plantation.farm_name": project.nome,
             "plantations": {"$not": {"$elemMatch": {"plantation.farm_name": {"$ne": project.nome}}}}}
    collection = conect_mongo_db()[0]
    try:
        doc = collection.find_one(query, {"_id": 0, "plantations.plantation.geo_points": 0,
                                          "plantations.plantation.plot.geo_points": 0})
    finally:
        collection.database.client.close()
    if not doc:
        raise NotFound("Aplicação não encontrada.")
    rows = doc.get("plantations") or []
    contexts = {(r.get("plantation", {}).get("harvest_name"),
                 r.get("plantation", {}).get("cycle")) for r in rows}
    if len(contexts) != 1:
        raise ValidationError("Safra ou ciclo da aplicação inconsistente.")
    harvest, cycle = next(iter(contexts))
    if not harvest or cycle is None:
        raise ValidationError("Safra ou ciclo indisponível.")
    selected = {(r["plantation"].get("plot", {}).get("id"), r["plantation"].get("id")): r for r in rows}
    plantings = Plantio.objects.filter(
        talhao__fazenda=project, safra__safra=harvest, ciclo__ciclo=cycle,
        ativo=True, plantio_descontinuado=False, talhao_desativado=False
    ).select_related("talhao").order_by("talhao__id_talhao")
    result = []
    matched = set()
    for planting in plantings:
        key = (planting.talhao_id, operational_id(planting))
        row = selected.get(key)
        if row is not None:
            matched.add(key)
        result.append({
            "id": planting.pk, "name": planting.talhao.id_talhao,
            "plot_id": planting.talhao_id, "plantation_id": operational_id(planting),
            "geo_points": planting.map_geo_points or planting.talhao.map_geo_points or [],
            "in_application": row is not None,
            "sought_area": row.get("sought_area", 0) if row is not None else None,
            "applied_area": row.get("applied_area", 0) if row is not None else None,
        })
    return Response({"harvest": harvest, "cycle": cycle, "plantations": result,
                     "unmatched_count": len(set(selected) - matched)})


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def application_action(request, project_id, application_id):
    from .execution import mutate_application
    actor = authenticated_user(request)
    claims, allowed = access(request, actor)
    project = allowed.filter(pk=project_id).first()
    if project is None:
        raise NotFound("Projeto não encontrado.")
    try:
        app_id = int(application_id)
    except (ValueError, TypeError):
        raise NotFound("Aplicação não encontrada.")
    if app_id >= 0:
        raise NotFound("Aplicação não encontrada.")
    data = request.data
    if not isinstance(data, dict):
        raise ValidationError("Informe os dados da operação.")
    permission = {"progress": CLAIMS[1], "delete_progress": CLAIMS[2],
                  "close": CLAIMS[3], "reopen": CLAIMS[3], "delete_application": CLAIMS[4],
                  "edit_plantations": CLAIMS[2], "edit_inputs": CLAIMS[2],
                  "register_movement": "canMoveFarmInputs", "delete_movement": "canMoveFarmInputs", "edit_observations": CLAIMS[2], "reconcile_inputs": CLAIMS[3], "reopen_inputs": CLAIMS[3]}.get(data.get("action"))
    if not permission:
        raise ValidationError("Operação inválida.")
    if data.get("action") == "delete_application":
        if not can_delete_application(actor):
            raise PermissionDenied("Exclusão exclusiva do superadministrador.")
    elif claims.get(permission) is not True:
        raise PermissionDenied("Você não possui permissão para esta operação.")
    data = dict(data)
    if data.get("action") == "register_movement":
        from diamante.models import FarmWarehouse
        storage = data.get("storage_id")
        if type(storage) is not int or storage >= 0 or not FarmWarehouse.objects.filter(pk=-storage, fazenda_id=project.fazenda_id, project_links__projeto=project).exists():
            raise ValidationError("Almoxarifado inválido ou inativo.")
        data["_validated_storage_id"] = storage
    actor_name = actor.display_name or next((p.display_name for p in actor.provider_data if p.display_name), None)
    data["_farm_actor"] = {"id": None, "name": actor_name,
                           "email": actor.email or None, "username": None, "crea": None,
                           "farm_uid": actor.uid}
    if data.get("action") in ("register_movement", "delete_movement"):
        return application_action_response(mutate_application(project.nome, app_id, data, actor.uid))
    from django.db import transaction
    from diamante.models import FarmStockPending
    from .execution import Conflict
    with transaction.atomic():
        Projeto.objects.select_for_update().get(pk=project.pk)
        if FarmStockPending.objects.filter(projeto=project, application_id=app_id, state="pending").exists():
            raise Conflict("Recupere a movimentação de estoque pendente antes de alterar esta AP.")
        result = mutate_application(project.nome, app_id, data, actor.uid)
    return application_action_response(result)


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def application_catalog(request, project_id, application_id, kind):
    from .maintenance import catalog
    claims, allowed = access(request)
    if claims.get(CLAIMS[2]) is not True:
        raise PermissionDenied("Permissão de edição necessária.")
    project = allowed.filter(pk=project_id).first()
    try:
        app_id = int(application_id)
    except (TypeError, ValueError):
        raise NotFound("Aplicação não encontrada.")
    if project is None or app_id >= 0:
        raise NotFound("Aplicação não encontrada.")
    collection = conect_mongo_db()[0]
    try:
        doc = collection.find_one({"id": app_id, "farmApplicacoes": True,
            "plantations.0.plantation.farm_name": project.nome,
            "plantations": {"$not": {"$elemMatch": {"plantation.farm_name": {"$ne": project.nome}}}}})
    finally:
        collection.database.client.close()
    if not doc:
        raise NotFound("Aplicação não encontrada.")
    return Response(catalog(doc, kind, request.query_params.get("q", "")))


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def warehouses(request, project_id):
    from diamante.models import FarmWarehouse
    _, allowed = access(request)
    if not allowed.filter(pk=project_id).exists():
        raise NotFound("Projeto não encontrado.")
    from diamante.models import FarmWarehouseProject
    links = FarmWarehouseProject.objects.filter(projeto_id=project_id, active=True,
        warehouse__fazenda_id=allowed.get(pk=project_id).fazenda_id).select_related("warehouse__fazenda").order_by("-is_default", "warehouse__name")
    return Response({"warehouses": [{"id": -link.warehouse_id, "name": link.warehouse.name,
        "active": link.warehouse.active, "is_default": link.is_default,
        "farm": link.warehouse.fazenda.nome} for link in links]})


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def products_catalog(request):
    from .maintenance import product_catalog
    claims, allowed = access(request)
    if not (claims.get(CLAIMS[2]) is True or claims.get("canManageFarmStock") is True):
        raise PermissionDenied("Permissão de edição de AP ou gestão de estoque necessária.")
    if not allowed.exists():
        raise PermissionDenied("Nenhum projeto autorizado.")
    # The defensivo registry is global, not project- or warehouse-specific.
    return Response({"products": product_catalog()})
