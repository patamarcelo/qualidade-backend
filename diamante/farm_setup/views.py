"""Firebase-admin-only property setup API. Never trusts the public Planner token."""

from django.db import IntegrityError
from django.db.models import Count, Q, Sum
from django.http import Http404
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from ..farm_applicacoes.management import authenticated_user
from ..models import Fazenda, Projeto, Talhao, FarmSetupEvent
from opscheckin.models import Manager
from ..services.kml_upload import parse_kml_uploads
from . import services


def admin_actor(request):
    actor = authenticated_user(request)
    claims = actor.custom_claims or {}
    if claims.get("admin") is not True or claims.get("farmApplicacoesOnly") is True:
        raise PermissionDenied("Permissão administrativa necessária.")
    return actor


def endpoint(methods):
    def decorate(func):
        return api_view(methods)(authentication_classes([])(permission_classes([AllowAny])(func)))
    return decorate


@endpoint(["GET"])
def catalog(request):
    admin_actor(request)
    farms = list(Fazenda.objects.filter(ativo=True).order_by("nome"))
    projects = Projeto.objects.filter(ativo=True, fazenda__ativo=True).annotate(
        plot_count=Count("talhao", filter=Q(talhao__ativo=True, talhao__talhao_origem__isnull=True, talhao__draw_default=True)),
        missing_count=Count("talhao", filter=Q(talhao__ativo=True, talhao__talhao_origem__isnull=True, talhao__draw_default=True) &
                            (Q(talhao__map_geo_points__isnull=True) | Q(talhao__map_geo_points=None) | Q(talhao__map_geo_points=[]))),
        total_area=Sum("talhao__area_total", filter=Q(talhao__ativo=True, talhao__talhao_origem__isnull=True, talhao__draw_default=True))
    ).order_by("nome")
    by_farm = {f.pk: [] for f in farms}
    for p in projects:
        by_farm[p.fazenda_id].append({"name": p.nome, "code": p.id_d, "plots": p.plot_count,
                                     "missing": p.missing_count, "area": str(p.total_area or 0),
                                     **services.read_config(p, "project")})
    return Response({"farms": [{"name": f.nome, "code": f.id_d, "projects": by_farm[f.pk],
                                **services.read_config(f, "farm")} for f in farms],
                     "managers": list(Manager.objects.filter(is_active=True).order_by("name").values("id", "name"))})


@endpoint(["GET"])
def plots(request, project_id):
    admin_actor(request)
    if not Projeto.objects.filter(pk=project_id, ativo=True, fazenda__ativo=True).exists():
        raise Http404
    rows = Talhao.objects.filter(fazenda_id=project_id, ativo=True).order_by("id_talhao")
    return Response({"plots": [{"name": t.id_talhao, "code": t.id_unico, "area": str(t.area_total),
                                "base": t.draw_default, "derived": bool(t.talhao_origem_id),
                                "has_geometry": bool(t.map_geo_points), **services.read_config(t, "plot")} for t in rows]})


@endpoint(["POST"])
def import_kml(request):
    admin_actor(request)
    return Response(parse_kml_uploads(request.FILES.getlist("files")))


@endpoint(["POST"])
def preview(request):
    actor = admin_actor(request)
    return Response(services.preview(request.data, actor.uid))


@endpoint(["POST"])
def confirm(request):
    actor = admin_actor(request)
    data = request.data
    if not isinstance(data, dict) or not isinstance(data.get("token"), str) or not isinstance(data.get("data"), dict):
        services.fail("Prévia e dados de confirmação obrigatórios.")
    try:
        return Response(services.confirm(data["data"], data["token"], actor, data.get("project_settings")), status=201)
    except IntegrityError:
        services.fail("Conflito de cadastro. Nenhuma alteração gravada. Valide novamente.")


@endpoint(["GET"])
def history(request):
    admin_actor(request)
    events = FarmSetupEvent.objects.all()[:100]
    return Response({"events": [{"id": e.pk, "created_at": e.created_at, "actor": e.actor_email or e.actor_uid,
                                "operation": e.operation, "summary": e.summary} for e in events]})


@endpoint(["PATCH"])
def config(request, kind, pk):
    actor = admin_actor(request)
    try:
        return Response(services.edit_config(kind, pk, request.data, actor))
    except IntegrityError:
        services.fail("Conflito de cadastro. Nenhuma alteração gravada.")
