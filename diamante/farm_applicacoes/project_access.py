"""Project grants are authoritative in PostgreSQL when a record exists.

An absent record intentionally falls back to Firebase for legacy accounts.
An empty record is an explicit denial, never a fallback.
"""
from django.db import transaction
from firebase_admin import auth
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from diamante.models import Projeto, UserProjectAccess
from .firebase import get_farm_firebase_app
from .project_access_policy import normalize_names, legacy_projection, serialize_claims

# Non-Django labels still used by legacy romaneios.
LEGACY_NAMES = frozenset(("UBS", "OUTROS", "Projeto 5 Estrelas", "Projeto João de Barro",
                         "Projeto Ouro Verde", "Projeto Pau Brasil", "Projeto Benção de Deus", "Projeto Biguá",
                         "Projeto Cacíque", "Projeto Campo Guapo", "Projeto Safira", "Projeto Capivara",
                         "Projeto Cervo", "Projeto Diamante", "Projeto Jacaré", "Projeto Praia Alta",
                         "Projeto Tucano", "Projeto Tuiuiu", "Projeto Eldorado", "Projeto Fazendinha",
                         "Projeto Lago Verde", "Projeto Novo Acordo", "Projeto Santa Maria", "Projeto São Pedro"))


def legacy_names(user):
    return normalize_names((user.custom_claims or {}).get("projetosLiberados"))


def granted_names(user):
    record = UserProjectAccess.objects.filter(uid=user.uid).first()
    if record is None:
        return legacy_names(user)
    return normalize_names(list(Projeto.objects.filter(pk__in=record.project_ids)
                                .values_list("nome", flat=True)) + record.legacy_names)


def granted_projects(user):
    record = UserProjectAccess.objects.filter(uid=user.uid).first()
    if record is None:
        return Projeto.objects.filter(nome__in=legacy_names(user))
    # IDs are authoritative; an unmapped legacy name must not grant a newly
    # created Django project merely because it happens to share that name.
    return Projeto.objects.filter(pk__in=record.project_ids)


def is_admin(actor):
    claims = actor.custom_claims or {}
    return claims.get("admin") is True and claims.get("farmApplicacoesOnly") is not True


def resolve_selection(names, existing_names):
    found = {}
    for pk, name in Projeto.objects.filter(nome__in=names).values_list("pk", "nome"):
        found.setdefault(name, []).append(pk)
    ids, unmapped = [], []
    for name in names:
        matches = found.get(name, [])
        if len(matches) > 1:
            raise ValidationError(f"Nome de projeto ambíguo: {name}.")
        if matches:
            ids.append(matches[0])
        elif name in LEGACY_NAMES or name in existing_names:
            unmapped.append(name)
        else:
            raise ValidationError(f"Projeto não encontrado: {name}.")
    return sorted(ids), unmapped


def user_payload(user):
    return {"uid": user.uid, "projetosLiberados": granted_names(user)}


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def my_project_access(request):
    from .management import authenticated_user
    return Response(user_payload(authenticated_user(request)))


@transaction.atomic
def add_project_access(uid, actor, raw_ids):
    """Add grants by primary key without replacing any canonical or legacy grants."""
    if (not isinstance(raw_ids, list) or not 1 <= len(raw_ids) <= 1000
            or any(type(pk) is not int or pk <= 0 for pk in raw_ids)):
        raise ValidationError("Informe os IDs dos projetos a liberar.")
    ids = set(raw_ids)
    if set(Projeto.objects.filter(pk__in=ids, ativo=True, fazenda__ativo=True)
           .values_list("pk", flat=True)) != ids:
        raise ValidationError("Um ou mais projetos não estão ativos.")
    try:
        row, created = UserProjectAccess.objects.select_for_update().get_or_create(
            uid=uid, defaults={"updated_by": actor.uid})
        target = auth.get_user(uid, app=get_farm_firebase_app())
    except auth.UserNotFoundError:
        raise NotFound("Usuário não encontrado.")
    previous_claims = target.custom_claims or {}
    if getattr(target, "disabled", False) or previous_claims.get("isActive") is False:
        raise ValidationError("Usuário desativado.")
    if created:
        previous_names = legacy_names(target)
        previous_ids, unmapped = resolve_selection(previous_names, previous_names)
    else:
        previous_ids, unmapped = row.project_ids, row.legacy_names
    row.project_ids = sorted(set(previous_ids) | ids)
    row.legacy_names = unmapped
    row.updated_by = actor.uid
    names = normalize_names(list(Projeto.objects.filter(pk__in=row.project_ids)
                            .values_list("nome", flat=True)) + unmapped)
    try:
        next_claims = legacy_projection(previous_claims, names)
        row.save()
        if next_claims != previous_claims:
            auth.set_custom_user_claims(uid, serialize_claims(next_claims), app=get_farm_firebase_app())
    except ValueError as error:
        raise ValidationError("Não foi possível sincronizar as permissões antigas do Firebase; nenhuma alteração foi salva.") from error
    return {"uid": uid, "projetosLiberados": names}


@api_view(["GET", "PATCH", "POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def user_project_access(request, uid):
    from .management import authenticated_user
    actor = authenticated_user(request)
    if not is_admin(actor):
        raise PermissionDenied("Permissão administrativa necessária.")
    if request.method == "POST":
        if not isinstance(request.data, dict):
            raise ValidationError("Dados de liberação inválidos.")
        return Response(add_project_access(uid, actor, request.data.get("project_ids")))
    try:
        target = auth.get_user(uid, app=get_farm_firebase_app())
    except auth.UserNotFoundError:
        raise NotFound("Usuário não encontrado.")
    if request.method == "GET":
        return Response(user_payload(target))
    raw = request.data.get("projetosLiberados")
    if not isinstance(raw, list) or any(not isinstance(x, str) or not x.strip() for x in raw):
        raise ValidationError("Informe uma lista de nomes de projetos.")
    names = normalize_names(raw)
    with transaction.atomic():
        # Ensure concurrent changes to an existing record are serialized.
        target = auth.get_user(uid, app=get_farm_firebase_app())
        existing = granted_names(target)
        row, created = UserProjectAccess.objects.select_for_update().get_or_create(uid=uid, defaults={"updated_by": actor.uid})
        if not created:
            existing = granted_names(target)
        ids, unmapped = resolve_selection(names, existing)
        previous_claims = target.custom_claims or {}
        try:
            next_claims = legacy_projection(previous_claims, names)
        except ValueError as error:
            raise ValidationError(str(error))
        row.project_ids = ids
        row.legacy_names = unmapped
        row.updated_by = actor.uid
        row.save()
        if next_claims != previous_claims:
            try:
                auth.set_custom_user_claims(uid, serialize_claims(next_claims), app=get_farm_firebase_app())
            except ValueError as error:
                # Roll back the canonical grant if legacy synchronization is invalid.
                raise ValidationError("Não foi possível sincronizar as permissões antigas do Firebase; nenhuma alteração foi salva.") from error
    return Response({"uid": uid, "projetosLiberados": names})


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def migrated_project_access(request):
    from .management import authenticated_user
    if not is_admin(authenticated_user(request)):
        raise PermissionDenied("Permissão administrativa necessária.")
    rows = list(UserProjectAccess.objects.all())
    ids = {pk for row in rows for pk in row.project_ids}
    names = dict(Projeto.objects.filter(pk__in=ids).values_list("pk", "nome"))
    return Response({"users": {
        row.uid: normalize_names([names[pk] for pk in row.project_ids if pk in names] + row.legacy_names)
        for row in rows
    }})
