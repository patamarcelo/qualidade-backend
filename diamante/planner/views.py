from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError, PermissionDenied
from rest_framework.response import Response
from rest_framework.authentication import TokenAuthentication
from ..models import Projeto, Talhao, Safra, Ciclo, Cultura, Variedade, Plantio
from . import services, base_geometry
from ..services.kml_upload import parse_kml_uploads


def require(request, *permissions):
    if not request.user.has_perms(permissions):
        raise PermissionDenied("Usuário sem permissão para esta operação.")


def write(operation, *args):
    try:
        return operation(*args)
    except DjangoValidationError as exc:
        raise ValidationError(getattr(exc, "message_dict", exc.messages))
    except IntegrityError:
        raise ValidationError("Conflito de cadastro. Recarregue os dados e tente novamente.")


@api_view(["GET"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def options(request):
    return Response({
        "projetos": list(Projeto.objects.filter(ativo=True).order_by("nome").values("id", "nome", "id_d", "map_centro_id", "map_zoom")),
        "safras": list(Safra.objects.filter(ativo=True).order_by("-safra").values("id", "safra")),
        "ciclos": list(Ciclo.objects.filter(ativo=True).order_by("ciclo").values("id", "ciclo")),
        "culturas": list(Cultura.objects.filter(ativo=True).order_by("cultura").values("id", "cultura", "map_color")),
        "variedades": list(Variedade.objects.filter(ativo=True, cultura__ativo=True).order_by("variedade").values("id", "variedade", "cultura_id")),
        "permissions": {"create": request.user.has_perm("diamante.add_plantio"),
                        "edit": request.user.has_perm("diamante.change_plantio"),
                        "edit_base": request.user.has_perm("diamante.change_talhao"),
                        "split": request.user.has_perms(["diamante.add_plantio", "diamante.add_talhao"]),
                        "split_plantio": request.user.has_perms(["diamante.add_plantio", "diamante.add_talhao", "diamante.change_plantio"])},
    })


@api_view(["GET"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def map_base(request):
    projeto = services.get_active(Projeto, request.query_params.get("projeto_id"), "projeto_id")
    rows = Talhao.objects.filter(fazenda=projeto, ativo=True, draw_default=True).order_by("id_talhao")
    return Response({"talhoes": [services.read_talhao(t) for t in rows]})


@api_view(["GET"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def plantios(request):
    projeto, safra, ciclo = services.context(request.query_params)
    rows = services.active_plantios(projeto, safra, ciclo).select_related("talhao", "variedade__cultura")
    return Response({"plantios": [services.read_plantio(p) for p in rows]})


@api_view(["POST"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def create(request):
    require(request, "diamante.add_plantio")
    return Response({"plantios": write(services.create_batch, request.data)}, status=201)


@api_view(["POST"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def preview_split(request):
    require(request, "diamante.add_plantio", "diamante.add_talhao")
    if request.data.get("plantio_id") is not None:
        require(request, "diamante.change_plantio")
    return Response(write(services.division_preview, request.data))


@api_view(["POST"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def confirm_split(request):
    require(request, "diamante.add_plantio", "diamante.add_talhao")
    if request.data.get("plantio_id") is not None:
        require(request, "diamante.change_plantio")
    return Response({"plantios": write(services.confirm_division, request.data, request.user.get_username())}, status=201)


@api_view(["POST", "PATCH"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def geometry(request, pk):
    require(request, "diamante.change_plantio")
    if request.method == "POST":
        return Response(write(services.preview_geometry, pk, request.data))
    return Response({"plantio": write(services.edit_geometry, pk, request.data)})


@api_view(["GET"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def base_overlaps(request):
    return Response(base_geometry.diagnose(request.query_params.get("projeto_id")))


@api_view(["POST", "PATCH"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def base_geometry_detail(request, pk):
    require(request, "diamante.change_talhao")
    if request.method == "POST":
        return Response(write(base_geometry.preview, pk, request.data))
    return Response({"talhao": write(base_geometry.save, pk, request.data)})


@api_view(["POST"])
@authentication_classes([TokenAuthentication])
@permission_classes([IsAuthenticated])
def import_kml(request):
    # Same edit permissions as the corresponding existing geometry endpoint.
    kind = request.data.get("kind")
    if kind not in ("base", "plantio"):
        raise ValidationError("Tipo de geometria inválido.")
    require(request, "diamante.change_talhao" if kind == "base" else "diamante.change_plantio")
    files = request.FILES.getlist("files")
    if len(files) != 1:
        raise ValidationError("Selecione exatamente um arquivo KML.")
    return Response(parse_kml_uploads(files))
