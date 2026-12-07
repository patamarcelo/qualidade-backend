"""Read-only management API; deny by default and enforce project scope server-side."""
from firebase_admin import auth
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, NotFound, APIException, ValidationError
from diamante.models import Projeto
from qualidade_project.mongo_api import conect_mongo_db
from .firebase import get_farm_firebase_app

CLAIMS = ("canAccessFarmApplicacoes", "canExecuteFarmApplicacoes", "canEditFarmApplicacoes", "canCloseFarmApplicacoes", "canCancelFarmApplicacoes")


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


def access(request):
    user = authenticated_user(request)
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
    claims, allowed = access(request)
    return Response({"permissions": {key: claims.get(key) is True for key in CLAIMS},
                     "projects": [{"id": p.pk, "name": p.nome, "farm": str(p.fazenda)} for p in allowed]})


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
    return Response({"applications": rows, "limit": 200})


MANAGED_CLAIMS = CLAIMS + ("farmApplicacoesOnly",)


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
