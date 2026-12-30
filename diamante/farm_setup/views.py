"""Firebase-admin-only property setup API. Never trusts the public Planner token."""
from pathlib import Path
from xml.etree.ElementTree import ParseError

from defusedxml.common import DefusedXmlException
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
from ..planner.geometry import polygon, serialize
from ..services.talhao_kml import read_kml_candidates, polygon_geometry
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
    files = request.FILES.getlist("files")
    if not 1 <= len(files) <= 50 or sum(f.size for f in files) > 30 * 1024 * 1024:
        services.fail("Envie até 50 KMLs e no máximo 30 MB por lote.")
    polygons, errors, vertices = [], [], 0
    for file in files:
        filename = Path(file.name).name
        if not filename.lower().endswith(".kml") or file.size > 10 * 1024 * 1024:
            errors.append(f"{filename}: envie KML de até 10 MB.")
            continue
        try:
            candidates = read_kml_candidates(file.read())
        except (ValueError, ParseError, DefusedXmlException):
            errors.append(f"{filename}: arquivo inválido ou sem polígonos.")
            continue
        for i, candidate in enumerate(candidates, 1):
            if len(polygons) >= services.MAX_ROWS:
                services.fail("Limite de polígonos excedido. Divida a importação.")
            label = candidate[0] or (Path(filename).stem if len(candidates) == 1 else "")
            row = {"name": label, "source": filename, "index": i}
            try:
                points, _ = polygon_geometry(candidate)
                vertices += len(points)
                if vertices > services.MAX_VERTICES:
                    services.fail("Limite de vértices excedido. Divida a importação.")
                geo = serialize(polygon(points))
                row.update(points=geo["map_geo_points"], area=geo["area_ha"], center=geo["map_centro_id"])
            except (ValueError, ValidationError) as exc:
                row["error"] = str(exc.detail[0] if isinstance(exc, ValidationError) and isinstance(exc.detail, list) else exc)
            polygons.append(row)
            if vertices > services.MAX_VERTICES:
                services.fail("Limite de vértices excedido. Divida a importação.")
    return Response({"polygons": polygons, "errors": errors})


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
