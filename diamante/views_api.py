from django.shortcuts import render
from .protheus_observability import observe_fiscal_callback, record_payload, record_enriched
from django.utils.decorators import method_decorator
from django.views.decorators.cache import cache_page

from django.core.exceptions import ObjectDoesNotExist
# Create your views here.

from .serializers import (
    TalhaoSerializer,
    PlantioSerializer,
    DefensivoSerializer,
    AplicacaoSerializer,
    ColheitaSerializer,
    VisitasSerializer,
    RegistroVisitasSerializer,
    StProtheusIntegrationSerializer,
    ColheitaPlantioExtratoAreaSerializer,
    ColheitaResumoSerializer,
    BackgroundTaskStatusSerializer,
    FarmPolygonSerializer
)



from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.authentication import TokenAuthentication
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.exceptions import AuthenticationFailed


from django.contrib.auth.models import User
from rest_framework.renderers import JSONRenderer
from rest_framework import generics


import json
from django.http import JsonResponse, HttpResponse, QueryDict
from django.core.serializers import serialize
from django.db.models import Q, Sum, DecimalField, Count, FilteredRelation
import datetime
from dateutil.relativedelta import relativedelta
from decimal import *
from django.db.models import Q
from .utils import (
    get_dap,
    get_prev_app_date,
    get_quantidade_aplicar,
    get_base_date,
    get_index_dict_estagio,
    get_cargas_model,
    dictFarm,
    get_date,
    get_miliseconds,
    Spinner,
    is_older_than_7_days,
    finalizar_parcelas_encerradas, 
    get_color_for_date
)

from qualidade_project.mongo_api import generate_file_run

# from qualidade_project.settings import db_name
from .models import (
    Talhao,
    Projeto,
    Variedade,
    Plantio,
    Safra,
    Ciclo,
    Defensivo,
    Aplicacao,
    Operacao,
    Colheita,
    Programa,
    PlannerPlantio,
    Deposito,
    Visitas,
    RegistroVisitas,
    PlantioDetail,
    CicloAtual,
    Fazenda,
    AppFarmboxIntegration,
    StProtheusIntegration,
    HeaderPlanejamentoAgricola,
    ColheitaPlantioExtratoArea,
    PlantioExtratoArea,
    SentSeeds,
    SeedStock,
    SeedConfig,
    BackgroundTaskStatus,
    FarmPolygon,
    FarmboxPlantioSyncState
)

from django.db.models import OuterRef, Subquery


from functools import reduce


import openpyxl
import json
import csv



from colorama import init as colorama_init
from colorama import Fore
from colorama import Style

import os
from django.conf import settings
from django.contrib.postgres.aggregates import ArrayAgg
import math

from django.db.models.functions import Round


from rest_framework.decorators import api_view, permission_classes, authentication_classes
from django.db.models.functions.datetime import ExtractMonth, ExtractYear

import requests

from django.db.models import Case, When, DecimalField, Value, F
from django.db.models.functions import Coalesce, Round


import time
from .map_generate_pol import draw_cartoon_map
import base64

from rest_framework.authtoken.models import Token

from qualidade_project.settings import DEBUG
from qualidade_project.settings import FARMBOX_ID, PROTHEUS_TOKEN

from collections import defaultdict

from diamante.read_farm_data import get_applications, get_applications_pluvi

# from django.core.mail import send_mail
from diamante.gmail.gmail_api import send_mail, send_mail_gmail_api
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils.html import strip_tags
from django.conf import settings

from django.db.models.functions import TruncDate
from itertools import groupby
from operator import itemgetter

from requests.auth import HTTPBasicAuth

from datetime import time as dateTime
from django.core.cache import cache

from django.db import transaction
from openpyxl import load_workbook


from threading import Thread
import logging
import uuid
from django.utils import timezone
from django.db import DatabaseError



from datetime import datetime as dateTimeTask

from types import SimpleNamespace

from .services.generate_kml import create_kml
from .services.geo_merge import merge_no_flood


from .services.farmbox_plantio_sync import (
    fetch_farmbox_plantations_parallel,
    get_milliseconds_from_datetime,
)

import unicodedata
from django.db import close_old_connections

from .utils_new.storages_lookup import resolve_storage_name
from .utils_new.defensivos_lookup import resolve_defensivo_nome

from django.db import close_old_connections, connection
from django.db.utils import OperationalError




# Get a named logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Avoid adding handlers multiple times if this config runs repeatedly
if not logger.handlers:
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    ch.setFormatter(formatter)
    logger.addHandler(ch)

# Now you can use logger.info or logger.error
logger.info('Logger configured successfully.')


main_path_upload_ids = (
    "http://localhost:5050"
    if DEBUG == True
    else "https://ubs-nodeserver.up.railway.app"
)

# --------------------- --------------------- START DEFENSIVOS MONGO API --------------------- --------------------- #


# --------------------- --------------------- END DEFENSIVOS MONGO API --------------------- --------------------- #


# --------------------- --------------------- START TALHAO API --------------------- --------------------- #


s_dict = {
    "2022/2023": 1,
    "2023/2024": 2,
    "2024/2025": 3,
    "2025/2026": 4,
    "2026/2027": 5,
    "2027/2028": 6,
}

c_dict = {"1": 3, "2": 4, "3": 5}


from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver

from concurrent.futures import ThreadPoolExecutor
from django.db.models import Sum, OuterRef, Subquery

import pandas as pd
from io import BytesIO
from openpyxl.styles import numbers


import json
import logging
import re

logger = logging.getLogger(__name__)


def add_days_to_date(value, days):
    if not value or days in [None, ""]:
        return None

    try:
        if isinstance(value, datetime.datetime):
            base_date = value.date()
        elif isinstance(value, datetime.date):
            base_date = value
        else:
            base_date = datetime.datetime.strptime(str(value)[:10], "%Y-%m-%d").date()

        return base_date + datetime.timedelta(days=int(days))
    except Exception:
        return None

def resolve_farm_and_harvest_by_storage(storage_id, projetos_by_storage):
    if storage_id in [None, ""]:
        return None, None

    try:
        storage_id_int = int(storage_id)
    except (TypeError, ValueError):
        print(f"[FARMBOX] storage_id inválido: {storage_id}")
        return None, None

    projeto = projetos_by_storage.get(storage_id_int)
    if not projeto:
        print(f"[FARMBOX] Nenhum Projeto encontrado para storage_id_farmbox={storage_id_int}")
        return None, None

    farm_id = projeto.id_farmbox

    # ajustar depois conforme a regra real da safra
    # safra id 5643 2026/2027
    harvest_id = 5643

    return farm_id, harvest_id
    

def _try_json_loads(raw_body):
    if not raw_body:
        return None
    try:
        return json.loads(raw_body)
    except Exception as e:
        logger.warning("JSON normal falhou: %s", e)
        return None


def _extract_balanced_json_object(text, start_idx):
    """
    Recebe uma string e o índice de um '{'.
    Retorna (obj_str, end_idx) do objeto JSON balanceado.
    """
    if start_idx < 0 or start_idx >= len(text) or text[start_idx] != "{":
        return None, start_idx

    depth = 0
    in_string = False
    escape = False

    for i in range(start_idx, len(text)):
        ch = text[i]

        if escape:
            escape = False
            continue

        if ch == "\\":
            escape = True
            continue

        if ch == '"':
            in_string = not in_string
            continue

        if not in_string:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start_idx:i + 1], i + 1

    return None, start_idx


def _repair_protheus_payload(raw_body):
    """
    Corrige payloads onde `retorno` vem assim:
    "retorno":"{...objeto json sem escape...}"
    e transforma em:
    "retorno": {...}
    """
    if not raw_body or '"retorno":"{' not in raw_body:
        return raw_body

    s = raw_body
    result = []
    i = 0

    while i < len(s):
        marker = '"retorno":"{'
        pos = s.find(marker, i)

        if pos == -1:
            result.append(s[i:])
            break

        # copia tudo antes do marker
        result.append(s[i:pos])

        # escreve início corrigido
        result.append('"retorno":')

        # posição do primeiro { do objeto interno
        obj_start = pos + len('"retorno":"')
        obj_str, obj_end = _extract_balanced_json_object(s, obj_start)

        if not obj_str:
            # falhou, mantém resto original
            result.append(s[pos:])
            break

        result.append(obj_str)

        # depois do objeto, normalmente ainda existe a aspa de fechamento da string original
        # padrão esperado: ...}}"
        next_i = obj_end
        if next_i < len(s) and s[next_i] == '"':
            next_i += 1

        i = next_i

    repaired = "".join(result)
    return repaired


def _parse_protheus_payload(raw_body):
    """
    Estratégia:
    1) tenta parse normal
    2) tenta corrigir retorno quebrado e parsear novamente
    3) retorna dict ou {}
    """
    data = _try_json_loads(raw_body)
    if isinstance(data, dict):
        return data

    repaired = _repair_protheus_payload(raw_body)
    if repaired != raw_body:
        logger.warning("Payload Protheus reparado via fallback.")
        data = _try_json_loads(repaired)
        if isinstance(data, dict):
            return data

    return {}


def _safe_json_loads(value):
    """
    Tenta fazer json.loads sem quebrar.
    Se falhar, retorna o valor original.
    """
    if not isinstance(value, str):
        return value

    try:
        return json.loads(value)
    except Exception:
        return value

class CachedTokenAuthentication(TokenAuthentication):
    def authenticate(self, request):
        # Ensure that the Authorization header exists
        auth_header = request.META.get("HTTP_AUTHORIZATION")
        
        if not auth_header or not auth_header.startswith("Token "):
            # If the token is missing or improperly formatted, raise AuthenticationFailed
            raise AuthenticationFailed("No valid token provided")
        
        # Extract the token from the header
        token_key = auth_header.split(" ")[1]
        
        # Check if the token is cached
        cached_user = cache.get(f"token_{token_key}")
        
        if cached_user:
            return (cached_user, None)
        
        # If not cached, authenticate normally
        result = super().authenticate(request)
        
        if result:
            # Cache the authenticated user for future requests
            cache.set(f"token_{token_key}", result[0], timeout=3600)  # Cache user for 1 hour
        
        return result


class TalaoViewSet(viewsets.ModelViewSet):
    queryset = Talhao.objects.all().order_by("id_talhao")
    serializer_class = TalhaoSerializer
    authentication_classes = (CachedTokenAuthentication,)
    permission_classes = (IsAuthenticated,)

    @action(detail=True, methods=["POST"])
    def save_talhao(self, request, pk=None):
        if request.user.is_authenticated:
            if "talhao" in request.data:
                file = request.FILES["talhao"]
                entradas = openpyxl.load_workbook(file, data_only=True)
                worksheet = entradas["talhao"]
                produtos = []
                projetos = Projeto.objects.all()
                for col in worksheet.iter_rows(min_row=1, max_col=26, max_row=30000):
                    if col[1].value != None and col[0].value != "FAZENDA":
                        fazenda = col[0].value
                        id_id = col[1].value
                        descricao = col[2].value
                        parcela = col[3].value
                        area = col[4].value
                        modulo = col[5].value
                        projeto = [x for x in projetos if x.id_d == fazenda][0]
                        try:
                            novo_talhao = Talhao(
                                id_talhao=parcela,
                                id_unico=id_id,
                                fazenda=projeto,
                                area_total=area,
                                modulo=modulo,
                            )
                            novo_talhao.save()
                            # produto = {
                            #     "fazenda": fazenda,
                            #     "id_unico": id,
                            #     "descricao": descricao,
                            #     "id_talhao": parcela,
                            #     "area_total": area,
                            #     "modulo": modulo,
                            # }
                            # produtos.append(produto)
                        except Exception as e:
                            print(f"Erro ao salvar o talhao {parcela} - {e}")
                # for i in produtos:
                #     print(i)
            qs = Talhao.objects.all()
            # Talhao.objects.aggregate(Sum('area_total'))
            serializer = TalhaoSerializer(qs, many=True)
            response = {
                "msg": f"Dados alterados com sucesso",
                "Quantidade Cadastrada": "Cadastros",
                "dados": serializer.data,
            }
            return Response(response, status=status.HTTP_200_OK)

    @action(detail=False, methods=["GET"])
    def get_talhao(self, request):
        if request.user.is_authenticated:
            try:
                qs = Talhao.objects.all()
                serializer = TalhaoSerializer(qs, many=True)
                area_total = Talhao.objects.aggregate(Sum("area_total"))
                response = {
                    "msg": f"Consulta realizada com sucesso!!",
                    "total_return": len(qs),
                    "Area Total dos Talhoes": area_total,
                    "dados": serializer.data,
                }
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # --------------------- --------------------- END TALHAO API --------------------- --------------------- #

    # --------------------- --------------------- START PROJETOS API --------------------- --------------------- #

    @action(detail=False, methods=["GET"])
    def get_projetos(self, request):
        if request.user.is_authenticated:
            try:
                qs = Projeto.objects.values(
                    "nome",
                    "id_d",
                    "fazenda__nome",
                    "fazenda__id_d",
                )

                resumo = {}
                for i in qs:
                    resumo[i["fazenda__nome"]] = {}
                for i in qs:
                    resumo[i["fazenda__nome"]].update({i["id_d"]: i["nome"]})

                response = {
                    "msg": f"Consulta realizada com sucesso!!",
                    "dados": resumo,
                }
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)


# --------------------- --------------------- END PROJETOS API --------------------- --------------------- #


def process_farmbox_plantations_payload(payload, safra_nome=None):
    """
    Reaproveita a mesma lógica da action update_plantio_from_farmBox,
    mas como função interna para poder ser chamada por outras actions.
    """

    BATCH_SIZE = 500

    if not isinstance(payload, (list, tuple)):
        raise ValueError("Payload deve ser uma lista.")

    talhao_list = Talhao.objects.all().only("id", "id_unico")
    variedade_list = Variedade.objects.all().only("id", "id_farmbox")
    safra_list = list(Safra.objects.all().only("id", "safra"))
    ciclo_list = list(Ciclo.objects.all().only("id"))
    projetos = Projeto.objects.all().only("id", "id_farmbox", "id_d")

    projetos_by_farmbox = {p.id_farmbox: p.id_d for p in projetos}
    talhao_by_unico = {t.id_unico: t for t in talhao_list}
    variedade_by_farmbox = {v.id_farmbox: v for v in variedade_list}
    safra_by_nome = {s.safra: s for s in safra_list}

    ids_farmbox_list = [
        it.get("id")
        for it in payload
        if it.get("id") is not None
    ]

    plantio_area_qs = (
        PlantioExtratoArea.objects
        .select_related("plantio")
        .filter(plantio__id_farmbox__in=ids_farmbox_list, ativo=True)
        .values("plantio__id_farmbox")
        .annotate(total_area_plantada=Sum("area_plantada"))
    )

    area_by_farmbox = {
        row["plantio__id_farmbox"]: (row["total_area_plantada"] or 0)
        for row in plantio_area_qs
    }

    plantios_by_farmbox = Plantio.objects.filter(
        id_farmbox__in=ids_farmbox_list
    ).in_bulk(field_name="id_farmbox")

    combo_keys = set()
    resolvidos_temp = []

    for it in payload:
        safra_farm = it.get("harvest_name")
        ciclo_json = it.get("cycle")
        fazenda_id = it.get("farm", {}).get("id")
        parcela = (it.get("name") or "").replace(" ", "")

        try:
            safra = safra_by_nome.get(safra_farm)
            ciclo = ciclo_list[ciclo_json - 1] if ciclo_json else None
            id_d = projetos_by_farmbox.get(fazenda_id)
            talhao_unico = f"{id_d}{parcela}" if id_d else None
            talhao = talhao_by_unico.get(talhao_unico)

            if safra and ciclo and talhao:
                combo_keys.add((safra.id, ciclo.id, talhao.id))

            resolvidos_temp.append((it, safra, ciclo, talhao))
        except Exception:
            resolvidos_temp.append((it, None, None, None))

    plantio_by_combo = {}

    if combo_keys:
        plantios_combo_qs = Plantio.objects.filter(
            safra_id__in={k[0] for k in combo_keys},
            ciclo_id__in={k[1] for k in combo_keys},
            talhao_id__in={k[2] for k in combo_keys},
        ).only(
            "id",
            "safra_id",
            "ciclo_id",
            "talhao_id",
            "farmbox_update",
            "finalizado_colheita",
            "variedade_id",
            "programa_id",
            "id_farmbox",
            "area_colheita",
            "area_planejamento_plantio",
            "map_centro_id",
            "map_geo_points",
            "data_plantio",
            "data_emergencia",
            "inicializado_plantio",
        )

        plantio_by_combo = {
            (p.safra_id, p.ciclo_id, p.talhao_id): p
            for p in plantios_combo_qs
        }

    to_update = []
    to_create = []

    count_alterados = 0
    count_ignorados = 0
    erros = []

    for it, safra, ciclo, talhao in resolvidos_temp:
        try:
            state = it.get("state")
            date_plantio = it.get("date")
            emergence_date = it.get("emergence_date")
            area = it.get("area")
            area_planejamento = it.get("area")
            id_plantio_farmbox = it.get("id")

            variedade_planejada_id = it.get("planned_variety_id")
            variety_id = it.get("variety_id")

            map_centro_id_farm = it.get("centroid")
            map_geo_points_farm = it.get("geo_points")

            total_area_plantada = area_by_farmbox.get(id_plantio_farmbox, area or 0)

            var_planejada = (
                variedade_by_farmbox.get(variedade_planejada_id)
                if variedade_planejada_id
                else None
            )
            var_definitiva = (
                variedade_by_farmbox.get(variety_id)
                if variety_id
                else None
            )

            inst = plantios_by_farmbox.get(id_plantio_farmbox)

            if not inst and safra and ciclo and talhao:
                inst = plantio_by_combo.get((safra.id, ciclo.id, talhao.id))

            if not inst:
                if not (safra and ciclo and talhao):
                    count_ignorados += 1
                    erros.append({
                        "id_farmbox": id_plantio_farmbox,
                        "motivo": "Sem safra/ciclo/talhão para criar.",
                        "name": it.get("name"),
                        "farm_name": it.get("farm_name"),
                        "harvest_name": it.get("harvest_name"),
                    })
                    continue

                novo = Plantio(
                    safra=safra,
                    ciclo=ciclo,
                    talhao=talhao,
                    variedade=var_definitiva or var_planejada,
                    area_colheita=total_area_plantada or area,
                    map_centro_id=map_centro_id_farm,
                    map_geo_points=map_geo_points_farm,
                    id_farmbox=id_plantio_farmbox,
                    area_planejamento_plantio=area_planejamento if (var_planejada or var_definitiva) else None,
                )

                if state == "active" and date_plantio:
                    novo.data_plantio = date_plantio
                    novo.inicializado_plantio = True
                    novo.area_colheita = total_area_plantada

                if emergence_date:
                    novo.data_emergencia = emergence_date

                to_create.append(novo)
                continue

            if inst.farmbox_update:
                inst.id_farmbox = id_plantio_farmbox or inst.id_farmbox

                if area is not None:
                    inst.area_colheita = total_area_plantada
                    inst.area_planejamento_plantio = area_planejamento

                if map_centro_id_farm:
                    inst.map_centro_id = map_centro_id_farm

                if map_geo_points_farm:
                    inst.map_geo_points = map_geo_points_farm

                if state == "active" and date_plantio:
                    inst.data_plantio = date_plantio
                    inst.inicializado_plantio = True
                    inst.area_colheita = total_area_plantada

                if emergence_date:
                    inst.data_emergencia = emergence_date

                if var_definitiva:
                    inst.variedade = var_definitiva
                elif var_planejada:
                    inst.variedade = var_planejada

                count_alterados += 1
            else:
                if map_centro_id_farm:
                    inst.map_centro_id = map_centro_id_farm

                if map_geo_points_farm:
                    inst.map_geo_points = map_geo_points_farm

            to_update.append(inst)

        except Exception as e:
            count_ignorados += 1
            erros.append({
                "id_farmbox": it.get("id"),
                "motivo": str(e),
                "name": it.get("name"),
                "farm_name": it.get("farm_name"),
            })

    with transaction.atomic():
        if to_create:
            for i in range(0, len(to_create), BATCH_SIZE):
                Plantio.objects.bulk_create(
                    to_create[i:i + BATCH_SIZE],
                    batch_size=BATCH_SIZE,
                    ignore_conflicts=False,
                )

        if to_update:
            fields = [
                "id_farmbox",
                "area_colheita",
                "area_planejamento_plantio",
                "map_centro_id",
                "map_geo_points",
                "data_plantio",
                "inicializado_plantio",
                "data_emergencia",
                "variedade",
            ]

            for i in range(0, len(to_update), BATCH_SIZE):
                Plantio.objects.bulk_update(
                    to_update[i:i + BATCH_SIZE],
                    fields,
                    batch_size=BATCH_SIZE,
                )

        if to_create or to_update:
            cache.clear()

        if safra_nome:
            total_now = Plantio.objects.filter(safra__safra=safra_nome).count()
        else:
            payload_safras = {
                str(it.get("harvest_name")).strip()
                for it in payload
                if it.get("harvest_name")
            }

            if len(payload_safras) == 1:
                total_now = Plantio.objects.filter(
                    safra__safra=list(payload_safras)[0]
                ).count()
            else:
                total_now = Plantio.objects.count()

        resp = {
            "msg": "Consulta realizada com sucesso!",
            "total_return": total_now,
            "Total de Talhões alterados": count_alterados,
            "criadas": len(to_create),
            "atualizadas": len(to_update),
            "ignoradas": count_ignorados,

            # aliases novos
            "alteradas_com_farmbox_update": count_alterados,
            "recebidos": len(payload),
            "erros": erros[:50],
        }

        print("resp::", resp)

        return resp

class PlantioViewSet(viewsets.ModelViewSet):
    queryset = Plantio.objects.all().order_by("data_plantio")
    serializer_class = PlantioSerializer
    authentication_classes = (CachedTokenAuthentication,)
    permission_classes = (IsAuthenticated,)

    # --------------------- --------------------- PLANTIO API --------------------- --------------------- #

    @action(detail=True, methods=["POST"])
    def save_load_data(self, request, pk=None):
        if request.user.is_authenticated:
            print(request.data)
            if "plantio_arroz" in request.data:
                try:
                    file = request.FILES["plantio_arroz"]
                    entradas = openpyxl.load_workbook(file, data_only=True)
                    worksheet = entradas["Plantio"]
                    plantios = []

                    # DB CONSULT
                    talhao_list = Talhao.objects.all()
                    variedade_list = Variedade.objects.all()
                    safra = Safra.objects.all()[0]
                    ciclo = Ciclo.objects.all()[2]

                    for col in worksheet.iter_rows(min_row=1, max_col=14, max_row=3000):
                        if col[1].value != None and col[0].value != "ID":
                            id_talhao = col[0].value
                            finalizado = True if col[2].value == "Sim" else False
                            (
                                area_colher,
                                data_plantio,
                                dap,
                                id_variedade,
                            ) = (
                                col[8].value,
                                col[10].value,
                                col[11].value,
                                col[12].value,
                            )

                            if id_talhao:
                                try:
                                    talhao_id = [
                                        x
                                        for x in talhao_list
                                        if x.id_unico == id_talhao
                                    ][0]
                                except Exception as e:
                                    print(f"id sem cadastro: {id_talhao}")
                            else:
                                talhao_id = 0
                            try:
                                variedade_id = [
                                    x for x in variedade_list if x.id == id_variedade
                                ][0]
                            except Exception as e:
                                print(f"variedade sem cadastro: {id_variedade}")

                            try:
                                novo_plantio = Plantio(
                                    safra=safra,
                                    ciclo=ciclo,
                                    talhao=talhao_id,
                                    variedade=variedade_id,
                                    area_colheita=area_colher,
                                    data_plantio=data_plantio,
                                )

                                novo_plantio.save()
                            except Exception as e:
                                print(f"Problema em salvar o plantio: {id_variedade}")
                    qs_plantio = Plantio.objects.all()
                    total_plantado = Plantio.objects.aggregate(Sum("area_colheita"))
                    serializer_plantio = PlantioSerializer(qs_plantio, many=True)
                    response = {
                        "msg": f"Consulta realizada com sucesso!!",
                        "total_return": len(qs_plantio),
                        "Area Total dos Talhoes Plantados": total_plantado,
                        "dados": serializer_plantio.data,
                    }
                    return Response(response, status=status.HTTP_200_OK)
                except Exception as e:
                    response = {"message": f"Ocorreu um Erro: {e}"}
                    return Response(response, status=status.HTTP_400_BAD_REQUEST)
            else:
                response = {"message": "Arquivo desconhecido"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # --------------------- ---------------------- UPDATE PLANTIO API --------------------- ----------------------#
    @action(detail=True, methods=["GET"])
    def get_plantio_from_farmBox(self, request, pk=None):
        if request.user.is_authenticated:
            try:
                # file = request.FILES["plantio_arroz"]
                # file_ = open(os.path.join(settings.BASE_DIR, 'filename'))
                date_file = "2023-05-01"
                with open(f"static/files/dataset-{date_file}.json") as user_file:
                    file_contents = user_file.read()
                    parsed_json = json.loads(file_contents)
                    new_list = parsed_json
                # DB CONSULT
                talhao_list = Talhao.objects.all()
                variedade_list = Variedade.objects.all()
                safra = Safra.objects.all()[1]
                ciclo_list = Ciclo.objects.all()
                projetos = Projeto.objects.all()

                area_total_1 = 0
                area_total_2 = 0
                area_total_3 = 0
                cultura_list = []
                ciclo_and_cultura = []
                ciclo_1 = {}
                ciclo_2 = {}
                ciclo_3 = {}

                for i in new_list:
                    state = i["state"]
                    date_plantio = i["date"]
                    activation_date = ["activation_date"]
                    parcela = i["name"].replace(" ", "")
                    farm_name = i["farm_name"]
                    variedade_name = i["variety_name"]
                    area = i["area"]

                    variedade_planejada = i["planned_variety_name"]
                    cultura_planejada = i["planned_culture_name"]

                    culture_id = i["culture_id"]
                    variety_id = i["variety_id"]
                    fazenda_id = i["farm"]["id"]
                    variedade_planejada_id = i["planned_variety_id"]
                    cultura_planejada_id = i["planned_culture_id"]

                    safra_farm = i["harvest_name"]
                    ciclo_json = i["cycle"]

                    ciclo = ciclo_list[ciclo_json - 1]

                    id_talhao = [
                        x.id_d for x in projetos if x.id_farmbox == fazenda_id
                    ][0]
                    id_variedade = [
                        x
                        for x in variedade_list
                        if x.id_farmbox == variedade_planejada_id
                    ][0]

                    if id_talhao:
                        try:
                            talhao_id = f"{id_talhao}{parcela}"
                            talhao_id = [
                                x for x in talhao_list if x.id_unico == talhao_id
                            ][0]
                        except Exception as e:
                            print(
                                f"{Fore.RED}id sem cadastro: {id_talhao}{parcela} - {farm_name} - Ciclo: {ciclo}{Style.RESET_ALL}"
                            )
                    else:
                        talhao_id = 0
                    try:
                        id_variedade = [
                            x
                            for x in variedade_list
                            if x.id_farmbox == variedade_planejada_id
                        ][0]
                    except Exception as e:
                        print(
                            f"{Fore.RED}variedade sem cadastro: {id_variedade}{Style.RESET_ALL}"
                        )
                    if cultura_planejada:
                        if ciclo_json == 1:
                            if ciclo_1.get(cultura_planejada):
                                area_total = ciclo_1.get(cultura_planejada) + area
                                ciclo_1.update({cultura_planejada: round(area_total)})
                            else:
                                ciclo_1.update({cultura_planejada: round(area)})
                        if ciclo_json == 2:
                            if ciclo_2.get(cultura_planejada):
                                area_total = ciclo_2.get(cultura_planejada) + area
                                ciclo_2.update({cultura_planejada: round(area_total)})
                            else:
                                ciclo_2.update({cultura_planejada: round(area)})
                        if ciclo_json == 3:
                            if ciclo_3.get(cultura_planejada):
                                area_total = ciclo_3.get(cultura_planejada) + area
                                ciclo_3.update({cultura_planejada: round(area_total)})
                            else:
                                ciclo_3.update({cultura_planejada: round(area)})
                print(f"Area Total da Soja Ciclo 1: {area_total_1}")
                print(f"Area Total da Soja Ciclo 2: {area_total_2}")
                print(f"Area Total da Soja Ciclo 3: {area_total_3}")

                print(set(cultura_list))
                print("Ciclo 1")
                for k, v in ciclo_1.items():
                    print(f"Cultura: {k} - Area: {v}")
                print("Ciclo 2")
                for k, v in ciclo_2.items():
                    print(f"Cultura: {k} - Area: {v}")
                print("Ciclo 3")
                for k, v in ciclo_3.items():
                    print(f"Cultura: {k} - Area: {v}")
                qs_plantio = Plantio.objects.filter(safra__safra="2023/2024")

                total_plantado = Plantio.objects.filter(
                    safra__safra="2023/2024", ciclo__ciclo="1"
                ).aggregate(Sum("area_colheita"))

                serializer_plantio = PlantioSerializer(qs_plantio, many=True)
                response = {
                    "msg": f"Consulta realizada com sucesso!!",
                    "total_return": len(qs_plantio),
                    "Area Total dos Talhoes Plantados": total_plantado,
                    "dados": serializer_plantio.data,
                }
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # --------------------- ---------------------- UPDATE PLANTIO API --------------------- ----------------------#

    # SAVE PLANTIO ON NEW SAFRA CICLO
    # @action(detail=True, methods=["POST"])
    # def save_plantio_from_farmBox_json(self, request, pk=None):
    #     if request.user.is_authenticated:
    #         try:
    #             # file = request.FILES["plantio_arroz"]
    #             # file_ = open(os.path.join(settings.BASE_DIR, 'filename'))
    #             # date_file = "2024-06-13 08:07"
    #             date_file = request.data["filename"]
    #             with open(f"static/files/dataset-{date_file}.json") as user_file:
    #                 file_contents = user_file.read()
    #                 parsed_json = json.loads(file_contents)
    #                 new_list = parsed_json
    #             # DB CONSULT
    #             talhao_list = Talhao.objects.all()
    #             variedade_list = Variedade.objects.all()
    #             safra_list = Safra.objects.all()
    #             # safra = Safra.objects.all()[0]
    #             ciclo_list = Ciclo.objects.all()
    #             projetos = Projeto.objects.all()

    #             area_total_1 = 0
    #             area_total_2 = 0
    #             area_total_3 = 0
    #             cultura_list = []
    #             ciclo_and_cultura = []
    #             ciclo_1 = {}
    #             ciclo_2 = {}
    #             ciclo_3 = {}

    #             for i in new_list:
    #                 state = i["state"]
    #                 date_plantio = i["date"]
    #                 activation_date = ["activation_date"]
    #                 parcela = i["name"].replace(" ", "")
    #                 farm_name = i["farm_name"]
    #                 variedade_name = i["variety_name"]
    #                 area = i["area"]
    #                 area_planejamento = i["area"]
    #                 id_plantio_farmbox = i["id"]

    #                 planned_date = None
    #                 if i["planned_date"]:
    #                     planned_date = i["planned_date"].split('T')[0]

    #                 variedade_planejada = i["planned_variety_name"]
    #                 cultura_planejada = i["planned_culture_name"]

    #                 culture_id = i["culture_id"]
    #                 variety_id = i["variety_id"]
    #                 fazenda_id = i["farm"]["id"]
    #                 variedade_planejada_id = i["planned_variety_id"]
    #                 cultura_planejada_id = i["planned_culture_id"]

    #                 map_centro_id_farm = i["centroid"]
    #                 map_geo_points_farm = i["geo_points"]

    #                 safra_farm = i["harvest_name"]
    #                 safra = [x for x in safra_list if x.safra == safra_farm][0]
    #                 ciclo_json = i["cycle"]

    #                 ciclo = ciclo_list[ciclo_json - 1]

    #                 id_talhao = [
    #                     x.id_d for x in projetos if x.id_farmbox == fazenda_id
    #                 ][0]
    #                 id_variedade = [
    #                     x
    #                     for x in variedade_list
    #                     if x.id_farmbox == variedade_planejada_id
    #                 ][0]

    #                 if id_talhao:
    #                     try:
    #                         talhao_id = f"{id_talhao}{parcela}"
    #                         talhao_id = [
    #                             x for x in talhao_list if x.id_unico == talhao_id
    #                         ][0]
    #                     except Exception as e:
    #                         print(f"id sem cadastro: {id_talhao}{parcela}")
    #                 else:
    #                     talhao_id = 0
    #                 try:
    #                     # variedade_id = [
    #                     #     x for x in variedade_list if x.id == id_variedade
    #                     # ][0]
    #                     id_variedade = [
    #                         x
    #                         for x in variedade_list
    #                         if x.id_farmbox == variedade_planejada_id
    #                     ][0]
    #                 except Exception as e:
    #                     print(
    #                         f"{Fore.RED}variedade sem cadastro: {id_variedade}{Style.RESET_ALL}"
    #                     )
    #                 if cultura_planejada:
    #                     try:
    #                         with transaction.atomic():  # Ensu
    #                             novo_plantio = Plantio(
    #                                 safra=safra,
    #                                 ciclo=ciclo,
    #                                 talhao=talhao_id,
    #                                 variedade=id_variedade,
    #                                 area_colheita=area,
    #                                 map_centro_id=map_centro_id_farm,
    #                                 map_geo_points=map_geo_points_farm,
    #                                 id_farmbox=id_plantio_farmbox,
    #                                 # data_prevista_plantio=planned_date,
    #                                 area_planejamento_plantio=area_planejamento,
    #                                 # data_plantio=data_plantio,
    #                             )

    #                             novo_plantio.save()
    #                             print(
    #                                 f"{Fore.GREEN}Novo Plantio salvo com sucesso: {novo_plantio}{Style.RESET_ALL}"
    #                             )
    #                             # print(
    #                             #     f"{Fore.GREEN}Safra/Ciclo: {safra}-{ciclo} - Estado: {state} - Data Plantio: {date_plantio} - Parcela: {parcela} {Style.RESET_ALL}- Fazenda: {farm_name} - Cultura Planejada: {cultura_planejada} Variedade Planejada: {variedade_planejada}|{id_variedade} - Area: {area} - Cultura_ID: {culture_id} - Variedade_planejada_id: {variedade_planejada_id} - Fazenda_ID: {fazenda_id}"
    #                             # )
    #                             # print(
    #                             #     f"{Fore.YELLOW}Safra:{safra}-Ciclo:{ciclo} - Parcela: {talhao_id} - Variedade: {id_variedade} - area: {area}{Style.RESET_ALL}"
    #                             # )
    #                             print("\n")
    #                     except Exception as e:
    #                         print(
    #                             f"{Fore.RED}Problema em salvar o plantio: {id_variedade}{Style.RESET_ALL}{e}"
    #                         )
    #                     if ciclo_json == 1:
    #                         if ciclo_1.get(cultura_planejada):
    #                             area_total = ciclo_1.get(cultura_planejada) + area
    #                             ciclo_1.update({cultura_planejada: round(area_total)})
    #                         else:
    #                             ciclo_1.update({cultura_planejada: round(area)})
    #                     if ciclo_json == 2:
    #                         if ciclo_2.get(cultura_planejada):
    #                             area_total = ciclo_2.get(cultura_planejada) + area
    #                             ciclo_2.update({cultura_planejada: round(area_total)})
    #                         else:
    #                             ciclo_2.update({cultura_planejada: round(area)})
    #                     if ciclo_json == 3:
    #                         if ciclo_3.get(cultura_planejada):
    #                             area_total = ciclo_3.get(cultura_planejada) + area
    #                             ciclo_3.update({cultura_planejada: round(area_total)})
    #                         else:
    #                             ciclo_3.update({cultura_planejada: round(area)})
    #                 else:
    #                     try:
    #                         novo_plantio = Plantio(
    #                             safra=safra,
    #                             ciclo=ciclo,
    #                             talhao=talhao_id,
    #                             variedade=None,
    #                             area_colheita=area,
    #                             programa=None,
    #                             map_centro_id=map_centro_id_farm,
    #                             map_geo_points=map_geo_points_farm,
    #                             id_farmbox=id_plantio_farmbox,
    #                             # data_plantio=data_plantio,
    #                         )
    #                         novo_plantio.save()
    #                         print(
    #                             f"{Fore.GREEN}Novo Plantio salvo com sucesso: {novo_plantio}{Style.RESET_ALL}"
    #                         )
    #                     except Exception as e:
    #                         print(
    #                             f"{Fore.RED}Problema em salvar o plantio Não Planejado: {talhao_id} - {safra} - {ciclo}{Style.RESET_ALL}{e}"
    #                         )

    #             print(f"Area Total da Soja Ciclo 1: {area_total_1}")
    #             print(f"Area Total da Soja Ciclo 2: {area_total_2}")
    #             print(f"Area Total da Soja Ciclo 3: {area_total_3}")

    #             print(set(cultura_list))
    #             print("Ciclo 1")
    #             for k, v in ciclo_1.items():
    #                 print(f"Cultura: {k} - Area: {v}")
    #             print("Ciclo 2")
    #             for k, v in ciclo_2.items():
    #                 print(f"Cultura: {k} - Area: {v}")
    #             print("Ciclo 3")
    #             for k, v in ciclo_3.items():
    #                 print(f"Cultura: {k} - Area: {v}")
    #             qs_plantio = Plantio.objects.filter(safra__safra="2023/2024")
    #             total_plantado = Plantio.objects.filter(
    #                 safra__safra="2023/2024"
    #             ).aggregate(Sum("area_colheita"))
    #             serializer_plantio = PlantioSerializer(qs_plantio, many=True)
    #             response = {
    #                 "msg": f"Consulta realizada com sucesso!!",
    #                 "total_return": len(qs_plantio),
    #                 "Area Total dos Talhoes Plantados": total_plantado,
    #                 "dados": serializer_plantio.data,
    #             }
    #             return Response(response, status=status.HTTP_200_OK)
    #         except Exception as e:
    #             response = {"message": f"Ocorreu um Erro: {e}"}
    #             return Response(response, status=status.HTTP_400_BAD_REQUEST)
    #     else:
    #         response = {"message": "Você precisa estar logado!!!"}
    #         return Response(response, status=status.HTTP_400_BAD_REQUEST)
    
    @action(detail=True, methods=["POST"])
    def save_plantio_from_farmBox_json(self, request, pk=None):
        if not request.user.is_authenticated:
            return Response({"message": "Você precisa estar logado!!!"}, status=status.HTTP_400_BAD_REQUEST)

        try:
            date_file = request.data["filename"]
            with open(f"static/files/dataset-{date_file}.json") as user_file:
                new_list = json.load(user_file)

            talhao_list = Talhao.objects.all()
            variedade_list = Variedade.objects.all()
            safra_list = Safra.objects.all()
            ciclo_list = Ciclo.objects.all()
            projetos = Projeto.objects.all()

            ciclo_1 = {}
            ciclo_2 = {}
            ciclo_3 = {}

            for i in new_list:
                try:
                    parcela = i["name"].replace(" ", "")
                    fazenda_id = i["farm"]["id"]
                    safra_farm = i["harvest_name"]
                    safra = next(x for x in safra_list if x.safra == safra_farm)
                    ciclo_json = i["cycle"]
                    ciclo = ciclo_list[ciclo_json - 1]
                    cultura_planejada = i.get("planned_culture_name")
                    variedade_planejada_id = i.get("planned_variety_id")
                    id_plantio_farmbox = i["id"]
                    map_centro_id_farm = i["centroid"]
                    map_geo_points_farm = i["geo_points"]
                    area = i["area"]
                    area_planejamento = area

                    id_talhao = next((x.id_d for x in projetos if x.id_farmbox == fazenda_id), None)
                    talhao_id = None
                    if id_talhao:
                        talhao_unico = f"{id_talhao}{parcela}"
                        talhao_id = next((x for x in talhao_list if x.id_unico == talhao_unico), None)
                        if not talhao_id:
                            print(f"id sem cadastro: {talhao_unico}")

                    id_variedade = next((x for x in variedade_list if x.id_farmbox == variedade_planejada_id), None)
                    if not id_variedade and cultura_planejada:
                        print(f"Variedade não cadastrada: {variedade_planejada_id}")
                        continue

                    # === atomic POR ITEM ===
                    with transaction.atomic():
                        novo_plantio = Plantio(
                            safra=safra,
                            ciclo=ciclo,
                            talhao=talhao_id,
                            variedade=id_variedade if cultura_planejada else None,
                            area_colheita=area,
                            map_centro_id=map_centro_id_farm,
                            map_geo_points=map_geo_points_farm,
                            id_farmbox=id_plantio_farmbox,
                            area_planejamento_plantio=area_planejamento if cultura_planejada else None,
                        )
                        novo_plantio.save()
                        print(f"✅ Plantio salvo: {novo_plantio}")

                    # Atualiza totais
                    if cultura_planejada:
                        if ciclo_json == 1:
                            ciclo_1[cultura_planejada] = ciclo_1.get(cultura_planejada, 0) + area
                        elif ciclo_json == 2:
                            ciclo_2[cultura_planejada] = ciclo_2.get(cultura_planejada, 0) + area
                        elif ciclo_json == 3:
                            ciclo_3[cultura_planejada] = ciclo_3.get(cultura_planejada, 0) + area

                except Exception as e:
                    print(f"❌ Erro ao salvar plantio ID {i.get('id')}: {e}")
                    continue  # ignora erro e vai pro próximo

            print("Resumo por ciclo:")
            for k, v in ciclo_1.items():
                print(f"Ciclo 1 - {k}: {round(v)}")
            for k, v in ciclo_2.items():
                print(f"Ciclo 2 - {k}: {round(v)}")
            for k, v in ciclo_3.items():
                print(f"Ciclo 3 - {k}: {round(v)}")

            qs_plantio = Plantio.objects.filter(safra__safra="2023/2024")
            total_plantado = qs_plantio.aggregate(Sum("area_colheita"))
            serializer_plantio = PlantioSerializer(qs_plantio, many=True)

            return Response({
                "msg": "Consulta realizada com sucesso!!",
                "total_return": len(qs_plantio),
                "Area Total dos Talhoes Plantados": total_plantado,
                "dados": serializer_plantio.data,
            }, status=status.HTTP_200_OK)

        except Exception as e:
            return Response({"message": f"Ocorreu um Erro: {e}"}, status=status.HTTP_400_BAD_REQUEST)
    # --------------------- ---------------------- UPDATE PLANTIO API FROM FARMBOX START --------------------- ----------------------#
    # @action(detail=True, methods=["GET", "POST"])
    # def update_plantio_from_farmBox(self, request, pk=None):
    #     if request.user.is_authenticated:
    #         try:
    #             new_list = request.data
    #             print('request data: ', new_list)
    #             # file = request.FILES["plantio_arroz"]
    #             # file_ = open(os.path.join(settings.BASE_DIR, 'filename'))
    #             # date_file = "2023-09-02 07:41"
    #             # with open(f"static/files/dataset-{date_file}.json") as user_file:
    #             #     file_contents = user_file.read()
    #             #     parsed_json = json.loads(file_contents)
    #             #     new_list = parsed_json
    #             # DB CONSULT
    #             talhao_list = Talhao.objects.all()
    #             variedade_list = Variedade.objects.all()
    #             safra_list = Safra.objects.all()
    #             safra_list = [s for s in safra_list]
    #             ciclo_list = Ciclo.objects.all()
    #             projetos = Projeto.objects.all()

    #             count_total = 0
    #             ids_farmbox_list = [x['id'] for x in new_list]
    #             print('newList IDs: ', ids_farmbox_list)
    #             plantio_extrato_area = (
    #                 PlantioExtratoArea.objects
    #                 .select_related('plantio')
    #                 .filter(plantio__id_farmbox__in=ids_farmbox_list)
    #                 .filter(ativo=True)
    #                 .values('plantio__id_farmbox')
    #                 .annotate(total_area_plantada=Sum('area_plantada'))
    #             )
    #             print('newList IDs plantio area: ', plantio_extrato_area)
                
    #             dev_mode = True
    #             if dev_mode:
    #                 for i in new_list:
    #                     state = i["state"]
    #                     date_plantio = i["date"]
    #                     emergence_date = i["emergence_date"]
    #                     activation_date = ["activation_date"]
    #                     parcela = i["name"].replace(" ", "")
    #                     farm_name = i["farm_name"]
    #                     variedade_name = i["variety_name"]
    #                     area = i["area"]
    #                     area_planejamento = i["area"]
    #                     id_plantio_farmbox = i["id"]

    #                     planned_date = None
    #                     if i["planned_date"]:
    #                         planned_date = i["planned_date"].split('T')[0]

    #                     variedade_planejada = i["planned_variety_name"]
    #                     cultura_planejada = i["planned_culture_name"]

    #                     culture_id = i["culture_id"]
    #                     variety_id = i["variety_id"]
    #                     fazenda_id = i["farm"]["id"]
    #                     variedade_planejada_id = i["planned_variety_id"]
    #                     cultura_planejada_id = i["planned_culture_id"]

    #                     map_centro_id_farm = i["centroid"]
    #                     map_geo_points_farm = i["geo_points"]

    #                     safra_farm = i["harvest_name"]
    #                     ciclo_json = i["cycle"]

    #                     ciclo = ciclo_list[ciclo_json - 1]
    #                     safra = [s for s in safra_list if s.safra == safra_farm][0]

    #                     id_talhao = [
    #                         x.id_d for x in projetos if x.id_farmbox == fazenda_id
    #                     ][0]

    #                     id_variedade = [
    #                         x
    #                         for x in variedade_list
    #                         if x.id_farmbox == variedade_planejada_id
    #                     ][0]

    #                     if id_talhao:
    #                         try:
    #                             talhao_id = f"{id_talhao}{parcela}"
    #                             talhao_id = [
    #                                 x for x in talhao_list if x.id_unico == talhao_id
    #                             ][0]
    #                         except Exception as e:
    #                             print(
    #                                 f"{Fore.RED}id sem cadastro: {id_talhao}{parcela} - {farm_name} - Ciclo: {ciclo}{Style.RESET_ALL}"
    #                             )
    #                     else:
    #                         talhao_id = 0
    #                     try:
    #                         id_variedade = [
    #                             x
    #                             for x in variedade_list
    #                             if x.id_farmbox == variedade_planejada_id
    #                         ][0]
    #                     except Exception as e:
    #                         print(
    #                             f"{Fore.RED}variedade sem cadastro: {id_variedade}{Style.RESET_ALL}"
    #                         )
                        
                        
    #                     # PEGANDO AREA PLANTADA DO EXTRATO DE PLANTIO, CASO NAO ACHE USE A AREA COMO PADRAO
    #                     get_plantio_area = plantio_extrato_area.filter(plantio__id_farmbox=id_plantio_farmbox).order_by('?').first()
    #                     if get_plantio_area:
    #                         total_area_plantada = get_plantio_area.get('total_area_plantada', 0)  # 0 as a fallback if not found
    #                         print('area planted here: ', total_area_plantada)
    #                     else:
    #                         total_area_plantada = area # If no result found
                        
    #                     if cultura_planejada or variety_id:
    #                         try:
    #                             field_to_update = Plantio.objects.filter(
    #                                 safra=safra, ciclo=ciclo, talhao=talhao_id
    #                             )[0]
    #                             field_to_update.id_farmbox = id_plantio_farmbox
    #                             if field_to_update.farmbox_update == True:
    #                                 if field_to_update.finalizado_colheita == False:
    #                                     # if planned_date:
    #                                     #     field_to_update.data_prevista_plantio = planned_date
    #                                     if area:
    #                                         field_to_update.area_colheita = total_area_plantada
    #                                         field_to_update.area_planejamento_plantio = area_planejamento

    #                                     if map_centro_id_farm:
    #                                         field_to_update.map_centro_id = map_centro_id_farm

    #                                     if map_geo_points_farm:
    #                                         field_to_update.map_geo_points = map_geo_points_farm

    #                                     if state == "active":
    #                                         if date_plantio:
    #                                             field_to_update.data_plantio = date_plantio
    #                                             field_to_update.finalizado_plantio = True
    #                                             field_to_update.area_colheita = total_area_plantada

    #                                         if emergence_date:
    #                                             field_to_update.data_emergencia = emergence_date

    #                                     if variety_id:
    #                                         id_variedade_done = [
    #                                             x
    #                                             for x in variedade_list
    #                                             if x.id_farmbox == variety_id
    #                                         ][0]
    #                                         field_to_update.variedade = id_variedade_done
    #                                     else:
    #                                         field_to_update.variedade = id_variedade
    #                                     field_to_update.save()
    #                                     print(
    #                                         f"{Fore.GREEN}Plantio Alterado com sucesso: {field_to_update} - {safra} - {ciclo} | {Fore.CYAN}{field_to_update.variedade} | {field_to_update.programa}{Style.RESET_ALL}"
    #                                     )
    #                                     print("\n")
    #                                     count_total += 1
    #                             else:    
    #                                 if map_centro_id_farm:
    #                                     field_to_update.map_centro_id = map_centro_id_farm
    #                                 if map_geo_points_farm:
    #                                     field_to_update.map_geo_points = map_geo_points_farm
    #                                 field_to_update.save()
    #                         except IndexError as e:
    #                             print(f"{Fore.RED}❌ IndexError: {e}{Style.RESET_ALL}: Trying to save this now...")
    #                             with transaction.atomic():
    #                                 novo_plantio = Plantio(
    #                                     safra=safra,
    #                                     ciclo=ciclo,
    #                                     talhao=talhao_id,
    #                                     variedade=id_variedade if cultura_planejada else None,
    #                                     area_colheita=area,
    #                                     map_centro_id=map_centro_id_farm,
    #                                     map_geo_points=map_geo_points_farm,
    #                                     id_farmbox=id_plantio_farmbox,
    #                                     area_planejamento_plantio=area_planejamento if cultura_planejada else None,
    #                                 )
    #                                 novo_plantio.save()
    #                                 print(f"✅ Plantio salvo com cultura e variedade planejada: {novo_plantio} \n")
    #                         except Exception as e:
    #                             print(
    #                                 f"{Fore.RED}Problema em salvar o plantio: {talhao_id} - {safra} - {ciclo}{Style.RESET_ALL}{e}"
    #                             )
    #                     else:
    #                         try:
    #                             field_to_update = Plantio.objects.filter(
    #                                 safra=safra, ciclo=ciclo, talhao=talhao_id
    #                             )[0]
    #                             if field_to_update.farmbox_update == True:
    #                                 if area:
    #                                     field_to_update.area_colheita = total_area_plantada
    #                                 if map_centro_id_farm:
    #                                     field_to_update.map_centro_id = map_centro_id_farm
    #                                 if map_geo_points_farm:
    #                                     field_to_update.map_geo_points = map_geo_points_farm
    #                                 field_to_update.variedade = None
    #                                 field_to_update.programa = None
    #                                 field_to_update.id_farmbox = id_plantio_farmbox
    #                                 field_to_update.save()
    #                                 print(
    #                                     f"{Fore.YELLOW}Plantio Alterado com sucesso para SEM VARIEDADE: {field_to_update}- {safra} - {ciclo}{Style.RESET_ALL}"
    #                                 )
    #                                 print("\n")
    #                                 count_total += 1
    #                             else:
    #                                 if map_centro_id_farm:
    #                                     field_to_update.map_centro_id = map_centro_id_farm
    #                                 if map_geo_points_farm:
    #                                     field_to_update.map_geo_points = map_geo_points_farm
    #                                 field_to_update.save()
                                    
    #                         except IndexError as e:
    #                             print(f"{Fore.RED}❌ IndexError: {e}{Style.RESET_ALL}: Trying to save this now...")
    #                             with transaction.atomic():
    #                                 novo_plantio = Plantio(
    #                                     safra=safra,
    #                                     ciclo=ciclo,
    #                                     talhao=talhao_id,
    #                                     variedade=id_variedade if cultura_planejada else None,
    #                                     area_colheita=area,
    #                                     map_centro_id=map_centro_id_farm,
    #                                     map_geo_points=map_geo_points_farm,
    #                                     id_farmbox=id_plantio_farmbox,
    #                                     area_planejamento_plantio=area_planejamento if cultura_planejada else None,
    #                                 )
    #                                 novo_plantio.save()
    #                                 print(f"✅ Plantio salvo sem cultura e variedade planejada: {novo_plantio} \n")
                                
    #                         except Exception as e:
    #                             print(
    #                                 f"{Fore.RED}❌ Problema em salvar o plantio Não Planejado: {talhao_id} - {safra} - {ciclo}{Style.RESET_ALL}{e}"
    #                             )
    #             else:
    #                 print('dev mode')
    #             qs_plantio = Plantio.objects.filter(safra__safra="2023/2024")

    #             # serializer_plantio = PlantioSerializer(qs_plantio, many=True)
    #             response = {
    #                 "msg": f"Consulta realizada com sucesso!!",
    #                 "total_return": len(qs_plantio),
    #                 "Total de Talhões alterados": count_total,
    #                 # 'total soma plantado': plantio_extrato_area
    #                 # "dados": serializer_plantio.data,
    #             }
    #             return Response(response, status=status.HTTP_200_OK)
    #         except Exception as e:
    #             print(f"{Fore.RED}Problema ao ler o arquivo: {Style.RESET_ALL}{e}")
    #             response = {"message": f"Ocorreu um Erro: {e}"}
    #             return Response(response, status=status.HTTP_400_BAD_REQUEST)
    #     else:
    #         response = {"message": "Você precisa estar logado!!!"}
    #         return Response(response, status=status.HTTP_400_BAD_REQUEST)
    

    # @action(detail=True, methods=["GET", "POST"])
    # def update_plantio_from_farmBox(self, request, pk=None):
    #     BATCH_SIZE = 500  # ajuste fino
    #     if not request.user.is_authenticated:
    #         return Response({"message": "Você precisa estar logado!!!"}, status=status.HTTP_400_BAD_REQUEST)

    #     try:
    #         payload = request.data
    #         if not isinstance(payload, (list, tuple)):
    #             return Response({"message": "Payload deve ser uma lista."}, status=status.HTTP_400_BAD_REQUEST)

    #         # -------- 1) Pré-carregamentos em memória (dicts) ----------
    #         talhao_list = Talhao.objects.all().only("id", "id_unico")
    #         variedade_list = Variedade.objects.all().only("id", "id_farmbox")
    #         safra_list = list(Safra.objects.all().only("id", "safra"))
    #         ciclo_list = list(Ciclo.objects.all().only("id"))  # índice (ciclo_json - 1) é usado
    #         projetos = Projeto.objects.all().only("id", "id_farmbox", "id_d")

    #         # Dicts rápidos pra lookup O(1)
    #         # Projeto por id_farmbox -> id_d (prefixo do talhão)
    #         projetos_by_farmbox = {p.id_farmbox: p.id_d for p in projetos}
    #         # Talhão por id_unico
    #         talhao_by_unico = {t.id_unico: t for t in talhao_list}
    #         # Variedade por id_farmbox
    #         variedade_by_farmbox = {v.id_farmbox: v for v in variedade_list}
    #         # Safra por string safra
    #         safra_by_nome = {s.safra: s for s in safra_list}

    #         # -------- 2) Pré-agregações e fetches em bloco ----------
    #         ids_farmbox_list = [it.get("id") for it in payload if "id" in it and it.get("id") is not None]

    #         # Mapa de área plantada (um SELECT + GROUP BY, uma vez só)
    #         plantio_area_qs = (
    #             PlantioExtratoArea.objects
    #             .select_related("plantio")
    #             .filter(plantio__id_farmbox__in=ids_farmbox_list, ativo=True)
    #             .values("plantio__id_farmbox")
    #             .annotate(total_area_plantada=Sum("area_plantada"))
    #         )
    #         area_by_farmbox = {row["plantio__id_farmbox"]: (row["total_area_plantada"] or 0) for row in plantio_area_qs}

    #         # Pegar plantios existentes por id_farmbox (atualizações “certas”)
    #         plantios_by_farmbox = Plantio.objects.filter(id_farmbox__in=ids_farmbox_list).in_bulk(field_name="id_farmbox")

    #         # Também vamos precisar localizar por (safra, ciclo, talhao) quando id_farmbox ainda não estiver no DB
    #         # Para isso, primeiro resolvemos quais chaves (safra_id, ciclo_id, talhao_id) serão usadas
    #         combo_keys = set()
    #         resolvidos_temp = []  # guardamos resoluções básicas para não repetir trabalho
    #         for it in payload:
    #             safra_farm = it.get("harvest_name")
    #             ciclo_json = it.get("cycle")
    #             fazenda_id = it.get("farm", {}).get("id")
    #             parcela = (it.get("name") or "").replace(" ", "")
    #             try:
    #                 safra = safra_by_nome[safra_farm]
    #                 ciclo = ciclo_list[ciclo_json - 1] if ciclo_json else None
    #                 id_d = projetos_by_farmbox.get(fazenda_id)
    #                 talhao_unico = f"{id_d}{parcela}" if id_d else None
    #                 talhao = talhao_by_unico.get(talhao_unico)
    #                 if safra and ciclo and talhao:
    #                     combo_keys.add((safra.id, ciclo.id, talhao.id))
    #                 resolvidos_temp.append((it, safra, ciclo, talhao))
    #             except Exception:
    #                 resolvidos_temp.append((it, None, None, None))

    #         # Buscar de uma vez os plantios que casam pelo trio (safra, ciclo, talhao)
    #         plantios_combo_qs = Plantio.objects.filter(
    #             safra_id__in={k[0] for k in combo_keys},
    #             ciclo_id__in={k[1] for k in combo_keys},
    #             talhao_id__in={k[2] for k in combo_keys},
    #         ).only("id", "safra_id", "ciclo_id", "talhao_id", "farmbox_update", "finalizado_colheita",
    #             "variedade_id", "programa_id", "id_farmbox", "area_colheita", "area_planejamento_plantio",
    #             "map_centro_id", "map_geo_points", "data_plantio", "data_emergencia", "inicializado_plantio")

    #         # Índice por (safra_id, ciclo_id, talhao_id)
    #         plantio_by_combo = {(p.safra_id, p.ciclo_id, p.talhao_id): p for p in plantios_combo_qs}

    #         # -------- 3) Loop: decidir updates/creates sem .save() por item ----------
    #         to_update = []
    #         to_create = []

    #         count_alterados = 0

    #         for (it, safra, ciclo, talhao) in resolvidos_temp:
    #             try:
    #                 state = it.get("state")
    #                 date_plantio = it.get("date")
    #                 emergence_date = it.get("emergence_date")
    #                 parcela = (it.get("name") or "").replace(" ", "")
    #                 farm_name = it.get("farm_name")
    #                 area = it.get("area")
    #                 area_planejamento = it.get("area")
    #                 id_plantio_farmbox = it.get("id")

    #                 planned_date = (it.get("planned_date") or "").split("T")[0] if it.get("planned_date") else None

    #                 variedade_planejada_id = it.get("planned_variety_id")
    #                 variety_id = it.get("variety_id")

    #                 map_centro_id_farm = it.get("centroid")
    #                 map_geo_points_farm = it.get("geo_points")

    #                 # Área plantada: se existir extrato, usa; senão, cai para `area`
    #                 total_area_plantada = area_by_farmbox.get(id_plantio_farmbox, area or 0)

    #                 # Resolve variedades
    #                 var_planejada = variedade_by_farmbox.get(variedade_planejada_id) if variedade_planejada_id else None
    #                 var_definitiva = variedade_by_farmbox.get(variety_id) if variety_id else None

    #                 # 1º caminho: update por id_farmbox (mais específico e barato)
    #                 inst = plantios_by_farmbox.get(id_plantio_farmbox)

    #                 # 2º caminho: se não achou por farmbox, tenta pelo trio (safra,ciclo,talhao)
    #                 if not inst and safra and ciclo and talhao:
    #                     inst = plantio_by_combo.get((safra.id, ciclo.id, talhao.id))

    #                 # Caso CREATE
    #                 if not inst:
    #                     if not (safra and ciclo and talhao):
    #                         # sem chaves mínimas, não tem como criar
    #                         continue
    #                     novo = Plantio(
    #                         safra=safra,
    #                         ciclo=ciclo,
    #                         talhao=talhao,
    #                         variedade=var_definitiva or var_planejada,
    #                         area_colheita=total_area_plantada or area,
    #                         map_centro_id=map_centro_id_farm,
    #                         map_geo_points=map_geo_points_farm,
    #                         id_farmbox=id_plantio_farmbox,
    #                         area_planejamento_plantio=area_planejamento if (var_planejada or var_definitiva) else None,
    #                     )
    #                     # status do plantio
    #                     if state == "active" and date_plantio:
    #                         novo.data_plantio = date_plantio
    #                         novo.inicializado_plantio = True
    #                         novo.area_colheita = total_area_plantada
    #                     if emergence_date:
    #                         novo.data_emergencia = emergence_date
    #                     to_create.append(novo)
    #                     continue

    #                 # Caso UPDATE
    #                 # Se for bloqueado por farmbox_update=False, ainda assim atualizamos mapa para manter coerência
    #                 if inst.farmbox_update:
    #                     # Campos principais
    #                     inst.id_farmbox = id_plantio_farmbox or inst.id_farmbox
    #                     if area is not None:
    #                         inst.area_colheita = total_area_plantada
    #                         inst.area_planejamento_plantio = area_planejamento
    #                     if map_centro_id_farm:
    #                         inst.map_centro_id = map_centro_id_farm
    #                     if map_geo_points_farm:
    #                         inst.map_geo_points = map_geo_points_farm
    #                     if state == "active" and date_plantio:
    #                         inst.data_plantio = date_plantio
    #                         inst.inicializado_plantio = True
    #                         inst.area_colheita = total_area_plantada
    #                     if emergence_date:
    #                         inst.data_emergencia = emergence_date

    #                     # Variedade
    #                     if var_definitiva:
    #                         inst.variedade = var_definitiva
    #                     else:
    #                         inst.variedade = var_planejada or inst.variedade

    #                     count_alterados += 1
    #                 else:
    #                     # Mesmo quando travado, atualiza mapas (barato e útil)
    #                     if map_centro_id_farm:
    #                         inst.map_centro_id = map_centro_id_farm
    #                     if map_geo_points_farm:
    #                         inst.map_geo_points = map_geo_points_farm

    #                 to_update.append(inst)

    #             except Exception as e:
    #                 # Logar, mas não derrubar o lote
    #                 print(f"[update_plantio] Erro processando item {it.get('id')}: {e}")

    #         # -------- 4) Bulk ops em transação ----------
    #         with transaction.atomic():
    #             # creates
    #             if to_create:
    #                 for i in range(0, len(to_create), BATCH_SIZE):
    #                     Plantio.objects.bulk_create(to_create[i:i+BATCH_SIZE], batch_size=BATCH_SIZE, ignore_conflicts=False)

    #             # updates: defina explicitamente os campos
    #             if to_update:
    #                 fields = [
    #                     "id_farmbox", "area_colheita", "area_planejamento_plantio",
    #                     "map_centro_id", "map_geo_points",
    #                     "data_plantio", "inicializado_plantio", "data_emergencia",
    #                     "variedade",
    #                 ]
    #                 for i in range(0, len(to_update), BATCH_SIZE):
    #                     Plantio.objects.bulk_update(to_update[i:i+BATCH_SIZE], fields, batch_size=BATCH_SIZE)
                
    #         # Agora **sempre** limpa cache se houve qualquer alteração:
    #         if to_create or to_update:
    #             cache.clear()

    #         # -------- 5) Resposta ----------
    #         total_now = Plantio.objects.filter(safra__safra="2023/2024").count()
    #         resp = {
    #             "msg": "Consulta realizada com sucesso!",
    #             "total_return": total_now,
    #             "Total de Talhões alterados": count_alterados,
    #             "criadas": len(to_create),
    #             "atualizadas": len(to_update),
    #         }
    #         print('resp::', resp)
    #         return Response(resp, status=status.HTTP_200_OK)

    #     except Exception as e:
    #         print(f"Problema ao processar: {e}")
    #         return Response({"message": f"Ocorreu um Erro: {e}"}, status=status.HTTP_400_BAD_REQUEST)
        
        
    @action(detail=True, methods=["GET", "POST"])
    def update_plantio_from_farmBox(self, request, pk=None):
        if not request.user.is_authenticated:
            return Response(
                {"message": "Você precisa estar logado!!!"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            result = process_farmbox_plantations_payload(request.data)
            return Response(result, status=status.HTTP_200_OK)
        except Exception as e:
            return Response(
                {"message": f"Ocorreu um Erro: {e}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @action(detail=False, methods=["GET"])
    def farmbox_sync_options(self, request):
        if not request.user.is_authenticated:
            return Response(
                {"message": "Você precisa estar logado!!!"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        safras = (
            Safra.objects
            .filter(id_farmbox__isnull=False, ativo=True)
            .order_by("-safra")
        )

        dados = []

        for safra in safras:
            state = FarmboxPlantioSyncState.objects.filter(safra=safra).first()

            dados.append({
                "id": safra.id,
                "safra": safra.safra,
                "id_farmbox": safra.id_farmbox,
                "last_sync_at": state.last_sync_at if state else None,
                "last_total_received": state.last_total_received if state else 0,
            })

        return Response({
            "msg": "Safras carregadas com sucesso.",
            "dados": dados,
        }, status=status.HTTP_200_OK)
    
    @action(detail=False, methods=["POST"])
    def sync_plantio_farmbox(self, request):
        if not request.user.is_authenticated:
            return Response(
                {"message": "Você precisa estar logado!!!"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            safra_id = request.data.get("safra_id")
            updated_since = request.data.get("updated_since")
            force_full = request.data.get("force_full", False)
            dry_run = request.data.get("dry_run", False)

            if not safra_id:
                return Response(
                    {"message": "Informe a safra."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            safra = Safra.objects.filter(id=safra_id, ativo=True).first()

            if not safra:
                return Response(
                    {"message": "Safra não encontrada."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if not safra.id_farmbox:
                return Response(
                    {"message": f"A safra {safra.safra} não possui id_farmbox cadastrado."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            state, _ = FarmboxPlantioSyncState.objects.get_or_create(safra=safra)

            updated_since_ms = None

            if not force_full:
                if updated_since:
                    updated_since_ms = get_milliseconds_from_datetime(updated_since)
                elif state.last_sync_at:
                    updated_since_ms = get_milliseconds_from_datetime(state.last_sync_at)

            farmbox_result = fetch_farmbox_plantations_parallel(
                harvest_id=safra.id_farmbox,
                updated_since_ms=updated_since_ms,
                max_workers=10,
            )

            data = farmbox_result["plantations"]
            farmbox_meta = farmbox_result["meta"]

            if dry_run:
                return Response({
                    "msg": "Busca realizada em modo teste. Nenhum dado foi gravado.",
                    "safra": safra.safra,
                    "id_farmbox": safra.id_farmbox,
                    "updated_since_ms": updated_since_ms,
                    "total_recebido": len(data),
                    "farmbox_meta": farmbox_meta,
                    "preview": data[:3],
                }, status=status.HTTP_200_OK)

            result = process_farmbox_plantations_payload(
                data,
                safra_nome=safra.safra,
            )

            now = timezone.now()

            state.last_sync_at = now
            state.last_updated_since_ms = updated_since_ms
            state.last_total_received = len(data)
            state.last_result = {
                "farmbox_meta": farmbox_meta,
                "processamento": result,
            }
            state.save()

            return Response({
                "msg": "Sincronização Farmbox finalizada com sucesso.",
                "safra": safra.safra,
                "id_farmbox": safra.id_farmbox,
                "updated_since_ms": updated_since_ms,
                "total_recebido_farmbox": len(data),
                "farmbox_meta": farmbox_meta,

                # compatibilidade com log antigo
                "total_return": result.get("total_return", 0),
                "Total de Talhões alterados": result.get(
                    "Total de Talhões alterados",
                    result.get("alteradas_com_farmbox_update", 0),
                ),
                "criadas": result.get("criadas", 0),
                "atualizadas": result.get("atualizadas", 0),
                "ignoradas": result.get("ignoradas", 0),

                # formato novo completo
                "resultado": result,
                "last_sync_at": now,
            }, status=status.HTTP_200_OK)

        except Exception as e:
            return Response(
                {"message": f"Ocorreu um erro ao sincronizar Farmbox: {e}"},
                status=status.HTTP_400_BAD_REQUEST,
            )
            
            
    # --------------------- ---------------------- UPDATE PLANTIO API FROM FARMBOX END--------------------- ----------------------#

    # --------------------- ---------------------- UPDATE GEO POINNTS API FROM FARMBOX START --------------------- ----------------------#
    @action(detail=True, methods=["GET"])
    def update_geopoints(self, request, pk=None):
        if request.user.is_authenticated:
            try:
                date_file = "2023-06-18 11:22- 2023-2024-geral-geo"
                with open(f"static/files/dataset-{date_file}.json") as user_file:
                    file_contents = user_file.read()
                    parsed_json = json.loads(file_contents)
                    new_list = parsed_json
                # DB CONSULT
                talhao_list = Talhao.objects.all()
                variedade_list = Variedade.objects.all()
                safra_list = Safra.objects.all()
                safra_list = [s for s in safra_list]
                ciclo_list = Ciclo.objects.all()
                projetos = Projeto.objects.all()

                count_total = 0
                for i in new_list:
                    state = i["state"]
                    date_plantio = i["date"]
                    emergence_date = i["emergence_date"]
                    activation_date = ["activation_date"]
                    parcela = i["name"].replace(" ", "")
                    farm_name = i["farm_name"]
                    variedade_name = i["variety_name"]
                    area = i["area"]

                    variedade_planejada = i["planned_variety_name"]
                    cultura_planejada = i["planned_culture_name"]

                    culture_id = i["culture_id"]
                    variety_id = i["variety_id"]
                    fazenda_id = i["farm"]["id"]
                    variedade_planejada_id = i["planned_variety_id"]
                    cultura_planejada_id = i["planned_culture_id"]

                    map_centro_id_farm = i["centroid"]
                    map_geo_points_farm = i["geo_points"]

                    safra_farm = i["harvest_name"]
                    ciclo_json = i["cycle"]

                    ciclo = ciclo_list[ciclo_json - 1]
                    safra = [s for s in safra_list if s.safra == safra_farm][0]

                    id_talhao = [
                        x.id_d for x in projetos if x.id_farmbox == fazenda_id
                    ][0]
                    id_variedade = [
                        x
                        for x in variedade_list
                        if x.id_farmbox == variedade_planejada_id
                    ][0]

                    if id_talhao:
                        try:
                            talhao_id = f"{id_talhao}{parcela}"
                            talhao_id = [
                                x for x in talhao_list if x.id_unico == talhao_id
                            ][0]
                        except Exception as e:
                            print(
                                f"{Fore.RED}id sem cadastro: {id_talhao}{parcela} - {farm_name} - Ciclo: {ciclo}{Style.RESET_ALL}"
                            )
                    else:
                        talhao_id = 0
                    try:
                        id_variedade = [
                            x
                            for x in variedade_list
                            if x.id_farmbox == variedade_planejada_id
                        ][0]
                    except Exception as e:
                        print(
                            f"{Fore.RED}variedade sem cadastro: {id_variedade}{Style.RESET_ALL}"
                        )
                    if cultura_planejada or variety_id:
                        try:
                            field_to_update = Plantio.objects.filter(
                                safra=safra, ciclo=ciclo, talhao=talhao_id
                            )[0]
                            if map_centro_id_farm:
                                field_to_update.map_centro_id = map_centro_id_farm

                            if map_geo_points_farm:
                                field_to_update.map_geo_points = map_geo_points_farm

                            field_to_update.save()
                            print(
                                f"{Fore.GREEN}Plantio Alterado com sucesso: {field_to_update}{Style.RESET_ALL}"
                            )
                            print("\n")
                            count_total += 1
                        except Exception as e:
                            print(
                                f"{Fore.RED}Problema em salvar o plantio: {talhao_id} - {safra} - {ciclo}{Style.RESET_ALL}{e}"
                            )

                qs_plantio = Plantio.objects.filter(safra__safra="2023/2024")

                serializer_plantio = PlantioSerializer(qs_plantio, many=True)
                response = {
                    "msg": f"Atualização de Área realizada com sucesso!!",
                    "total_return": len(qs_plantio),
                    "Total de Talhões alterados": count_total,
                    "dados": serializer_plantio.data,
                }
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # --------------------- ---------------------- UPDATE PLANTIO API FROM FARMBOX END--------------------- ----------------------#

    @action(detail=True, methods=["GET"])
    def get_plantio_info(self, request, pk=None):
        if request.user.is_authenticated:
            try:
                qs_plantio_date = Plantio.objects.filter(
                    safra__safra="2023/2024", ciclo="3", finalizado_plantio=True
                )
                data_plantada = {}
                area_total = 0
                for i in qs_plantio_date:
                    area_total += i.area_colheita
                    data_plantada.update({i.variedade.cultura.cultura: area_total})

                total_plantado = Plantio.objects.filter(
                    safra__safra="2023/2024", ciclo="3"
                ).aggregate(Sum("area_colheita"))

                serializer_plantio = PlantioSerializer(qs_plantio_date, many=True)
                response = {
                    "msg": f"Consulta realizada com sucesso!!",
                    "total_return": len(qs_plantio_date),
                    "Area Total dos Talhoes Plantados": total_plantado,
                    "data_plantada": data_plantada,
                    "dados": serializer_plantio.data,
                }
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # --------------------- ---------------------- UPDATE PLANTIO API --------------------- ----------------------#

    @action(detail=False, methods=["GET", "POST"])
    def get_plantio(self, request):
        if request.user.is_authenticated:
            try:
                safra_filter = None
                cicle_filter = None
                try:
                    safra_filter = request.data["safra"]
                    cicle_filter = request.data["ciclo"]
                except Exception as e:
                    print(e)

                if safra_filter is None or cicle_filter is None: 
                    print('safra ou filtro não informado')
                    current_safra = CicloAtual.objects.filter(nome="Colheita")[0]
                    safra_filter = current_safra.safra.safra
                    cicle_filter = current_safra.ciclo.ciclo

                qs = (
                    Plantio.objects.values(
                        "safra__safra",
                        "pk",
                        "ciclo__ciclo",
                        "talhao__id_talhao",
                        "talhao__fazenda__nome",
                        "talhao__fazenda__fazenda__nome",
                        "variedade__cultura__cultura",
                        "variedade__nome_fantasia",
                        "finalizado_plantio",
                        "finalizado_colheita",
                        "area_colheita",
                        "area_parcial",
                        "data_plantio",
                        "ativo",
                        "plantio_descontinuado"
                    )
                    .order_by("talhao__fazenda__nome", "talhao__id_talhao")
                    .filter(
                        safra__safra=safra_filter,
                        ciclo__ciclo=cicle_filter,
                        finalizado_plantio=True,
                    )
                    # .filter(~Q(data_plantio=None))
                )

                qs_annotate = Plantio.objects.filter(
                    safra__safra=safra_filter,
                    ciclo__ciclo=cicle_filter,
                    finalizado_plantio=True,
                )
                res1 = (
                    qs_annotate.values(
                        "talhao__fazenda__nome", "variedade__cultura__cultura"
                    )
                    .order_by("talhao__fazenda__nome")
                    .annotate(area_total=Sum("area_colheita"))
                )
                res2 = (
                    qs_annotate.values(
                        "talhao__fazenda__nome", "talhao__fazenda__fazenda__nome"
                    )
                    .annotate(count=Count("talhao__fazenda__nome"))
                    .order_by("talhao__fazenda__nome")
                )

                # ------------- ------------- START SEPARADO POR PROJETO ------------- -------------#
                resumo = {i["talhao__fazenda__nome"]: {} for i in qs}

                {
                    resumo[i["talhao__fazenda__nome"]].update(
                        {
                            i["talhao__id_talhao"]: {
                                "safra": i["safra__safra"],
                                "ciclo": i["ciclo__ciclo"],
                                "cultura": i["variedade__cultura__cultura"],
                                "variedade": i["variedade__nome_fantasia"],
                                "finalizado_colheita": i["finalizado_colheita"],
                                "id_plantio": i["pk"],
                                "plantio_descontinuado": i["plantio_descontinuado"],
                                "ativo": i["ativo"],
                                "area": (
                                    float(i["area_colheita"])
                                    if i["area_colheita"] is not None
                                    else None
                                ),
                                "area_parcial": (
                                    float(i["area_parcial"])
                                    if i["area_parcial"] is not None
                                    else None
                                ),
                            }
                        }
                    )
                    for i in qs
                }
                # ------------- ------------- END SEPARADO POR PROJETO ------------- -------------#

                # ------------- ------------- START SEPARADO POR FAZENDA > PROJETO ------------- -------------#
                # resumo = {}
                # for i in qs:
                #     resumo[i["talhao__fazenda__fazenda__nome"]] = {
                #         i["talhao__fazenda__nome"]: {}
                #     }

                # for i in qs:
                #     resumo[i["talhao__fazenda__fazenda__nome"]].update(
                #         {i["talhao__fazenda__nome"]: {}}
                #     )
                # for i in qs:
                #     resumo[i["talhao__fazenda__fazenda__nome"]][
                #         i["talhao__fazenda__nome"]
                #     ].update(
                #         {
                #             i["talhao__id_talhao"]: {
                #                 "safra": i["safra__safra"],
                #                 "ciclo": i["ciclo__ciclo"],
                #                 "cultura": i["variedade__cultura__cultura"],
                #                 "variedade": i["variedade__nome_fantasia"],
                #                 "finalizado_colheita": i["finalizado_colheita"],
                #             }
                #         }
                #     )

                # ------------- ------------- END SEPARADO POR FAZENDA > PROJETO ------------- -------------#

                area_total = qs_annotate.aggregate(Sum("area_colheita"))
                projetos = Projeto.objects.values("nome", "fazenda__nome", "id_d")
                resumo_by_farm = []
                for projeto in projetos:
                    filter_array = list(
                        filter(
                            lambda x: x["fazenda"] == projeto["fazenda__nome"],
                            resumo_by_farm,
                        )
                    )
                    # print(filter_array)
                    if len(filter_array) > 0:
                        index_to_update = [
                            i
                            for i, _ in enumerate(resumo_by_farm)
                            if _["fazenda"] == projeto["fazenda__nome"]
                        ][0]
                        resumo_by_farm[index_to_update]["projetos"].append(
                            projeto["nome"]
                        )
                    else:
                        dict_to_insert = {
                            "fazenda": projeto["fazenda__nome"],
                            "projetos": [projeto["nome"]],
                        }
                        resumo_by_farm.append(dict_to_insert)

                response = {
                    "msg": f"Consulta realizada com sucesso!!",
                    "total_return": len(qs),
                    "resumo_safra": res1,
                    "fazenda_grupo_projetos": resumo_by_farm,
                    "projetos": projetos,
                    "resumo_safra_fazenda": res2,
                    "Area Total dos Talhoes Plantados": area_total,
                    "dados": resumo,
                }
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # --------------------- --------------------- END PLANTIO API --------------------- --------------------- #
    
    # --------------------- ---------------------- UPDATE PLANTIO API FARMTRUCK --------------------- ----------------------#

    @action(detail=False, methods=["GET", "POST"])
    def get_plantio_farmtruck(self, request):
        if request.user.is_authenticated:
            try:
                safra_filter = None
                cicle_filter = None
                try:
                    safra_filter = request.data["safra"]
                    cicle_filter = request.data["ciclo"]
                except Exception as e:
                    print(e)

                if safra_filter is None or cicle_filter is None: 
                    print('safra ou filtro não informado')
                    current_safra = CicloAtual.objects.filter(nome="Colheita")[0]
                    safra_filter = current_safra.safra.safra
                    cicle_filter = current_safra.ciclo.ciclo

                safra_filter = "2024/2025" if safra_filter == None else safra_filter
                cicle_filter = "2" if cicle_filter == None else cicle_filter

                qs = (
                    Plantio.objects.values(
                        "safra__safra",
                        "pk",
                        "ciclo__ciclo",
                        "talhao__id_talhao",
                        "talhao__fazenda__nome",
                        "talhao__fazenda__fazenda__nome",
                        "variedade__cultura__cultura",
                        "variedade__nome_fantasia",
                        "finalizado_plantio",
                        "finalizado_colheita",
                        "area_colheita",
                        "area_parcial",
                        "data_plantio",
                    )
                    .order_by("talhao__fazenda__nome", "talhao__id_talhao")
                    .filter(
                        safra__safra=safra_filter,
                        ciclo__ciclo=cicle_filter,
                        finalizado_plantio=True,
                    )
                    # .filter(~Q(data_plantio=None))
                )

                qs_annotate = Plantio.objects.filter(
                    safra__safra=safra_filter,
                    ciclo__ciclo=cicle_filter,
                    finalizado_plantio=True,
                )
                res1 = (
                    qs_annotate.values(
                        "talhao__fazenda__nome", "variedade__cultura__cultura"
                    )
                    .order_by("talhao__fazenda__nome")
                    .annotate(area_total=Sum("area_colheita"))
                )
                res2 = (
                    qs_annotate.values(
                        "talhao__fazenda__nome", "talhao__fazenda__fazenda__nome"
                    )
                    .annotate(count=Count("talhao__fazenda__nome"))
                    .order_by("talhao__fazenda__nome")
                )

                # ------------- ------------- START SEPARADO POR PROJETO ------------- -------------#
                resumo = {i["talhao__fazenda__nome"]: {} for i in qs}

                {
                    resumo[i["talhao__fazenda__nome"]].update(
                        {
                            i["talhao__id_talhao"]: {
                                "safra": i["safra__safra"],
                                "ciclo": i["ciclo__ciclo"],
                                "cultura": i["variedade__cultura__cultura"],
                                "variedade": i["variedade__nome_fantasia"],
                                "finalizado_colheita": i["finalizado_colheita"],
                                "id_plantio": i["pk"],
                                
                                # Área total da parcela/plantio
                                "area": i["area_colheita"],

                                # Mantidos também para usos futuros, caso necessário
                                "area_colheita": i["area_colheita"],
                                "area_parcial": i["area_parcial"],
                            }
                        }
                    )
                    for i in qs
                }
                # ------------- ------------- END SEPARADO POR PROJETO ------------- -------------#

                # ------------- ------------- START SEPARADO POR FAZENDA > PROJETO ------------- -------------#
                # resumo = {}
                # for i in qs:
                #     resumo[i["talhao__fazenda__fazenda__nome"]] = {
                #         i["talhao__fazenda__nome"]: {}
                #     }

                # for i in qs:
                #     resumo[i["talhao__fazenda__fazenda__nome"]].update(
                #         {i["talhao__fazenda__nome"]: {}}
                #     )
                # for i in qs:
                #     resumo[i["talhao__fazenda__fazenda__nome"]][
                #         i["talhao__fazenda__nome"]
                #     ].update(
                #         {
                #             i["talhao__id_talhao"]: {
                #                 "safra": i["safra__safra"],
                #                 "ciclo": i["ciclo__ciclo"],
                #                 "cultura": i["variedade__cultura__cultura"],
                #                 "variedade": i["variedade__nome_fantasia"],
                #                 "finalizado_colheita": i["finalizado_colheita"],
                #             }
                #         }
                #     )

                # ------------- ------------- END SEPARADO POR FAZENDA > PROJETO ------------- -------------#

                area_total = qs_annotate.aggregate(Sum("area_colheita"))
                projetos = Projeto.objects.values("nome", "fazenda__nome", "id_d")
                resumo_by_farm = []
                for projeto in projetos:
                    filter_array = list(
                        filter(
                            lambda x: x["fazenda"] == projeto["fazenda__nome"],
                            resumo_by_farm,
                        )
                    )
                    # print(filter_array)
                    if len(filter_array) > 0:
                        index_to_update = [
                            i
                            for i, _ in enumerate(resumo_by_farm)
                            if _["fazenda"] == projeto["fazenda__nome"]
                        ][0]
                        resumo_by_farm[index_to_update]["projetos"].append(
                            projeto["nome"]
                        )
                    else:
                        dict_to_insert = {
                            "fazenda": projeto["fazenda__nome"],
                            "projetos": [projeto["nome"]],
                        }
                        resumo_by_farm.append(dict_to_insert)

                response = {
                    "msg": f"Consulta realizada com sucesso!!",
                    "total_return": len(qs),
                    "resumo_safra": res1,
                    "fazenda_grupo_projetos": resumo_by_farm,
                    "projetos": projetos,
                    "resumo_safra_fazenda": res2,
                    "Area Total dos Talhoes Plantados": area_total,
                    "dados": resumo,
                }
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # --------------------- --------------------- END PLANTIO API fARMTRUC --------------------- --------------------- #

    # --------------------- --------------------- START PLANTIO API DONE --------------------- --------------------- #

    @action(detail=False, methods=["GET", "POST"])
    def get_plantio_done(self, request):
        if request.user.is_authenticated:
            try:
                safra_filter = request.data["safra"]
                cicle_filter = request.data["ciclo"]

                print(safra_filter)
                print(cicle_filter)
                # safra_filter = request.POST.get("safra")
                # cicle_filter = request.POST.get("ciclo")
                # print(safra_from_request, ciclo_from_request)
                safra_filter = "2023/2024" if safra_filter == None else safra_filter
                cicle_filter = "1" if cicle_filter == None else cicle_filter

                qs = (
                    Plantio.objects.values(
                        "safra__safra",
                        "ciclo__ciclo",
                        "talhao__id_talhao",
                        "talhao__id_unico",
                        "talhao__fazenda__nome",
                        "talhao__fazenda__map_centro_id",
                        "talhao__fazenda__fazenda__nome",
                        "talhao__fazenda__fazenda__capacidade_plantio_ha_dia",
                        "programa__start_date",
                        "variedade__cultura__cultura",
                        "variedade__dias_ciclo",
                        "variedade__cultura__map_color",
                        "variedade__cultura__map_color_line",
                        "variedade__nome_fantasia",
                        "variedade__variedade",
                        "area_colheita",
                        "data_plantio",
                        "map_centro_id",
                        "map_geo_points",
                        "cronograma_programa__0",
                        "finalizado_plantio",
                        "finalizado_colheita",
                        "plantio_descontinuado",
                    )
                    .order_by(
                        "data_plantio", "talhao__fazenda__nome", "talhao__id_talhao"
                    )
                    .filter(safra__safra=safra_filter, ciclo__ciclo=cicle_filter)
                    # .filter(finalizado_plantio=True)
                    .filter(plantio_descontinuado=False)
                    .filter(~Q(programa_id=None))
                )

                qs_planejamento = (
                    PlannerPlantio.objects.select_related(
                        "projeto",
                        "cultura",
                        "ciclo",
                        "cultura",
                        "projeto__fazenda",
                        "safra",
                    )
                    .values(
                        "projeto",
                        "projeto__id",
                        "projeto__nome",
                        "cultura",
                        "variedade",
                        "safra__safra",
                        "ciclo__ciclo",
                        "start_date",
                        "area",
                    )
                    .filter(safra__safra=safra_filter, ciclo__ciclo=cicle_filter)
                )

                prev_date = {}

                for po, i in enumerate(qs):
                    if i["data_plantio"] == None:
                        capacidade_dia = i[
                            "talhao__fazenda__fazenda__capacidade_plantio_ha_dia"
                        ]
                        try:
                            # filtered_planner = qs_planejamento.filter(
                            #     projeto__nome=i["talhao__fazenda__nome"]
                            # )
                            # planner_date = False
                            # if filtered_planner:
                            #     # print("aqui temos planejamneto: , ", filtered_planner)
                            #     current_planner = filtered_planner[0]
                            #     inital_date_planner = current_planner["start_date"]
                            #     planner_date = True

                            # if planner_date:
                            #     start_date = get_base_date(inital_date_planner)
                            # else:
                            start_date = get_base_date(i["programa__start_date"])
                        except Exception as e:
                            print("error :", e)
                        if prev_date.get(i["talhao__fazenda__nome"]):
                            area_atual = prev_date.get(i["talhao__fazenda__nome"])[
                                "area"
                            ]
                            dias_necessarios = round(area_atual / capacidade_dia)
                            qs[po].update(
                                {
                                    "data_plantio": prev_date.get(
                                        i["talhao__fazenda__nome"]
                                    )["data_inicial"]
                                    + datetime.timedelta(days=dias_necessarios)
                                }
                            )
                            prev_date.update(
                                {
                                    i["talhao__fazenda__nome"]: {
                                        "area": area_atual + i["area_colheita"],
                                        "dias_necessários": 0,
                                        "data_inicial": start_date,
                                        "data_final": None,
                                    }
                                }
                            )
                        else:
                            prev_date.update(
                                {
                                    i["talhao__fazenda__nome"]: {
                                        "area": i["area_colheita"],
                                        "dias_necessários": 0,
                                        "data_inicial": start_date,
                                        "data_final": None,
                                    }
                                }
                            )
                            qs[po].update({"data_plantio": start_date})
                print(prev_date)

                # ln = [
                #     {**x, "data_plantio": "2024-01-01"}
                #     if x["data_plantio"] == None
                #     else x
                #     for x in qs
                # ]

                qs_by_day = (
                    Plantio.objects.values(
                        "data_plantio",
                        "talhao__fazenda__nome",
                        "talhao__fazenda__fazenda__nome",
                        "variedade__cultura__cultura",
                    )
                    .annotate(area_total=Sum("area_colheita"))
                    .filter(finalizado_plantio=True, plantio_descontinuado=False)
                    .filter(safra__safra=safra_filter, ciclo__ciclo=cicle_filter)
                    .order_by("data_plantio")
                )
                
                qs_by_day_extrato = (
                    PlantioExtratoArea.objects.select_related(
                        "plantio",
                        "plantio__talhao",
                        "plantio__talhao__fazenda",
                        "plantio__talhao__fazenda__fazenda",
                        "plantio__variedade",
                        "plantio__variedade__cultura",
                    )
                    .annotate(
                        talhao__fazenda__nome=F("plantio__talhao__fazenda__nome"),
                        talhao__fazenda__fazenda__nome=F("plantio__talhao__fazenda__fazenda__nome"),
                        variedade__cultura__cultura=F("plantio__variedade__cultura__cultura"),
                    )
                    .values(
                        "data_plantio",
                        "talhao__fazenda__nome",
                        "talhao__fazenda__fazenda__nome",
                        "variedade__cultura__cultura",
                    )
                    .annotate(area_total=Sum("area_plantada"))
                    .filter(
                        ativo=True,
                        plantio__plantio_descontinuado=False,
                        plantio__safra__safra=safra_filter,
                        plantio__ciclo__ciclo=cicle_filter,
                    )
                    .order_by("data_plantio")
                )

                response = {
                    "msg": f"Consulta realizada com sucesso GetPlantioDone API!! - Safra: {safra_filter} - Ciclo: {cicle_filter}",
                    "total_return": len(qs),
                    "data": qs,
                    "plantio_by_day": qs_by_day,
                    "plantio_by_day_extrato": qs_by_day_extrato,
                    # "resume_by_farm": qsFarm,
                }
                
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # --------------------- --------------------- END PLANTIO API DONE --------------------- --------------------- #

    @action(detail=True, methods=["POST"])
    def update_plantio_data(self, request, pk=None):
        if request.user.is_authenticated:
            print(request.data)
            if "plantio_arroz" in request.data:
                try:
                    file = request.FILES["plantio_arroz"]
                    entradas = openpyxl.load_workbook(file, data_only=True)
                    worksheet = entradas["Plantio"]
                    plantios = []

                    # DB CONSULT
                    talhao_list = Talhao.objects.all()
                    variedade_list = Variedade.objects.all()
                    safra_2022_2023 = 0
                    safra = Safra.objects.all()[safra_2022_2023]
                    ciclo_1 = 0
                    ciclo_2 = 1
                    ciclo_3 = 2
                    ciclo = Ciclo.objects.all()[ciclo_3]

                    for col in worksheet.iter_rows(min_row=1, max_col=14, max_row=3000):
                        if col[1].value != None and col[0].value != "ID":
                            id_talhao = col[0].value
                            finalizado = True if col[2].value == "Sim" else False
                            (
                                area_colher,
                                data_plantio,
                                dap,
                                id_variedade,
                            ) = (
                                col[8].value,
                                col[10].value,
                                col[11].value,
                                col[13].value,
                            )

                            if id_talhao:
                                try:
                                    talhao_id = [
                                        x
                                        for x in talhao_list
                                        if x.id_unico == id_talhao
                                    ][0]
                                except Exception as e:
                                    print(f"id sem cadastro: {id_talhao}")
                            else:
                                talhao_id = 0
                            try:
                                variedade_id = [
                                    x for x in variedade_list if x.id == id_variedade
                                ][0]
                                print(
                                    safra,
                                    ciclo,
                                    talhao_id,
                                    talhao_id.id_unico,
                                    variedade_id,
                                    area_colher,
                                    data_plantio,
                                    finalizado,
                                    dap,
                                )
                            except Exception as e:
                                print(f"variedade sem cadastro: {id_variedade}")
                            try:
                                Plantio.objects.filter(
                                    talhao__id_unico=talhao_id.id_unico,
                                    safra=safra,
                                    ciclo=ciclo,
                                ).update(finalizado_colheita=finalizado)

                            except Exception as e:
                                print(
                                    f"Problema em Atualiar o plantio: {talhao_id} - {e}"
                                )

                    qs_plantio_finalizado = Plantio.objects.filter(
                        finalizado_colheita=True
                    )
                    total_plantado = Plantio.objects.aggregate(Sum("area_colheita"))

                    total_plantado_finalizado = Plantio.objects.filter(
                        finalizado_colheita=True
                    ).aggregate(Sum("area_colheita"))

                    qs_plantio = Plantio.objects.all()
                    serializer_plantio = PlantioSerializer(qs_plantio, many=True)

                    response = {
                        "msg": f"Parcelas Atualizadas com successo!!",
                        "total_return": len(qs_plantio),
                        "Area Total dos Talhoes Plantados": total_plantado,
                        "Area Total dos Talhoes Plantados Finalizados": total_plantado_finalizado,
                        "Quantidade Total de Parcelas Finalizadas": len(
                            qs_plantio_finalizado
                        ),
                        "dados": serializer_plantio.data,
                    }

                    return Response(response, status=status.HTTP_200_OK)
                except Exception as e:
                    response = {"message": f"Ocorreu um Erro: {e}"}
                    return Response(response, status=status.HTTP_400_BAD_REQUEST)
            else:
                response = {"message": "Arquivo desconhecido"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # Plantio.objects.filter(talhao__id_unico="7B13").update(veiculos_carregados=4)

    # --------------------- ---------------------- UPDATE PLANTIO API --------------------- ----------------------#
    @action(detail=False, methods=["GET"])
    def get_plantio_cronograma_programa(self, request):
        if request.user.is_authenticated:
            try:
                farmer_filter_id = 11
                projeto = Projeto.objects.filter(id=farmer_filter_id)[0].nome

                qs = Plantio.objects.values(
                    "id",
                    "talhao__id_talhao",
                    "talhao_id",
                    "talhao__fazenda__nome",
                    "variedade__nome_fantasia",
                    "area_colheita",
                    "data_plantio",
                    # "get_cronograma_programa",
                ).filter(programa_id=6)
                ids_list = qs.values("id")

                qs_filtered = Plantio.objects.filter(id__in=ids_list)

                crono_list = [
                    (x.get_cronograma_programa, x.get_dap) for x in qs_filtered
                ]

                print(crono_list[0][1])

                final_return = []
                for i in crono_list:
                    dict_up = qs.filter(id=i[0][0]["id"])[0]
                    dict_up.update({"DAP": i[1]})
                    dict_up.update({"cronograma": i[0]})
                    final_return.append(dict_up)

                # final_return = [
                #     {
                #         "parcela": i.talhao.id_talhao,
                #         "data plantio": i.data_plantio,
                #         "area plantio": i.area_colheita,
                #         "cultura": i.variedade.cultura.cultura,
                #         "variedade": i.variedade.variedade,
                #         "Cronograma": i.get_cronograma_programa,
                #     }
                #     for i in Plantio.objects.filter(
                #         safra__safra="2023/2024",
                #         ciclo__ciclo="1",
                #         talhao__fazenda_id=farmer_filter_id,
                #     )
                # ]

                response = {
                    "msg": f"Consulta realizada com sucesso!!",
                    "total_return": len(qs),
                    "projeto": projeto,
                    "dados": final_return,
                }
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # --------------------- ---------------------- PLANTIO APLICACOES API START --------------------- ----------------------#

    @action(detail=False, methods=["GET", "POST"])
    def get_plantio_operacoes_detail(self, request):
        print('pega aqui::::')
        if request.user.is_authenticated:
            try:
                safra_filter = request.data["safra"]
                cicle_filter = request.data["ciclo"]
                print(safra_filter)
                print(cicle_filter)
                safra_filter = "2023/2024" if safra_filter == None else safra_filter
                cicle_filter = "1" if cicle_filter == None else cicle_filter

                cache_key_qs_planejamento = f"get_plantio_operacoes_detail_qs_planejamento_{safra_filter}_{cicle_filter}"
                print('cache_key:', cache_key_qs_planejamento)
                qs_planejamento = cache.get(cache_key_qs_planejamento)
                
                use_multi = request.data.get("use_multi", False)
                print('useMulti Hereeee: ', use_multi)
                
                multi_list = request.GET.getlist("multi_ciclos[]")  # ex: ["2", "3"]
                multi_list = ["2", "3"]
                
                if not qs_planejamento:
                    qs_planejamento = (
                        PlannerPlantio.objects.select_related(
                            "projeto",
                            "cultura",
                            "ciclo",
                            "cultura",
                            "projeto__fazenda",
                            "safra",
                        )
                        .values(
                            "projeto",
                            "projeto__id",
                            "projeto__nome",
                            "cultura",
                            "variedade",
                            "safra__safra",
                            "ciclo__ciclo",
                            "start_date",
                            "area",
                        )
                        # .filter(safra__safra=safra_filter, ciclo__ciclo=cicle_filter)
                    )
                    if use_multi and multi_list:
                    # === Forma 1 ===
                        qs_planejamento = qs_planejamento.filter(ciclo__ciclo__in=multi_list, safra__safra=safra_filter)
                    else:
                        # === Forma 2 ===
                        qs_planejamento = qs_planejamento.filter(safra__safra=safra_filter, ciclo__ciclo=cicle_filter)
                    cache.set(cache_key_qs_planejamento, qs_planejamento, timeout=60*5*6)  # cache for 5 minutes

                cache_key_qs_plantio_get_plantio_operacoes_detail = f"get_plantio_operacoes_detail_qs_plantio_{safra_filter}_{cicle_filter}"
                print('cache_key:', cache_key_qs_plantio_get_plantio_operacoes_detail)
                # qs_plantio = cache.get(cache_key_qs_plantio_get_plantio_operacoes_detail)
                # if not qs_plantio:
                qs_plantio = (
                    Plantio.objects.select_related(
                        "safra",
                        "ciclo",
                        "talhao",
                        "fazenda",
                        "programa",
                        "variedade",
                        "variedade__cultura",
                        "talhao__fazenda__fazenda",
                    )
                    .values(
                        "id",
                        "talhao__id_talhao",
                        "talhao__id_unico",
                        "talhao_id",
                        "safra__safra",
                        "ciclo__ciclo",
                        "talhao__fazenda__nome",
                        "talhao__fazenda__id",
                        "talhao__fazenda__fazenda__nome",
                        "talhao__fazenda__fazenda__capacidade_plantio_ha_dia",
                        "talhao__fazenda__fazenda__responsavel_farmbox__id_responsavel_farmbox",
                        "talhao__fazenda__fazenda__encarregado_farmbox__id_responsavel_farmbox",
                        "variedade__nome_fantasia",
                        "variedade__cultura__cultura",
                        "area_colheita",
                        "data_plantio",
                        "data_prevista_plantio",
                        "finalizado_plantio",
                        "inicializado_plantio",
                        "programa",
                        "programa_id",
                        "programa__start_date",
                        "programa__end_date",
                        "programa__nome",
                    )
                    .filter(~Q(programa_id=None))
                    # .filter(safra=s_dict[safra_filter], ciclo=c_dict[cicle_filter])
                    .filter(Q(data_plantio=None))
                    .filter(plantio_descontinuado=False)
                    .filter(finalizado_colheita=False)
                    .filter(ativo=True)
                )
                if use_multi and multi_list:
                    # === Forma 1 ===
                    qs_plantio = qs_plantio.filter(ciclo__ciclo__in=multi_list, safra=s_dict[safra_filter])

                else:
                    # === Forma 2 ===
                    qs_plantio = qs_plantio.filter(safra=s_dict[safra_filter], ciclo=c_dict[cicle_filter])
                    # cache.set(cache_key_qs_plantio_get_plantio_operacoes_detail, qs_plantio, timeout=60*5*6)  # cache for 5 minutes

                qs_programas = Operacao.objects.select_related("maquina").values(
                    "estagio", "programa_id", "prazo_dap", "id","maquina__nome"
                ).filter(ativo=True)

                cache_key_qs_aplicacoes = f"get_plantio_operacoes_detail_qs_aplicacoes_{safra_filter}_{cicle_filter}"
                print('cache_key:', cache_key_qs_aplicacoes)
                # qs_aplicacoes = cache.get(cache_key_qs_aplicacoes)
                # if not qs_aplicacoes:
                qs_aplicacoes = (
                    Aplicacao.objects.select_related(
                        "defensivo",
                        "operacao",
                        "operacao__programa",
                        "operacao__programa__safra",
                        "operacao__programa__ciclo",
                        "operacao__programa__cultura",
                    )
                    .values(
                        "defensivo__produto",
                        "defensivo__tipo",
                        "defensivo__id_farmbox",
                        "dose",
                        "preco",
                        "valor_final",
                        "valor_aplicacao",
                        "operacao",
                        "operacao__estagio",
                        "operacao__prazo_dap",
                        "operacao__programa",
                        "operacao__programa__nome",
                        "operacao__programa__safra__safra",
                        "operacao__programa__ciclo__ciclo",
                        "operacao__programa__cultura__cultura",
                    )
                    .filter(~Q(operacao__programa_id=None))
                    .filter(ativo=True)
                    # .filter(
                    #     operacao__programa__safra=s_dict[safra_filter],
                    #     operacao__programa__ciclo=c_dict[cicle_filter],
                    # )
                )
                
                if use_multi and multi_list:
                    # === Forma 1 ===
                    qs_aplicacoes = qs_aplicacoes.filter(operacao__programa__ciclo__ciclo__in=multi_list, operacao__programa__safra=s_dict[safra_filter])
                else:
                    # === Forma 2 ===
                    qs_aplicacoes = qs_aplicacoes.filter(
                        operacao__programa__safra=s_dict[safra_filter],
                        operacao__programa__ciclo=c_dict[cicle_filter],
                    )
                    # cache.set(cache_key_qs_aplicacoes, qs_aplicacoes, timeout=60*5*6)  # cache for 5 minutes

                final_result = {i["talhao__fazenda__nome"]: {} for i in qs_plantio}
                try:
                    {
                        final_result[i["talhao__fazenda__nome"]].update(
                            {
                                i["talhao__id_talhao"]: {
                                    "safra": i["safra__safra"],
                                    "ciclo": i["ciclo__ciclo"],
                                    "cultura": i["variedade__cultura__cultura"],
                                    "variedade": i["variedade__nome_fantasia"],
                                    "plantio_id": i["id"],
                                    "fazenda_grupo": i[
                                        "talhao__fazenda__fazenda__nome"
                                    ],
                                    "projeto_id": i["talhao__fazenda__id"],
                                    "talhao_id_unico": i["talhao__id_unico"],
                                    "responsavel_id_farmbox": i[
                                        "talhao__fazenda__fazenda__responsavel_farmbox__id_responsavel_farmbox"
                                    ],
                                    "encarregado_id_farmbox": i[
                                        "talhao__fazenda__fazenda__encarregado_farmbox__id_responsavel_farmbox"
                                    ],
                                    "plantio_finalizado": i["finalizado_plantio"],
                                    "inicializado_plantio": i["inicializado_plantio"],
                                    "area_colheita": i["area_colheita"],
                                    "data_plantio": i["data_plantio"],
                                    "data_prevista_plantio": i["data_prevista_plantio"],
                                    "dap": get_dap(i["data_plantio"]),
                                    "programa_id": i["programa"],
                                    "programa": i["programa__nome"],
                                    "programa_start_date": i["programa__start_date"],
                                    "programa_end_date": i["programa__end_date"],
                                    "capacidade_plantio_dia": i[
                                        "talhao__fazenda__fazenda__capacidade_plantio_ha_dia"
                                    ],
                                    "cronograma": [
                                        {
                                            "estagio": x["estagio"],
                                            "estagio_id": x["id"],
                                            "dap": x["prazo_dap"],
                                            "data prevista": get_prev_app_date(
                                                i["data_plantio"], x["prazo_dap"]
                                            ),
                                            "equipamento": x["maquina__nome"],
                                            "produtos": [
                                                {
                                                    "produto": y["defensivo__produto"],
                                                    "tipo": y["defensivo__tipo"],
                                                    "dose": y["dose"],
                                                    "preco" : y["preco"],
                                                    "valor_final": y["valor_final"],
                                                    "valor_aplicacao": y["valor_aplicacao"],
                                                    "id_farmbox": y["defensivo__id_farmbox"],
                                                    "quantidade aplicar": get_quantidade_aplicar(
                                                        y["dose"], i["area_colheita"]
                                                    ),
                                                }
                                                for y in qs_aplicacoes
                                                if x["programa_id"] == i["programa"]
                                                and y["operacao"] == x["id"]
                                            ],
                                        }
                                        for x in qs_programas
                                        if x["programa_id"] == i["programa"]
                                    ],
                                }
                            }
                        )
                        for i in qs_plantio
                    }
                except Exception as e:
                    print("erro ao gerar", e)

                prev_date = {}
                # 50 ha por dia
                # max_day = 50
                today_check = datetime.datetime.now().date()
                # PROGRAMA PARA GERAR DATAS FUTURAS DE ACORDO COM A LÓGICA PARA


                for k, v in final_result.items():
                    filtered_planner = qs_planejamento.filter(projeto__nome=k)
                    planner_date = False
                    if filtered_planner:
                        current_planner = filtered_planner[0]
                        inital_date_planner = current_planner["start_date"]
                        planner_date = True

                    # ✅ estado por fazenda
                    current_date = None
                    remaining_capacity = None

                    # ✅ ordem determinística
                    items = list(v.items())
                    items.sort(key=lambda it: (it[1].get("data_prevista_plantio") or datetime.date(1900,1,1), it[0]))

                    for kk, vv in items:
                        data_plantio = vv["data_plantio"]
                        data_prevista_plantio = vv["data_prevista_plantio"]
                        area_colheita = vv["area_colheita"] or 0
                        capacidade_dia = vv["capacidade_plantio_dia"] or 0
                        start_date = vv["programa_start_date"]

                        # ✅ inicializa base e capacidade do “dia corrente”
                        if current_date is None:
                            if planner_date:
                                current_date = get_base_date(inital_date_planner)
                            else:
                                current_date = get_base_date(start_date)
                            remaining_capacity = capacidade_dia

                        # ✅ se tiver prevista futura, pula pra ela (e reseta capacidade)
                        if data_prevista_plantio and data_prevista_plantio > today_check:
                            if data_prevista_plantio > current_date:
                                current_date = data_prevista_plantio
                                remaining_capacity = capacidade_dia

                        if data_plantio is None:
                            if not capacidade_dia or capacidade_dia <= 0:
                                final_result[k][kk]["data_plantio"] = current_date
                            else:
                                if area_colheita <= remaining_capacity:
                                    final_result[k][kk]["data_plantio"] = current_date
                                    remaining_capacity -= area_colheita
                                else:
                                    faltando = area_colheita - remaining_capacity
                                    dias = math.ceil(faltando / capacidade_dia)
                                    current_date = current_date + datetime.timedelta(days=dias)

                                    consumido_no_dia = faltando % capacidade_dia
                                    remaining_capacity = capacidade_dia - consumido_no_dia if consumido_no_dia else capacidade_dia

                                    final_result[k][kk]["data_plantio"] = current_date

                        # ✅ cronograma (o seu trecho pode ficar igual)
                        for index, vvv in enumerate(final_result[k][kk]["cronograma"]):
                            final_result[k][kk]["cronograma"][index].update(
                                {
                                    "data prevista": final_result[k][kk]["data_plantio"] + datetime.timedelta(days=vvv["dap"] - 1),
                                    "aplicado": False,
                                }
                            )
                            index += 1
                # print(qs_planejamento)

                # RESUMO POR DIA COM TOTAIS DE APLICACOES
                final_by_day = []

                final = []

                def find_exs(x):
                    if x["data"]:
                        return True
                    else:
                        return False

                for k, v in final_result.items():
                    for kk, vv in v.items():
                        final.append({"fazenda": k, "parcela": kk, "dados": vv})
                        cronograma = vv["cronograma"]
                        for kkk in cronograma:
                            data_prev_cronograma = kkk["data prevista"]
                            produtos_cronograma = kkk["produtos"]
                            exists = [
                                [x["data"], ind]
                                for ind, x in enumerate(final_by_day)
                                if x["data"] == data_prev_cronograma
                            ]
                            if exists:
                                indice_data_existente = exists[0][1]
                                dict_to_update = final_by_day[exists[0][1]]["produtos"]

                                for i in produtos_cronograma:
                                    filtered = [
                                        (index, x["produto"], x["quantidade"])
                                        for index, x in enumerate(
                                            final_by_day[exists[0][1]]["produtos"]
                                        )
                                        if x["produto"] == i["produto"]
                                    ]

                                    # add quantity to product that already exists
                                    if filtered:
                                        index_of = filtered[0][0]
                                        value_of_upda = filtered[0][2]
                                        final_by_day[exists[0][1]]["produtos"][
                                            index_of
                                        ].update(
                                            {
                                                "produto": i["produto"],
                                                "tipo": i["tipo"],
                                                "id_farmbox": i["id_farmbox"],
                                                "quantidade": i["quantidade aplicar"]
                                                + value_of_upda,
                                            }
                                        )
                                    else:
                                        dict_to_update.append(
                                            {
                                                "produto": i["produto"],
                                                "tipo": i["tipo"],
                                                "id_farmbox": i["id_farmbox"],
                                                "quantidade": i["quantidade aplicar"],
                                            }
                                        )
                            else:
                                final_by_day.append(
                                    {
                                        "data": data_prev_cronograma,
                                        "produtos": [
                                            {
                                                "produto": x["produto"],
                                                "quantidade": x["quantidade aplicar"],
                                                "tipo": x["tipo"],
                                                "id_farmbox": x["id_farmbox"],
                                            }
                                            for x in produtos_cronograma
                                        ],
                                    }
                                )

                response = {
                    "msg": f"Consulta realizada com sucesso!!",
                    "prev_date": prev_date,
                    "app_date": final_by_day,
                    "total_query_plantio": qs_plantio.count(),
                    "total_return_plantio": len(final_result),
                    "dados": final,
                    # "dados_plantio": qs_plantio,
                    # "total_return_aplicacoes": len(qs_aplicacoes),
                    # "dados_aplicacoes": qs_aplicacoes,
                }
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # --------------------- ---------------------- PLANTIO APLICACOES API END --------------------- ----------------------#

    # --------------------- ---------------------- PLANTIO BIO APLICACOES API START --------------------- ----------------------#

    @action(detail=False, methods=["GET", "POST"])
    def get_plantio_operacoes_detail_biologico_api(self, request):
        if request.user.is_authenticated:
            try:
                safra_filter = request.data["safra"]
                cicle_filter = request.data["ciclo"]
                print(safra_filter)
                print(cicle_filter)
                safra_filter = "2023/2024" if safra_filter == None else safra_filter
                cicle_filter = "1" if cicle_filter == None else cicle_filter
                cicle_fitler = [cicle_filter]

                # cicle_fitler = ["1", "2", "3"]
                qs_planejamento = (
                    PlannerPlantio.objects.select_related(
                        "projeto",
                        "cultura",
                        "ciclo",
                        "cultura",
                        "projeto__fazenda",
                        "safra",
                    )
                    .values(
                        "projeto",
                        "projeto__id",
                        "projeto__nome",
                        "cultura",
                        "variedade",
                        "safra__safra",
                        "ciclo__ciclo",
                        "start_date",
                        "area",
                    )
                    .filter(safra__safra=safra_filter)
                    .filter(ciclo__ciclo__in=cicle_fitler)
                )

                qs_plantio = (
                    Plantio.objects.select_related(
                        "safra",
                        "ciclo",
                        "talhao",
                        "fazenda",
                        "programa",
                        "variedade",
                        "variedade__cultura",
                        "talhao__fazenda__fazenda",
                    )
                    .values(
                        "id",
                        "talhao__id_talhao",
                        "talhao__id_unico",
                        "talhao_id",
                        "safra__safra",
                        "ciclo__ciclo",
                        "talhao__fazenda__nome",
                        "talhao__fazenda__id",
                        "talhao__fazenda__fazenda__nome",
                        "talhao__fazenda__fazenda__capacidade_plantio_ha_dia",
                        "variedade__nome_fantasia",
                        "variedade__cultura__cultura",
                        "area_colheita",
                        "data_plantio",
                        "data_prevista_plantio",
                        "finalizado_plantio",
                        "programa",
                        "programa_id",
                        "programa__start_date",
                        "programa__end_date",
                        "programa__nome",
                    )
                    .filter(~Q(programa_id=None))
                    .filter(safra=s_dict[safra_filter])
                    .filter(ciclo__ciclo__in=cicle_fitler)
                    .filter(Q(data_plantio=None))
                    .filter(plantio_descontinuado=False)
                    .filter(finalizado_colheita=False)
                )

                qs_programas = Operacao.objects.values(
                    "estagio", "programa_id", "prazo_dap", "id"
                ).filter(ativo=True)

                qs_aplicacoes = (
                    Aplicacao.objects.select_related(
                        "defensivo",
                        "operacao",
                        "operacao__programa",
                        "operacao__programa__safra",
                        "operacao__programa__ciclo",
                        "operacao__programa__cultura",
                    )
                    .values(
                        "defensivo__produto",
                        "defensivo__tipo",
                        "defensivo__id_farmbox",
                        "dose",
                        "operacao",
                        "operacao__estagio",
                        "operacao__prazo_dap",
                        "operacao__programa",
                        "operacao__programa__nome",
                        "operacao__programa__safra__safra",
                        "operacao__programa__ciclo__ciclo",
                        "operacao__programa__cultura__cultura",
                    )
                    .filter(~Q(operacao__programa_id=None))
                    .filter(
                        operacao__programa__safra=s_dict[safra_filter],
                        ativo=True,
                    )
                    .filter(operacao__programa__ciclo__ciclo__in=cicle_fitler)
                    .filter(defensivo__tipo='biologico')
                )
                # TODO
                print('tamanho do qs plantio: ', len(qs_plantio))
                final_result = {i["talhao__fazenda__nome"]: {} for i in qs_plantio}
                try:
                    {
                        final_result[i["talhao__fazenda__nome"]].update(
                            {
                                i["talhao__id_talhao"]: {
                                    "safra": i["safra__safra"],
                                    "ciclo": i["ciclo__ciclo"],
                                    "cultura": i["variedade__cultura__cultura"],
                                    "variedade": i["variedade__nome_fantasia"],
                                    "plantio_id": i["id"],
                                    "fazenda_grupo": i[
                                        "talhao__fazenda__fazenda__nome"
                                    ],
                                    "projeto_id": i["talhao__fazenda__id"],
                                    "talhao_id_unico": i["talhao__id_unico"],
                                    "plantio_finalizado": i["finalizado_plantio"],
                                    "area_colheita": i["area_colheita"],
                                    "data_plantio": i["data_plantio"],
                                    "data_prevista_plantio": i["data_prevista_plantio"],
                                    "dap": get_dap(i["data_plantio"]),
                                    "programa_id": i["programa"],
                                    "programa": i["programa__nome"],
                                    "programa_start_date": i["programa__start_date"],
                                    "programa_end_date": i["programa__end_date"],
                                    "capacidade_plantio_dia": i[
                                        "talhao__fazenda__fazenda__capacidade_plantio_ha_dia"
                                    ],
                                    "cronograma": [
                                        {
                                            "estagio": x["estagio"],
                                            "dap": x["prazo_dap"],
                                            "data prevista": get_prev_app_date(
                                                i["data_plantio"], x["prazo_dap"]
                                            ),
                                            "produtos": [
                                                {
                                                    "produto": y["defensivo__produto"],
                                                    "tipo": y["defensivo__tipo"],
                                                    "dose": y["dose"],
                                                    "id_farmbox": y["defensivo__id_farmbox"],
                                                    "quantidade aplicar": get_quantidade_aplicar(
                                                        y["dose"], i["area_colheita"]
                                                    ),
                                                }
                                                for y in qs_aplicacoes
                                                if x["programa_id"] == i["programa"]
                                                and y["operacao"] == x["id"]
                                            ],
                                        }
                                        for x in qs_programas
                                        if x["programa_id"] == i["programa"]
                                    ],
                                }
                            }
                        )
                        for i in qs_plantio
                    }
                except Exception as e:
                    print("erro ao gerar", e)

                prev_date = {}
                # 50 ha por dia
                # max_day = 50

                # print('final result :', final_result)

                # PROGRAMA PARA GERAR DATAS FUTURAS DE ACORDO COM A LÓGICA PARA
                for k, v in final_result.items():
                    # print('chave: ', k)
                    # for parcela, dados in v.items():
                    #     print(f'parcela: {parcela} - Cronograma: ', dados['cronograma'])
                    # print('\n')
                    prev_date.update(
                        {
                            k: {
                                "area": 0,
                                "dias_necessários": 0,
                                "data_inicial": None,
                                "data_final": None,
                            }
                        }
                    )
                    filtered_planner = qs_planejamento.filter(projeto__nome=k)
                    planner_date = False
                    if filtered_planner:
                        # print("aqui temos planejamneto: , ", filtered_planner)
                        current_planner = filtered_planner[0]
                        inital_date_planner = current_planner["start_date"]
                        planner_date = True

                    for kk, vv in v.items():
                        # print("VVV :", vv)
                        # print("\n")
                        projeto_id = vv["projeto_id"]

                        data_plantio = vv["data_plantio"]
                        data_prevista_plantio = vv["data_prevista_plantio"]
                        area_colheita = vv["area_colheita"]
                        start_date = vv["programa_start_date"]
                        end_date = vv["programa_end_date"]
                        cronograma = vv["cronograma"]
                        capacidade_dia = vv["capacidade_plantio_dia"]

                        prev_date[k]["area"] += vv["area_colheita"]
                        prev_date[k]["dias_necessários"] = round(
                            prev_date[k]["area"] / capacidade_dia
                        )
                        if planner_date:
                            prev_date[k]["data_inicial"] = get_base_date(
                                inital_date_planner
                            )
                        else:
                            prev_date[k]["data_inicial"] = get_base_date(start_date)
                        prev_date[k]["data_final"] = prev_date[k][
                            "data_inicial"
                        ] + datetime.timedelta(days=prev_date[k]["dias_necessários"])
                        # ------------HERE is the challenge-------------------#
                        if data_plantio is None:
                            final_result[k][kk].update(
                                {
                                    "data_plantio": data_prevista_plantio if data_prevista_plantio else  prev_date[k]["data_inicial"]
                                    + datetime.timedelta(
                                        days=prev_date[k]["dias_necessários"]
                                    )
                                }
                            )
                        prev_date[k]["dias_necessários"] = round(
                            prev_date[k]["area"] / capacidade_dia
                        )
                        index = 0
                        for vvv in final_result[k][kk]["cronograma"]:
                            final_result[k][kk]["cronograma"][index].update(
                                {
                                    "data prevista": final_result[k][kk]["data_plantio"]
                                    + datetime.timedelta(days=vvv["dap"] - 1),
                                    "aplicado": False,
                                }
                            )
                            index += 1

                # RESUMO POR DIA COM TOTAIS DE APLICACOES
                final_by_day = []

                final = []

                def find_exs(x):
                    if x["data"]:
                        return True
                    else:
                        return False
                count_prod = 0
                for k, v in final_result.items():
                    for kk, vv in v.items():
                        final.append({"fazenda": k, "parcela": kk, "dados": vv})
                        cronograma = vv["cronograma"]
                        for kkk in cronograma:
                            data_prev_cronograma = kkk["data prevista"]
                            produtos_cronograma = kkk["produtos"]
                            exists = [
                                [x["data"], ind]
                                for ind, x in enumerate(final_by_day)
                                if x["data"] == data_prev_cronograma
                            ]
                            if exists:
                                indice_data_existente = exists[0][1]
                                dict_to_update = final_by_day[exists[0][1]]["produtos"]

                                for i in produtos_cronograma:
                                    filtered = [
                                        (index, x["produto"], x["quantidade"])
                                        for index, x in enumerate(
                                            final_by_day[exists[0][1]]["produtos"]
                                        )
                                        if x["produto"] == i["produto"]
                                    ]

                                    # add quantity to product that already exists
                                    if filtered:
                                        index_of = filtered[0][0]
                                        value_of_upda = filtered[0][2]
                                        final_by_day[exists[0][1]]["produtos"][
                                            index_of
                                        ].update(
                                            {
                                                "produto": i["produto"],
                                                "tipo": i["tipo"],
                                                "id_farmbox": i["id_farmbox"],
                                                "quantidade": i["quantidade aplicar"] + value_of_upda,
                                            }
                                        )
                                    else:
                                        dict_to_update.append(
                                            {
                                                "produto": i["produto"],
                                                "tipo": i["tipo"],
                                                "id_farmbox": i["id_farmbox"],
                                                "quantidade": i["quantidade aplicar"],
                                            }
                                        )
                            else:
                                final_by_day.append(
                                    {
                                        "data": data_prev_cronograma,
                                        "produtos": [
                                            {
                                                "produto": x["produto"],
                                                "quantidade": x["quantidade aplicar"],
                                                "tipo": x["tipo"],
                                                "id_farmbox": x["id_farmbox"],
                                            }
                                            for x in produtos_cronograma
                                        ],
                                    }
                                )
                response = {
                    "msg": f"Consulta realizada com sucesso!!",
                    "prev_date": prev_date,
                    "app_date": final_by_day,
                    "total_query_plantio": qs_plantio.count(),
                    "total_return_plantio": len(final_result),
                    # "dados": final,
                    # "dados_plantio": qs_plantio,
                    # "total_return_aplicacoes": len(qs_aplicacoes),
                    # "dados_aplicacoes": qs_aplicacoes,
                }
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # --------------------- ---------------------- PLANTIO APLICACOES API END --------------------- ----------------------#

    @action(detail=False, methods=["GET", "POST"])
    def get_plantio_operacoes_detail_json_program(self, request):
        if request.user.is_authenticated:

            start_time = time.time()  # Start time
            try:
                safra_filter = request.data["safra"]
                cicle_filter = request.data["ciclo"]
                device = None
                if request.data.get("device") is not None:
                    device = request.data['device']
                print('device:', device)
                print('safra filter: ', safra_filter)
                print('cicle filter: ',cicle_filter)
                if device is None:
                    safra_filter = ['2025/2026','2026/2027']    
                    cicle_filter = ['1','2','3']
                else:
                    safra_filter = ["2024/2025"] if safra_filter == None else [safra_filter]
                    cicle_filter = "1" if cicle_filter == None else cicle_filter
                qs_start_time = time.time()

                use_multi = request.data.get("use_multi", False)
                print('useMulti Hereeee againnnn: ', use_multi)
                # use_multi = True
                
                multi_list = request.GET.getlist("multi_ciclos[]")  # ex: ["2", "3"]
                multi_list = ["2", "3"]
                
                if device == 'WEB':
                    cache_key = f"get_plantio_operacoes_detail_json_program_qs_plantio_web_{use_multi}_{safra_filter[0]}_{cicle_filter}"
                    print('cache_key web:', cache_key)
                    # qs_plantio = cache.get(cache_key)
                    # if not qs_plantio:
                    qs_plantio = (
                        Plantio.objects.select_related(
                            "safra",
                            "ciclo",
                            "talhao",
                            "fazenda",
                            "programa",
                            "variedade",
                            "variedade__cultura",
                            "talhao__fazenda",
                            "talhao__fazenda__fazenda",
                        )
                        .values(
                            "id",
                            "talhao__id_talhao",
                            "talhao__id_unico",
                            "talhao_id",
                            "id_farmbox",
                            "safra__safra",
                            "safra__id_farmbox",
                            "ciclo__ciclo",
                            "talhao__fazenda__nome",
                            "talhao__fazenda__id_farmbox",
                            "talhao__fazenda__farmbox_enabled",
                            "talhao__fazenda__farm_applicacoes_enabled",
                            "talhao__fazenda__fazenda__responsavel_farmbox_id",
                            "talhao__fazenda__fazenda__encarregado_farmbox_id",
                            "talhao__fazenda__fazenda__responsavel_farmbox__id_responsavel_farmbox",
                            "talhao__fazenda__fazenda__encarregado_farmbox__id_responsavel_farmbox",
                            "talhao__fazenda__fazenda__nome",
                            "talhao__fazenda__fazenda__capacidade_plantio_ha_dia",
                            "variedade__nome_fantasia",
                            "variedade__cultura__cultura",
                            "area_colheita",
                            "data_plantio",
                            "finalizado_plantio",
                            "inicializado_plantio",
                            "programa",
                            "programa_id",
                            "programa__start_date",
                            "programa__end_date",
                            "programa__nome",
                            "programa__nome_fantasia",
                            "cronograma_programa",
                        )
                        .filter(~Q(programa_id=None))
                        # .filter(safra__safra__in=safra_filter)
                        # .filter(ciclo=c_dict[cicle_filter])
                        .filter(data_plantio__isnull=False)
                        .filter(plantio_descontinuado=False)
                        .filter(finalizado_colheita=False)
                        .filter(ativo=True)
                    )
                    if use_multi and multi_list:
                        # === Forma 1 ===
                        qs_plantio = qs_plantio.filter(ciclo__ciclo__in=multi_list).filter(safra__safra__in=safra_filter)

                    else:
                        # === Forma 2 ===
                        if isinstance(cicle_filter, list):
                            qs_plantio = qs_plantio.filter(
                                ciclo__ciclo__in=cicle_filter,
                                safra__safra__in=safra_filter
                            )
                        else:
                            qs_plantio = qs_plantio.filter(ciclo=c_dict[cicle_filter]).filter(safra__safra__in=safra_filter)
                            # qs_plantio = qs_plantio.filter(
                            #     ciclo__ciclo=cicle_filter,
                            #     safra__safra__in=safra_filter
                            # )
                        
                        # cache.set(cache_key, qs_plantio, timeout=60*5*6)  # cache for 60 minutes
                else:
                    cache_key = f"get_plantio_operacoes_detail_json_program_qs_plantio_{use_multi}_{safra_filter}_{cicle_filter}"
                    print('cache_key:', cache_key)
                    # qs_plantio = cache.get(cache_key)
                    # if not qs_plantio:
                    qs_plantio = (
                        Plantio.objects.select_related(
                            "safra",
                            "ciclo",
                            "talhao",
                            "fazenda",
                            "programa",
                            "variedade",
                            "variedade__cultura",
                            "talhao__fazenda",
                            "talhao__fazenda__fazenda",
                        )
                        .values(
                            "id",
                            "talhao__id_talhao",
                            "talhao__id_unico",
                            "talhao_id",
                            "id_farmbox",
                            "safra__safra",
                            "safra__id_farmbox",
                            "ciclo__ciclo",
                            "talhao__fazenda__nome",
                            "talhao__fazenda__id_farmbox",
                            "talhao__fazenda__farmbox_enabled",
                            "talhao__fazenda__farm_applicacoes_enabled",
                            "talhao__fazenda__fazenda__responsavel_farmbox_id",
                            "talhao__fazenda__fazenda__encarregado_farmbox_id",
                            "talhao__fazenda__fazenda__responsavel_farmbox__id_responsavel_farmbox",
                            "talhao__fazenda__fazenda__encarregado_farmbox__id_responsavel_farmbox",
                            "talhao__fazenda__fazenda__nome",
                            "talhao__fazenda__fazenda__capacidade_plantio_ha_dia",
                            "variedade__nome_fantasia",
                            "variedade__cultura__cultura",
                            "area_colheita",
                            "data_plantio",
                            "finalizado_plantio",
                            "inicializado_plantio",
                            "programa",
                            "programa_id",
                            "programa__start_date",
                            "programa__end_date",
                            "programa__nome",
                            "programa__nome_fantasia",
                            "cronograma_programa",
                        )
                        .filter(~Q(programa_id=None))
                        # .filter(safra__safra__in=safra_filter)
                        .filter(data_plantio__isnull=False)
                        .filter(plantio_descontinuado=False)
                        .filter(finalizado_colheita=False)
                        .filter(ativo=True)
                    )
                    
                    if use_multi and multi_list:
                        # === Forma 1 ===
                        qs_plantio = qs_plantio.filter(ciclo__ciclo__in=multi_list, safra__safra__in=safra_filter)

                    else:
                        # === Forma 2 ===
                        if isinstance(cicle_filter, list):
                            qs_plantio = qs_plantio.filter(
                                ciclo__ciclo__in=cicle_filter,
                                safra__safra__in=safra_filter
                            )
                        else:
                            qs_plantio = qs_plantio.filter(ciclo=c_dict[cicle_filter]).filter(safra__safra__in=safra_filter)
                            # qs_plantio = qs_plantio.filter(
                            #     ciclo__ciclo=cicle_filter,
                            #     safra__safra__in=safra_filter
                            # )

                        # cache.set(cache_key, qs_plantio, timeout=60*5*12)  # cache for 60 minutes
                qs_end_time = time.time()
                print(f"Time for database query: {qs_end_time - qs_start_time:.2f} seconds")
                process_start_time = time.time()
                try:
                    result = [
                        {
                            "fazenda": i["talhao__fazenda__nome"],
                            "parcela": i["talhao__id_talhao"],
                            "plantio_id_farmbox": i["id_farmbox"],
                            "dados": {
                                "safra": i["safra__safra"],
                                "safra_id_farmbox": i["safra__id_farmbox"],
                                "ciclo": i["ciclo__ciclo"],
                                "cultura": i["variedade__cultura__cultura"],
                                "variedade": i["variedade__nome_fantasia"],
                                "plantio_id": i["id"],
                                "projeto_id_farmbox": i["talhao__fazenda__id_farmbox"],
                                "farmbox_enabled": i["talhao__fazenda__farmbox_enabled"],
                                "farm_applicacoes_enabled": i["talhao__fazenda__farm_applicacoes_enabled"],
                                "responsavel_id": i["talhao__fazenda__fazenda__responsavel_farmbox_id"],
                                "encarregado_id": i["talhao__fazenda__fazenda__encarregado_farmbox_id"],
                                "responsavel_id_farmbox": i[
                                    "talhao__fazenda__fazenda__responsavel_farmbox__id_responsavel_farmbox"
                                ],
                                "encarregado_id_farmbox": i[
                                    "talhao__fazenda__fazenda__encarregado_farmbox__id_responsavel_farmbox"
                                ],
                                "fazenda_grupo": i["talhao__fazenda__fazenda__nome"],
                                "talhao_id_unico": i["talhao__id_unico"],
                                "plantio_finalizado": i["finalizado_plantio"],
                                "inicializado_plantio": i["inicializado_plantio"],
                                "area_colheita": i["area_colheita"],
                                "data_plantio": i["data_plantio"],
                                "data_inicio_plantio": i["cronograma_programa"][0][
                                    "Data Plantio"
                                ],
                                "dap": get_dap(
                                    i["cronograma_programa"][0]["Data Plantio"]
                                ),
                                "programa_id": i["programa"],
                                "programa": i["programa__nome"],
                                "programa_start_date": i["programa__start_date"],
                                "programa_end_date": i["programa__end_date"],
                                "capacidade_plantio_dia": i[
                                    "talhao__fazenda__fazenda__capacidade_plantio_ha_dia"
                                ],
                                "cronograma": [
                                    {
                                        **x,
                                        "estagio": x["estagio"]
                                        + "|"
                                        + i["programa__nome_fantasia"],
                                        "estagio_id": x.get("estagio_id") or ""
                                    }
                                    for x in i["cronograma_programa"][1:]
                                ],
                            },
                        }
                        for i in qs_plantio
                    ]
                    process_end_time = time.time()
                    print(f"Time for data processing: {process_end_time - process_start_time:.2f} seconds")
                except Exception as e:
                    print(f"erro ao gerar o cronograma {e}")
                end_time = time.time()
                print(f"Total time: {end_time - start_time:.2f} seconds")
                response = {
                    "msg": f"Retorno com os arquivos Json com Sucesso!!",
                    "total_query_plantio": qs_plantio.count(),
                    "dados_plantio": result,
                }
                end_time = time.time()  # End time
                print(f"Tempo total da requisição: {end_time - start_time:.2f} segundos")
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # --------------------- ---------------------- PLANTIO APLICACOES TESTE JSON FIELD API START --------------------- ----------------------#

    # --------------------- ---------------------- PLANTIO MAP GEO API END --------------------- ----------------------#

    @action(detail=False, methods=["GET", "POST"])
    def get_plantio_detail_map(self, request):
        if request.user.is_authenticated:
            try:
                print('resuest data detaul map: ', request.data)
                safra_filter = None
                cicle_filter = None
                try:
                    safra_filter = request.data["safra"]
                    cicle_filter = request.data["ciclo"]
                except Exception as e:
                    print(e)
                print(safra_filter)
                print(cicle_filter)
                safra_filter = "2023/2024" if safra_filter == None else safra_filter
                cicle_filter = "1" if cicle_filter == None else cicle_filter
                
                
                use_multi = request.data.get("use_multi", '')
                # use_multi = False
                
                multi_list = request.GET.getlist("multi_ciclos[]")  # ex: ["2", "3"]
                multi_list = ["2", "3"]
                

                # cache_key_qs_plantio_map = f"get_plantio_map_{safra_filter}_{cicle_filter}_{use_multi}"
                # print('cache_key:', cache_key_qs_plantio_map)
                # qs_plantio = cache.get(cache_key_qs_plantio_map)
                # if not qs_plantio:
                qs_plantio = (
                    Plantio.objects.select_related(
                        "safra",
                        "ciclo",
                        "talhao",
                        "fazenda",
                        "programa",
                        "variedade",
                        "variedade__cultura",
                        "talhao__fazenda",
                        "talhao__fazenda__fazenda",
                    )
                    .values(
                        "id",
                        "modificado",
                        "talhao__id_talhao",
                        "talhao__id_unico",
                        "talhao_id",
                        "safra__safra",
                        "ciclo__ciclo",
                        "talhao__fazenda__nome",
                        "talhao__fazenda__map_centro_id",
                        "talhao__fazenda__map_zoom",
                        "talhao__fazenda__fazenda__nome",
                        "variedade__nome_fantasia",
                        "variedade__cultura__cultura",
                        "variedade__cultura__map_color",
                        "variedade__cultura__map_color_line",
                        "finalizado_plantio",
                        "finalizado_colheita",
                        "plantio_descontinuado",
                        "inicializado_plantio",
                        "area_colheita",
                        "area_parcial",
                        "data_plantio",
                        "area_planejamento_plantio",
                        "map_centro_id",
                        "map_geo_points",
                    )
                    # .filter(safra=s_dict[safra_filter], ciclo=c_dict[cicle_filter])
                    .filter(safra=s_dict[safra_filter])
                    .filter(plantio_descontinuado=False)
                    .filter(ativo=True)
                    # .filter(variedade__cultura__isnull=False)
                )
                
                if use_multi and multi_list:
                    # === Forma 1 ===
                    qs_plantio = qs_plantio.filter(variedade__cultura__isnull=False)
                    qs_plantio = qs_plantio.filter(ciclo__ciclo__in=multi_list)

                else:
                    # === Forma 2 ===
                    qs_plantio = qs_plantio.filter(ciclo=c_dict[cicle_filter])
                    
                    # cache.set(cache_key_qs_plantio_map, qs_plantio, timeout=60*5*6)  # cache for 5 minutes
                result = [
                    {
                        "fazenda": i["talhao__fazenda__nome"],
                        "parcela": i["talhao__id_talhao"],
                        "dados": {
                            "safra": i["safra__safra"],
                            "ciclo": i["ciclo__ciclo"],
                            "cultura": i["variedade__cultura__cultura"],
                            "variedade": i["variedade__nome_fantasia"],
                            "plantio_id": i["id"],
                            "finalizado_plantio": i["finalizado_plantio"],
                            # "finalizado_colheita": True if i["modificado"] < datetime.datetime.strptime("2023-12-30", '%Y-%m-%d') else False,
                            "finalizado_colheita": i["finalizado_colheita"],
                            "plantio_descontinuado": i["plantio_descontinuado"],
                            "fazenda_grupo": i["talhao__fazenda__fazenda__nome"],
                            "talhao_id_unico": i["talhao__id_unico"],
                            "inicializado_plantio": i["inicializado_plantio"],
                            "area_colheita": i["area_colheita"],
                            "area_parcial": i["area_parcial"],
                            "data_plantio": i["data_plantio"],
                            "area_planejamento_plantio": i["area_planejamento_plantio"],
                            "map_geo_points": i["map_geo_points"],
                            "map_geo_points_center": i["map_centro_id"],
                            "variedade_color": i["variedade__cultura__map_color"],
                            "variedade_color_line": i[
                                "variedade__cultura__map_color_line"
                            ],
                            "projeto_map_centro_id": i[
                                "talhao__fazenda__map_centro_id"
                            ],
                            "projeto_map_zoom": i["talhao__fazenda__map_zoom"],
                        },
                    }
                    for i in qs_plantio
                ]

                response = {
                    "msg": f"Retorno com os arquivos DE MAPAS com Sucesso!!",
                    "total_query_plantio": qs_plantio.count(),
                    "dados_plantio": result,
                }
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # --------------------- ---------------------- PLANTIO UPDATE APLICATION FIELD API START --------------------- ----------------------#

    # --------------------- ---------------------- PLANTIO PRODUTIVIDADE MAP API START --------------------- ----------------------#
    @action(detail=False, methods=["GET", "POST"])
    def get_produtividade_plantio(self, request):
        if request.user.is_authenticated:
            try:
                safra_filter = None
                cicle_filter = None
                print('resuest data: ', request.data)
                try:
                    safra_filter = request.data["safra"]
                    cicle_filter = request.data["ciclo"]
                except Exception as e:
                    print(e)
                safra_filter = "2023/2024" if safra_filter == None else safra_filter
                cicle_filter = "1" if cicle_filter == None else cicle_filter
                
                use_multi = request.data.get("use_multi", '')
                # use_multi = False
                
                multi_list = request.GET.getlist("multi_ciclos[]")  # ex: ["2", "3"]
                multi_list = ["2", "3"]
                

                qs_colheita = Colheita.objects.values(
                    "plantio__id",
                    "plantio__talhao__fazenda__nome",
                    "plantio__talhao__id_talhao",
                    "plantio__area_colheita",
                    "plantio__finalizado_colheita",
                    "plantio__area_parcial",
                ).annotate(
                    peso_kg=Round((Sum("peso_scs_limpo_e_seco") * 60), precision=2),
                    peso_scs=Round(Sum("peso_scs_limpo_e_seco"), precision=2),
                    # produtividade=Round(
                    #     ("peso_scs" / "plantio__area_colheita"),
                    #     precision=2,
                    #     output_field=DecimalField(),
                    # ),
                )
                qs_plantio = Plantio.objects.values(
                    "id",
                    "modificado",
                    "talhao__id_talhao",
                    "talhao__id_unico",
                    "talhao_id",
                    "safra__safra",
                    "ciclo__ciclo",
                    "talhao__fazenda__nome",
                    "talhao__fazenda__map_centro_id",
                    "talhao__fazenda__map_zoom",
                    "talhao__fazenda__fazenda__nome",
                    "talhao__fazenda__id_farmbox",
                    "id_farmbox",
                    "variedade__nome_fantasia",
                    "variedade__cultura__cultura",
                    "variedade__cultura__map_color",
                    "variedade__cultura__map_color_line",
                    "finalizado_plantio",
                    "finalizado_colheita",
                    "inicializado_plantio",
                    "area_planejamento_plantio",
                    "area_colheita",
                    "area_parcial",
                    "map_centro_id",
                    "map_geo_points",
                ).filter(
                    safra=s_dict[safra_filter],
                    plantio_descontinuado=False,
                    ativo=True
                )
                
                
                if use_multi and multi_list:
                    # === Forma 1 ===
                    qs_plantio = qs_plantio.filter(variedade__cultura__isnull=False)
                    qs_plantio = qs_plantio.filter(ciclo__ciclo__in=multi_list)

                else:
                    # === Forma 2 ===
                    qs_plantio = qs_plantio.filter(ciclo=c_dict[cicle_filter])

                result = [x for x in qs_plantio]
                for i in qs_colheita:
                    for j in result:
                        # dateFilt = "2023-12-30"
                        # j["finalizado_colheita"] = True if j["modificado"] < datetime.datetime.strptime(dateFilt, '%Y-%m-%d') else False
                        if i["plantio__id"] == j["id"]:
                            j["peso_kg"] = i["peso_kg"]
                            j["peso_scs"] = i["peso_scs"]
                            if i["plantio__finalizado_colheita"] == True:
                                j["produtividade"] = (
                                    i["peso_scs"] / i["plantio__area_colheita"]
                                )
                            else:
                                area_parcial = (
                                    i["plantio__area_parcial"]
                                    if i["plantio__area_parcial"]
                                    else None
                                )
                                j["produtividade"] = (
                                    i["peso_scs"] / area_parcial if area_parcial else 0
                                )

                response = {
                    "msg": f"Retorno com os arquivos DE MAPAS e Produtividades com Sucesso!!",
                    # "total_query_plantio": qs_plantio.count(),
                    # "dados_colheita": qs_colheita,
                    "dados_plantio": result,
                }
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # --------------------- ---------------------- PLANTIO PRODUTIVIDADE MAP API END --------------------- ----------------------#
    @staticmethod
    def run_plantio_update_task(task_id, user_id, params):
        task = None

        try:
            close_old_connections()

            task = BackgroundTaskStatus.objects.get(task_id=task_id)
            task.status = "running"
            task.started_at = dateTimeTask.now()
            task.save(update_fields=["status", "started_at"])

            id_list = [x["id"] for x in params]

            plantios_dict = {
                p.id: p
                for p in Plantio.objects.select_related("talhao__fazenda").filter(id__in=id_list)
            }

            list_updated = []
            updated_instances = []

            for i in params:
                plantio = plantios_dict.get(i["id"])
                if not plantio:
                    continue

                index = get_index_dict_estagio(
                    plantio.cronograma_programa,
                    i["estagio"]
                )

                new_value = not plantio.cronograma_programa[index]["aplicado"]
                plantio.cronograma_programa[index]["aplicado"] = new_value
                plantio.save()

                updated_instances.append(plantio)

                updated = {
                    "talhao": plantio.talhao.id_talhao,
                    "estagio": plantio.cronograma_programa[index]["estagio"],
                    "situacao": plantio.cronograma_programa[index]["aplicado"],
                }
                list_updated.append(updated)

            for instance in updated_instances[:1]:
                post_save.send(sender=Plantio, instance=instance, created=False)

            task.status = "done"
            task.ended_at = dateTimeTask.now()
            task.result = {"updated": list_updated}
            task.save(update_fields=["status", "ended_at", "result"])

        except OperationalError as e:
            try:
                close_old_connections()
                task = task or BackgroundTaskStatus.objects.filter(task_id=task_id).first()
                if task:
                    task.status = "failed"
                    task.ended_at = dateTimeTask.now()
                    task.result = {
                        **(task.result or {}),
                        "error": f"Erro de conexão com banco: {str(e)}"
                    }
                    task.save(update_fields=["status", "ended_at", "result"])
            except Exception:
                pass

            print("Erro de conexão com banco na thread:", e)

        except Exception as e:
            try:
                close_old_connections()
                task = task or BackgroundTaskStatus.objects.filter(task_id=task_id).first()
                if task:
                    task.status = "failed"
                    task.ended_at = dateTimeTask.now()
                    task.result = {
                        **(task.result or {}),
                        "error": str(e)
                    }
                    task.save(update_fields=["status", "ended_at", "result"])
            except Exception:
                pass

            print("Erro na run_plantio_update_task:", e)

        finally:
            close_old_connections()
            try:
                connection.close()
            except Exception:
                pass
            
    
    @action(detail=False, methods=["GET", "POST", "PUT"])
    def update_aplication_plantio(self, request, pk=None):

        if not request.user.is_authenticated:
            return Response(
                {"message": "Você precisa estar logado!"},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            params = request.data.get("data", [])

            if not isinstance(params, list) or not params:
                return Response(
                    {"message": "Payload inválido"},
                    status=status.HTTP_400_BAD_REQUEST
                )

            id_list = [x["id"] for x in params if x.get("id")]

            # ⚠️ Verificar concorrência para os mesmos plantios
            conflict_tasks = BackgroundTaskStatus.objects.filter(
                Q(status="pending") | Q(status="running"),
                task_name="update_aplication_plantio",
                result__ids__overlap=id_list
            )

            if conflict_tasks.exists():
                return Response(
                    {
                        "message": "Já existe uma tarefa em andamento para esses Plantios. Aguarde sua conclusão antes de iniciar uma nova."
                    },
                    status=status.HTTP_409_CONFLICT
                )

            # 🆕 Criar task
            task_id = str(uuid.uuid4())

            BackgroundTaskStatus.objects.create(
                task_id=task_id,
                task_name="update_aplication_plantio",
                status="pending",
                result={"ids": id_list},
            )

            user_id = request.user.id

            # ▶️ Iniciar a thread SOMENTE após commit
            transaction.on_commit(
                lambda: Thread(
                    target=self.run_plantio_update_task,
                    args=(task_id, user_id, params),
                    daemon=True
                ).start()
            )

            return Response(
                {
                    "message": "Tarefa iniciada com sucesso!",
                    "task_id": task_id
                },
                status=status.HTTP_202_ACCEPTED
            )

        except Exception as e:
            return Response(
                {"message": f"Erro ao iniciar a tarefa: {e}"},
                status=status.HTTP_400_BAD_REQUEST
            )
            
    # @action(detail=False, methods=["GET", "POST", "PUT"])
    # def update_aplication_plantio(sef, request, pk=None):
    #     if request.user.is_authenticated:
    #         try:
    #             params = request.data["data"]
    #             print(params)
                
    #             id_list = [x["id"] for x in params]
    #             print("list of IDS: ", id_list)
                
    #             list_updated = []
    #             updated_instances = []
                
    #             plantios_dict = {
    #                 p.id: p for p in Plantio.objects.select_related('talhao__fazenda').filter(id__in=id_list)
    #             }
                
    #             for i in params:
    #                 try:
    #                     # CASO DE ALGUM PROBLEMA, SÓ TRAZER DE VOLTA O UPDATE_FIELD COMENTADO ABAIXO E COMENTAR O DE CIMA
    #                     # update_field = Plantio.objects.get(pk=i["id"])
    #                     update_field = plantios_dict.get(i["id"])
    #                     if not update_field:
    #                         print(f"Plantio ID {i['id']} não encontrado.")
    #                         continue
                        
    #                     index = get_index_dict_estagio(
    #                         update_field.cronograma_programa, i["estagio"]
    #                     )
                        
    #                     print(
    #                         f"{update_field.talhao.fazenda.nome} - {update_field.talhao.id_talhao}"
    #                     )
    #                     print(update_field.cronograma_programa[index]["estagio"])
    #                     print(update_field.cronograma_programa[index]["aplicado"])
    #                     print("\n")
    #                     field_to_update = update_field.cronograma_programa[index][
    #                         "aplicado"
    #                     ]

    #                     # new_value = None
    #                     # if field_to_update == True:
    #                     #     new_value = False

    #                     # if field_to_update == False:
    #                     #     new_value = True

    #                     new_value = not field_to_update

    #                     update_field.cronograma_programa[index]["aplicado"] = new_value

    #                     update_field.save()
    #                     updated_instances.append(update_field)

    #                     updated = {
    #                         "talhao": update_field.talhao.id_talhao,
    #                         "estagio": update_field.cronograma_programa[index][
    #                             "estagio"
    #                         ],
    #                         "situação": update_field.cronograma_programa[index][
    #                             "aplicado"
    #                         ],
    #                     }
    #                     print("updated at: ", updated)
    #                     list_updated.append(updated)
    #                 except Exception as e:
    #                     print("Erro ao atualizar a Ap no DB", e)
    #             # Ensure atomicity using transaction.atomic
                
    #             with transaction.atomic():        
    #                 # Plantio.objects.bulk_update(updated_instances, ['cronograma_programa'])
    #                 for instance in updated_instances[0:1]:
    #                     post_save.send(sender=Plantio, instance=instance, created=False)
    #                     print('signals sent!!')

    #             response = {
    #                 "msg": "Atualização realizada com sucesso!",
    #                 "data": params,
    #                 "result": list_updated,
    #             }
    #             return Response(response, status=status.HTTP_200_OK)
    #         except Exception as e:
    #             response = {"message": f"Ocorreu um Erro: {e}"}
    #             return Response(response, status=status.HTTP_400_BAD_REQUEST)

    #     else:
    #         response = {"message": "Você precisa estar logado!!!"}
    #         return Response(response, status=status.HTTP_400_BAD_REQUEST)

    def save_app_farmbox(self, parsed_json):
        try:
            app_id_farm = parsed_json["plantations"][0]['plantation']['farm_name']
            number_app = parsed_json['code']
            name_app_op = parsed_json['inputs'][0]['input']['name']
            app_name = f'{number_app} - {name_app_op}'
            nova_app = AppFarmboxIntegration(
                app_nuumero=app_name,
                app_fazenda=app_id_farm,
                app=parsed_json
            )
            nova_app.save()
            print("AppFarmboxIntegration saved successfully!")
        except Exception as e:
            print('Problem saving new Application:', e)

    @action(detail=False, methods=["POST", "PUT"])
    def open_app_farm_applicacoes(self, request, pk=None):
        from diamante.farm_applicacoes.services import open_internal_application
        from rest_framework.exceptions import ValidationError

        if not (request.user.is_superuser or request.user.has_perm("diamante.add_appfarmboxintegration") or request.user.has_perm("diamante.change_plantio")):
            return Response({"message": "Sem permissão para abrir aplicações."}, status=403)
        try:
            document = open_internal_application(request.data.get("data"))
        except ValidationError as exc:
            return Response({"message": "Dados inválidos.", "result": exc.detail}, status=400)
        return Response({"msg": "APP Aberta com sucesso!!", "status": 201,
                         "result": json.dumps(document, ensure_ascii=False)}, status=201)

    # TODO
    @action(detail=False, methods=["GET", "POST", "PUT"])
    def open_app_farmbox(self, request, pk=None):
        if request.user.is_authenticated:
            try:
                start_total = time.perf_counter()
                params = request.data["data"]
                print('Abrindo Aplicação')
                # print('Params from Farmbox: ', params)
                start_inputs = time.perf_counter()
                old_inputs = params.get('inputs')
                print('old paramsss::', params)
                print('\n')
                new_inputs = [
                    {**item, "input_id": 156297} if item.get("input_id") == 154220 else item
                    for item in old_inputs
                ]
                params['inputs'] = new_inputs
                logger.info('inputs processing time: %.4fs', time.perf_counter() - start_inputs)
                # logger.info('using new inputs:', params)
                
                url = "https://farmbox.cc/api/v1/applications"
                payload = params
                headers = {
                    "content-type": "application/json",
                    "Authorization": FARMBOX_ID,
                }
                start_request = time.perf_counter()
                
                # para testes
                # response_farm = SimpleNamespace(status_code=201, text="Mocked success")
                
                response_farm = requests.post(url, data=json.dumps(payload), headers=headers)
                logger.info('request time: %.4fs', time.perf_counter() - start_request)
                
                logger.info(f'responseAll from farmbox: {response_farm}')
                print('\n\n')
                logger.info(f'response: {response_farm.status_code}')

                if response_farm.status_code == 201:
                    parsed_json = json.loads(response_farm.text)
                    
                    # START SAVE HERE
                    logger.info('Start save app from  FarmBox')
                    Thread(target=self.save_app_farmbox, args=(parsed_json,)).start()
                    logger.info('Finish off save app from  FarmBox')
                    logger.info('total time: %.4fs', time.perf_counter() - start_total)
                    response = {
                        "msg": "APP Aberta com sucesso!!",
                        "data": params,
                        "status": response_farm.status_code,
                        "result": response_farm.text,
                    }
                    return Response(response, status=status.HTTP_201_CREATED)
                else:
                    response = {
                        "msg": "Problema em abrir a Aplicação!!",
                        "data": params,
                        "status": response_farm.status_code,
                        "result": response_farm.text,
                    }
                    return Response(response, status=status.HTTP_400_BAD_REQUEST)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=["GET", "POST"])
    def get_plantio_calendar_done(self, request, pk=None):
        if request.user.is_authenticated:
            try:
                safra_filter = "2023/2024"
                cicle_filter = "3"
                if request.data["safra"]:
                    safra_filter = request.data["safra"]
                if request.data["ciclo"]:
                    cicle_filter = request.data["ciclo"]
                qs = (
                    Plantio.objects.filter(
                        safra__safra=safra_filter,
                        finalizado_plantio=True,
                        plantio_descontinuado=False,
                    )
                    .filter(~Q(variedade__cultura__cultura="Milheto"))
                    .values(
                        "talhao__fazenda__nome",
                        "variedade__cultura__cultura",
                        "variedade__variedade",
                        "ciclo__ciclo",
                    )
                    .annotate(
                        month=ExtractMonth("data_plantio"),
                        year=ExtractYear("data_plantio"),
                        area_total=Sum("area_colheita"),
                    )
                    .order_by("year", "ciclo__ciclo", "month", "talhao__fazenda__nome")
                )
                response = {
                    "msg": "Consulta realizada com sucesso!!",
                    "data": qs,
                }
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)

        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # --------------------- ---------------------- PLANTIO UPDATE APLICATION FIELD API END --------------------- ----------------------#

    # @action(detail=False, methods=["GET"])
    # def get_new_information(self, request, pk=None):
    #     if request.user.is_authenticated:
    #         try:
    #             print("successfull")
    # data = mongo_api.read_data_from_db(db_name)
    #             response = {
    #                 "msg": f"Consulta realizada com sucesso!!",
    #                 "dados": data,
    #             }
    #             return Response(response, status=status.HTTP_200_OK)
    #         except Exception as e:
    #             print("error")
    #             response = f"erro na requisição: {e}"
    #             return Response(response, status=status.HTTP_400_BAD_REQUEST)
    #     else:
    #         response = {"message": "Você precisa estar logado!!!"}
    #         return Response(response, status=status.HTTP_400_BAD_REQUEST)

    # --------------------- ---------------------- DEFENSIVOS API START --------------------- ----------------------#

    @action(detail=False, methods=["GET", "POST"])
    def get_colheita_plantio_info(self, request, pk=None):
        if request.user.is_authenticated:
            print('pegando dados da colheira: ')
            safra_filter = None
            cicle_filter = None
            try:
                safra_filter = request.data["safra"]
                cicle_filter = request.data["ciclo"]
            except Exception as e:
                print(e)
            safra_filter = "2023/2024" if safra_filter == None else safra_filter
            cicle_filter = "1" if cicle_filter == None else cicle_filter
            print('safra e ciclo filtr', safra_filter, cicle_filter)
            total_dias_plantado_acompanhamento = {
                "arroz": 117,
                "soja_feijao": 10
            }
            try:
                cargas_query = (
                    Colheita.objects.select_related(
                        "plantio__talhao__fazenda",
                        "plantio__talhao",
                    )
                    .values(
                        "plantio__talhao__id_talhao",
                        "plantio__id",
                        "plantio__talhao__fazenda__nome",
                    )
                    .annotate(
                        total_peso_liquido=Sum("peso_liquido"),
                        total_romaneio=Count("romaneio"),
                    )
                    .annotate(
                        totaldays=(
                            datetime.datetime.now().date() - F("plantio__data_plantio")
                        )
                    )
                    .filter(
                        plantio__safra=s_dict[safra_filter],
                        plantio__ciclo=c_dict[cicle_filter],
                        plantio__finalizado_plantio=True,
                        # plantio__finalizado_colheita=False,
                        plantio__plantio_descontinuado=False,
                        totaldays__gte=datetime.timedelta(days=total_dias_plantado_acompanhamento["soja_feijao"]),
                        plantio__acompanhamento_medias=True
                        # ARROZ = 117
                        # totaldays__gte=datetime.timedelta(days=117),
                    )
                )
                qs = (
                    Plantio.objects.select_related(
                        "talhao__fazenda",
                        "safra",
                        "ciclo",
                        "variedade",
                        "variedade__cultura",
                    )
                    .values(
                        "id",
                        "talhao__id_talhao",
                        "talhao__id_unico",
                        "data_plantio",
                        "safra__safra",
                        "ciclo__ciclo",
                        "talhao__fazenda__nome",
                        "talhao__fazenda__map_centro_id",
                        "talhao__fazenda__map_zoom",
                        "talhao__fazenda__fazenda__nome",
                        "variedade__nome_fantasia",
                        "variedade__cultura__cultura",
                        "variedade__cultura__map_color",
                        "variedade__cultura__map_color_line",
                        "finalizado_plantio",
                        "finalizado_colheita",
                        "area_colheita",
                        "area_parcial",
                    )
                    .annotate(
                        totaldays=(datetime.datetime.now().date() - F("data_plantio"))
                    )
                    .filter(
                        safra=s_dict[safra_filter],
                        ciclo=c_dict[cicle_filter],
                        finalizado_plantio=True,
                        # finalizado_colheita=False,
                        plantio_descontinuado=False,
                        totaldays__gte=datetime.timedelta(days=total_dias_plantado_acompanhamento["soja_feijao"]),
                        acompanhamento_medias=True,
                        ativo=True
                    )
                    .order_by("talhao__id_unico")
                )

                response = {
                    "msg": "Consulta realizada com sucesso!!",
                    "len_data": qs.count(),
                    "data": qs,
                    "len_cargas": cargas_query.count(),
                    "cargas": cargas_query,
                }
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)

        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_401_UNAUTHORIZED)
    
    def group_data(self, data):
        grouped_data = []
        data = sorted(data, key=lambda x: x["talhao__fazenda__nome"])  # Group by farm name
        
        for farm_name, items in groupby(data, key=lambda x: x["talhao__fazenda__nome"]):
            items = list(items)
            farm_group = {
                "farm": farm_name,
                "colheita": sum(item["area_colheita"] or 0 for item in items),
                "parcial": sum(item["area_parcial"] or 0 for item in items),
                "variedades": [],
                "culturas": [],  # New key to aggregate by culture
                "peso_liquido": sum(item['cargas'][0]['total_peso_liquido'] for item in items if item.get('cargas') or 0)
            }
            
            # Group by variety
            variety_totals = {}
            for item in items:
                variety = item["variedade__nome_fantasia"]
                if variety not in variety_totals:
                    variety_totals[variety] = {
                        "colheita": 0,
                        "parcial": 0,
                        "cultura": item["variedade__cultura__cultura"],
                    }
                variety_totals[variety]["colheita"] += item["area_colheita"] or 0
                variety_totals[variety]["parcial"] += item["area_parcial"] or 0

            # Add variety totals to the farm group
            farm_group["variedades"] = [
                {
                    "variedade": v,
                    "colheita": t["colheita"],
                    "parcial": t["parcial"],
                    "cultura": t["cultura"],
                    "percent": round((t["parcial"] / t["colheita"] * 100), 2) if t["colheita"] > 0 else 0,
                    
                }
                for v, t in variety_totals.items()
            ]
            
            # Group by culture
            cultura_totals = {}
            for item in items:
                cultura = item["variedade__cultura__cultura"]
                if cultura not in cultura_totals:
                    cultura_totals[cultura] = {"colheita": 0, "parcial": 0}
                cultura_totals[cultura]["colheita"] += item["area_colheita"] or 0
                cultura_totals[cultura]["parcial"] += item["area_parcial"] or 0

            # Add culture totals with percentage to the farm group
            farm_group["culturas"] = [
                {
                    "cultura": c,
                    "colheita": t["colheita"],
                    "parcial": t["parcial"],
                    "percent": round((t["parcial"] / t["colheita"] * 100), 2) if t["colheita"] > 0 else 0,
                }
                for c, t in cultura_totals.items()
            ]

            grouped_data.append(farm_group)

        return grouped_data


    @action(detail=False, methods=["GET", "POST"])
    def get_colheita_plantio_info_react_native(self, request, pk=None):
        if not request.user.is_authenticated:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_401_UNAUTHORIZED)

        print("pegando dados da colheita/plantio")

        safra_filter = None
        cicle_filter = None

        try:
            if request.method == "POST":
                safra_filter = request.data.get("safra")
                cicle_filter = request.data.get("ciclo")
            else:
                safra_filter = request.query_params.get("safra")
                cicle_filter = request.query_params.get("ciclo")
        except Exception as e:
            print("Erro lendo safra/ciclo da request:", e)

        safra_filter = str(safra_filter).strip() if safra_filter else None
        cicle_filter = str(cicle_filter).strip() if cicle_filter else None

        navigation_current_filters = (
            CicloAtual.objects
            .select_related("safra", "ciclo")
            .filter(nome__in=["Plantio", "Colheita"])
            .order_by("nome")
        )

        safra_ciclo_options = []

        for current in navigation_current_filters:
            if current.safra and current.ciclo:
                safra_ciclo_options.append({
                    "nome": current.nome,
                    "label": current.nome,
                    "safra": str(current.safra.safra),
                    "ciclo": str(current.ciclo.ciclo),
                })

        default_filter = (
            next((item for item in safra_ciclo_options if item["nome"] == "Colheita"), None)
            or next((item for item in safra_ciclo_options if item["nome"] == "Plantio"), None)
        )

        if not safra_filter or not cicle_filter:
            if default_filter:
                safra_filter = default_filter["safra"]
                cicle_filter = default_filter["ciclo"]

        safra_filter = safra_filter or "2025/2026"
        cicle_filter = str(cicle_filter or "1")

        if safra_ciclo_options:
            requested_pair_is_valid = any(
                item["safra"] == safra_filter and str(item["ciclo"]) == str(cicle_filter)
                for item in safra_ciclo_options
            )

            if not requested_pair_is_valid and default_filter:
                safra_filter = default_filter["safra"]
                cicle_filter = default_filter["ciclo"]

        total_dias_plantado_acompanhamento = {
            "arroz": 117,
            "soja_feijao": 10,
        }

        plantio_safra_ciclo_q = Q()
        colheita_safra_ciclo_q = Q()

        for item in safra_ciclo_options:
            safra_value = str(item.get("safra") or "").strip()
            ciclo_value = str(item.get("ciclo") or "").strip()

            if not safra_value or not ciclo_value:
                continue

            plantio_safra_ciclo_q |= Q(
                safra__safra=safra_value,
                ciclo__ciclo=ciclo_value,
            )

            colheita_safra_ciclo_q |= Q(
                plantio__safra__safra=safra_value,
                plantio__ciclo__ciclo=ciclo_value,
            )

        if not plantio_safra_ciclo_q:
            plantio_safra_ciclo_q = Q(
                safra__safra=safra_filter,
                ciclo__ciclo=cicle_filter,
            )

        if not colheita_safra_ciclo_q:
            colheita_safra_ciclo_q = Q(
                plantio__safra__safra=safra_filter,
                plantio__ciclo__ciclo=cicle_filter,
            )

        try:
            cargas_query = (
                Colheita.objects
                .select_related(
                    "plantio__talhao__fazenda",
                    "plantio__talhao",
                    "plantio__safra",
                    "plantio__ciclo",
                    "plantio__variedade",
                    "plantio__variedade__cultura",
                )
                .filter(
                    colheita_safra_ciclo_q,
                    plantio__plantio_descontinuado=False,
                    plantio__ativo=True,
                )
                .exclude(
                    plantio__variedade__isnull=True,
                )
                .exclude(
                    plantio__variedade__cultura__isnull=True,
                )
                .exclude(
                    plantio__variedade__nome_fantasia__isnull=True,
                )
                .exclude(
                    plantio__variedade__nome_fantasia="",
                )
                .exclude(
                    plantio__variedade__cultura__cultura__isnull=True,
                )
                .exclude(
                    plantio__variedade__cultura__cultura="",
                )
                .values(
                    "plantio__talhao__id_talhao",
                    "plantio__id",
                    "plantio__talhao__fazenda__nome",
                    "plantio__safra__safra",
                    "plantio__ciclo__ciclo",
                )
                .annotate(
                    total_peso_liquido=Sum("peso_liquido"),
                    total_romaneio=Count("romaneio"),
                )
                .annotate(
                    totaldays=(
                        datetime.datetime.now().date() - F("plantio__data_plantio")
                    )
                )
            )

            qs = (
                Plantio.objects
                .select_related(
                    "talhao__fazenda",
                    "safra",
                    "ciclo",
                    "variedade",
                    "variedade__cultura",
                )
                .filter(
                    plantio_safra_ciclo_q,
                    plantio_descontinuado=False,
                    ativo=True
                )
                .exclude(
                    variedade__isnull=True,
                )
                .exclude(
                    variedade__cultura__isnull=True,
                )
                .exclude(
                    variedade__nome_fantasia__isnull=True,
                )
                .exclude(
                    variedade__nome_fantasia="",
                )
                .exclude(
                    variedade__cultura__cultura__isnull=True,
                )
                .exclude(
                    variedade__cultura__cultura="",
                )
                .values(
                    "id",
                    "talhao__id_talhao",
                    "talhao__id_unico",
                    "data_plantio",
                    "safra__safra",
                    "ciclo__ciclo",
                    "talhao__fazenda__nome",
                    "talhao__fazenda__map_centro_id",
                    "talhao__fazenda__map_zoom",
                    "talhao__fazenda__fazenda__nome",
                    "variedade__nome_fantasia",
                    "variedade__dias_ciclo",
                    "variedade__cultura__cultura",
                    "variedade__cultura__map_color",
                    "variedade__cultura__map_color_line",
                    "finalizado_plantio",
                    "inicializado_plantio",
                    "finalizado_colheita",
                    "plantio_descontinuado",
                    "acompanhamento_medias",
                    "area_colheita",
                    "area_parcial",
                    "area_planejamento_plantio",
                )
                .annotate(
                    totaldays=(datetime.datetime.now().date() - F("data_plantio"))
                )
                .order_by(
                    "safra__safra",
                    "ciclo__ciclo",
                    "talhao__fazenda__nome",
                    "talhao__id_unico",
                )
            )

            cargas_list = list(cargas_query)
            qs_list = list(qs)

            cargas_by_plantio_id = {}

            for carga in cargas_list:
                plantio_id = carga.get("plantio__id")

                if not plantio_id:
                    continue

                cargas_by_plantio_id.setdefault(plantio_id, []).append(carga)

            for item in qs_list:
                plantio_id = item.get("id")
                item["cargas"] = cargas_by_plantio_id.get(plantio_id, [])

            filter_data_farm = [
                x["talhao__fazenda__fazenda__nome"]
                for x in qs_list
                if x.get("talhao__fazenda__fazenda__nome")
            ]

            filter_data_proj = [
                x["talhao__fazenda__nome"]
                for x in qs_list
                if x.get("talhao__fazenda__nome")
            ]

            filter_data_variety = [
                {
                    "variety": x["variedade__nome_fantasia"],
                    "culture": x["variedade__cultura__cultura"],
                }
                for x in qs_list
                if x.get("variedade__nome_fantasia")
            ]

            filter_data = {
                "farm": sorted(list(set(filter_data_farm))),
                "proj": sorted(list(set(filter_data_proj))),
                "variety": list(
                    {tuple(d.items()): d for d in filter_data_variety}.values()
                ),
                "safra_ciclo": safra_ciclo_options,
            }

            grouped_data = self.group_data(qs_list)

            selected_nome = next(
                (
                    item["nome"]
                    for item in safra_ciclo_options
                    if item["safra"] == safra_filter
                    and str(item["ciclo"]) == str(cicle_filter)
                ),
                None,
            )

            response = {
                "msg": "Consulta realizada com sucesso!!",
                "selected_safra_ciclo": {
                    "safra": safra_filter,
                    "ciclo": cicle_filter,
                    "nome": selected_nome,
                    "label": selected_nome,
                },
                "debug_counts": {
                    "safra_ciclo_options": safra_ciclo_options,
                    "total_data": len(qs_list),
                    "total_cargas": len(cargas_list),
                },
                "data": qs_list,
                "grouped_data": grouped_data,
                "filter_data": filter_data,
            }

            return Response(response, status=status.HTTP_200_OK)

        except Exception as e:
            response = {"message": f"Ocorreu um Erro: {e}"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)
        
    
    @action(detail=False, methods=["GET", "POST"])
    def get_kmls_aviacao(self, request, pk=None):
        # get id_farmbox
        projeto_filter = request.data["projeto"]
        parcelas_filter = request.data["parcelas"]
        safra_filter = "2024/2025"
        ciclo_filter = "1"
        should_use_color = request.data.get("shouldUsecolor" , False)
        try:
            filter_safra_and_ciclo = parcelas_filter[0]
            refer_plantio = Plantio.objects.get(id_farmbox=filter_safra_and_ciclo)
            print('refer plantio Safra: ', refer_plantio.safra.safra)
            print('refer plantio ciclo: ', refer_plantio.ciclo.ciclo)
            safra_filter = refer_plantio.safra.safra
            ciclo_filter = refer_plantio.ciclo.ciclo
        except Exception as e:
            print('error em filtrar safra e ciclo: ', e)
        for i in parcelas_filter:
            print(i)

        start_time = time.time()
        print(start_time)
        try:
            plantio_map = Plantio.objects.values(
                "map_geo_points", "map_centro_id", "talhao__id_talhao", "id_farmbox", 'variedade__cultura__map_color'
            ).filter(
                safra__safra=safra_filter,
                ciclo__ciclo=ciclo_filter,
                # finalizado_plantio=True,
                # programa__isnull=False,
                talhao__fazenda__id_farmbox__in=projeto_filter,
                ativo=True
            ).order_by('data_prevista_plantio')
            
            if parcelas_filter:
                poligons_to_export = plantio_map.filter(id_farmbox__in=parcelas_filter)
                print('poligons to exportL ', poligons_to_export[0])
                try:
                    kml_content = create_kml(poligons_to_export, should_use_color)
                except Exception as e:
                    print('erro ao gerar o KML: ', e)


            # Prepare the KML content as a base64 encoded string if needed
            kml_data = base64.b64encode(kml_content.encode()).decode()
            kml_data_uri = f"data:application/vnd.google-earth.kml+xml;base64,{kml_data}"

            response = {
                "msg": "Mapa gerado com sucesso!!",
                "data": {
                    # Include the image data URI
                    "kml": kml_data_uri   
                },
            }
            return Response(
                response,
                content_type="application/json",  # Use JSON response type
                status=status.HTTP_200_OK,
            )

            # POSTMAN
            # return HttpResponse(
            #     img_buffer.getvalue(),
            #     content_type="image/png",
            #     status=status.HTTP_200_OK,
            # )
        except Exception as e:
            response = {"message": f"Ocorreu um Erro: {e}"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=["GET", "POST"])
    def get_matplot_draw(self, request, pk=None):
        # get id_farmbox
        projeto_filter = request.data["projeto"]
        parcelas_filter = request.data["parcelas"]
        safra_request = request.data["safra"]
        color_array = request.data.get("colorArray", [])
        print('color Arr: ', color_array)
        safra_filter = safra_request.get('safra', '2025/2026') if safra_request else '2025/2026'
        ciclo_filter = safra_request.get('ciclo', '3') if safra_request else '3'
        planejamento_plantio = False
        
        selected_color = request.data.get("selectedColor", "")

        try:
            filter_safra_and_ciclo = parcelas_filter[0]
            refer_plantio = Plantio.objects.get(id_farmbox=filter_safra_and_ciclo)
            print('refer plantio Safra: ', refer_plantio.safra.safra)
            print('refer plantio ciclo: ', refer_plantio.ciclo.ciclo)
            safra_filter = refer_plantio.safra.safra
            ciclo_filter = refer_plantio.ciclo.ciclo
        except Exception as e:
            print('error em filtrar safra e ciclo: ', e)
        print(parcelas_filter)
        for i in parcelas_filter:
            print(i)

        start_time = time.time()
        print(start_time)
        try:
            # AJUSTAR MAPA DEGRADE AQUI
            if planejamento_plantio == True:
                safra_filter = "2025/2026"
                ciclo_filter = '3'
                projeto_get = Projeto.objects.filter(id_farmbox=projeto_filter)[0]

                plantio_map = Plantio.objects.values(
                    "map_geo_points", "map_centro_id", "talhao__id_talhao", "id_farmbox", "data_prevista_plantio"
                ).filter(
                    safra__safra=safra_filter,
                    ciclo__ciclo=ciclo_filter,
                    # finalizado_plantio=True,
                    # programa__isnull=False,
                    talhao__fazenda__fazenda=projeto_get.fazenda,
                    ativo=True
                ).order_by('data_prevista_plantio')

                plantio_ids = Plantio.objects.values(
                    "id_farmbox", "talhao__id_talhao"
                ).filter(
                    safra__safra=safra_filter,
                    # finalizado_plantio=True,
                    # programa__isnull=False,
                    talhao__fazenda__fazenda=projeto_get.fazenda,
                    ativo=True
                ).order_by('data_prevista_plantio')

                gp_date = ( 
                        Plantio.objects.filter(safra__safra=safra_filter, ciclo__ciclo=ciclo_filter, programa__isnull=False, ativo=True)
                                        .filter(talhao__fazenda__fazenda=projeto_get.fazenda)
                                        .annotate(date_only=TruncDate('data_prevista_plantio'))
                                        .values('date_only', 'id_farmbox')
                                        .order_by('date_only')
                )
                grouped_by_date = [
                    {
                        'index': idx, 'date': date, 'list': [item['id_farmbox'] for item in group]
                    }
                    for idx, (date, group) in enumerate(groupby(gp_date, key=itemgetter('date_only')), start=1)
                ]

                print('Resultado dos campos consolidados')
                for i in grouped_by_date:
                    print(i)
                    print('\n')

            else:
                grouped_by_date=[]
                plantio_map = Plantio.objects.values(
                    "map_geo_points", "map_centro_id", "talhao__id_talhao", "id_farmbox", "data_prevista_plantio", 'variedade'
                ).filter(
                    safra__safra=safra_filter,
                    ciclo__ciclo=ciclo_filter,
                    # finalizado_plantio=True,
                    # programa__isnull=False,
                    talhao__fazenda__id_farmbox=projeto_filter,
                    plantio_descontinuado=False,
                    ativo=True
                ).order_by('data_prevista_plantio')

                plantio_ids = Plantio.objects.values(
                    "id_farmbox", "talhao__id_talhao"
                ).filter(
                    safra__safra=safra_filter,
                    # finalizado_plantio=True,
                    # programa__isnull=False,
                    talhao__fazenda__id_farmbox=projeto_filter,
                    ativo=True
                ).order_by('data_prevista_plantio')

            print("depois de fazer a query")
            print(time.time() - start_time)
            center_id = []
            polygons = []
            labels = []
            farm_ids = []
            ids_farmbox= []
            planned_date = []
            print("entrando no loop")
            print(time.time() - start_time)
            for i in plantio_map:
                center = [
                    float(i["map_centro_id"]["lat"]),
                    (float(i["map_centro_id"]["lng"]) * -1),
                ]
                center_id.append(center)

                np = [
                    [float(x["latitude"]), (float(x["longitude"]) * -1)]
                    for x in i["map_geo_points"]
                ]
                polygons.append(np)

                labels.append(i["talhao__id_talhao"])
                farm_ids.append(i["talhao__id_talhao"])
                ids_farmbox.append(i["id_farmbox"])
                # print(i["talhao__id_talhao"], ' - ', i["data_prevista_plantio"], ' - ', safra_filter, ' - ', ciclo_filter, 'variedade: ', i["variedade"])
                should_pass_color = i["data_prevista_plantio"] if i["variedade"] else None
                new_color = get_color_for_date(should_pass_color)
                planned_date.append(new_color)

            print("saindo do loop")
            print(time.time() - start_time)

            parcelas_filter = [
                x["talhao__id_talhao"]
                for x in plantio_ids
                if x["id_farmbox"] in parcelas_filter
            ]
            print('parcelas filter', parcelas_filter)
            img_buffer = draw_cartoon_map(
                polygons=polygons,
                labels=labels,
                centerid=center_id,
                ids_farmbox=farm_ids,
                filled_polygon_index=parcelas_filter,
                filled_color=(0, 0.96, 0, 0.7),
                # filled_color="#4191C4",
                fontsize=3,
                planejamento_plantio=planejamento_plantio,
                grouped_by_date=grouped_by_date,
                ids_farmbox_planner=ids_farmbox,
                color_array=color_array,
                planned_date=planned_date,
                print_for_planned_date=False,
                selected_color=selected_color
            )

            data_img = base64.b64encode(img_buffer.getvalue()).decode()
            data_uri = f"data:image/png;base64,{data_img}"

            response = {
                "msg": "Mapa gerado com sucesso!!",
                "data": {
                    "center_ids": center_id,
                    "labels": labels,
                    "polygons": polygons,
                },
            }
            return HttpResponse(
                data_uri,
                content_type="image/png",
                status=status.HTTP_200_OK,
            )

            # POSTMAN
            # return HttpResponse(
            #     img_buffer.getvalue(),
            #     content_type="image/png",
            #     status=status.HTTP_200_OK,
            # )
        except Exception as e:
            response = {"message": f"Ocorreu um Erro: {e}"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=["GET", "POST"])
    def get_matplot_draw_application(self, request, pk=None):
        # get id_farmbox
        projeto_filter = request.data["projeto"]
        parcelas_filter = request.data["parcelas"]
        print(parcelas_filter)
        for i in parcelas_filter:
            print(i)

        start_time = time.time()
        print(start_time)
        try:
            plantio_map = Plantio.objects.values(
                "map_geo_points",
                "map_centro_id",
                "talhao__id_talhao",
                "id_farmbox",
                "id",
            ).filter(
                safra__safra="2023/2024",
                ciclo__ciclo="3",
                finalizado_plantio=True,
                talhao__fazenda__nome=projeto_filter,
                plantio_descontinuado=False,
                ativo=True
            )

            print("depois de fazer a query")
            print(time.time() - start_time)
            center_id = []
            polygons = []
            labels = []
            farm_ids = []
            print("entrando no loop")
            print(time.time() - start_time)
            for i in plantio_map:
                center = [
                    float(i["map_centro_id"]["lat"]),
                    (float(i["map_centro_id"]["lng"]) * -1),
                ]
                center_id.append(center)

                np = [
                    [float(x["latitude"]), (float(x["longitude"]) * -1)]
                    for x in i["map_geo_points"]
                ]
                polygons.append(np)

                labels.append(i["talhao__id_talhao"])
                farm_ids.append(i["id"])

            print("saindo do loop")
            print(time.time() - start_time)

            img_buffer = draw_cartoon_map(
                polygons=polygons,
                labels=labels,
                centerid=center_id,
                ids_farmbox=farm_ids,
                filled_polygon_index=parcelas_filter,
                filled_color=(0, 0.96, 0, 0.7),
                fontsize=3,
            )

            data_img = base64.b64encode(img_buffer.getvalue()).decode()
            data_uri = f"data:image/png;base64,{data_img}"

            response = {
                "msg": "Mapa gerado com sucesso!!",
                "data": {
                    "center_ids": center_id,
                    "labels": labels,
                    "polygons": polygons,
                },
            }
            return HttpResponse(
                data_uri,
                content_type="image/png",
                status=status.HTTP_200_OK,
            )

            # POSTMAN
            # return HttpResponse(
            #     img_buffer.getvalue(),
            #     content_type="image/png",
            #     status=status.HTTP_200_OK,
            # )
        except Exception as e:
            response = {"message": f"Ocorreu um Erro: {e}"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=["GET", "POST"])
    def get_bio_prods_open_and_planted(self, request, pk=None):
        # TODO
        # alterar a safra e ciclo, recebendo direto da requisição
        # verificar possibiliade de filtar somente safra e não ciclo
        if request.user.is_authenticated:
            try:
                safra_filter = request.data["safra"]
                safra_filter = safra_filter if safra_filter else "2024/2025"
                cicle_filter = request.data["ciclo"]
                print('cicle filter here: ', cicle_filter)
                # cicle_filter = cicle_filter if cicle_filter else "2"
                qs = (
                    Plantio.objects
                    .select_related(
                            "talhao__fazenda__fazenda",
                        )
                    .filter(
                        safra__safra=safra_filter,
                        # ciclo__ciclo=cicle_filter,
                        finalizado_plantio=True,
                        plantio_descontinuado=False,
                        programa__isnull=False,
                        finalizado_colheita=False
                    )
                    .filter(~Q(variedade__cultura__cultura="Milheto"))
                    .values(
                        "cronograma_programa",
                        "area_colheita",
                        "talhao__id_talhao",
                        "talhao__fazenda__nome"
                    )
                )
                bio_prods = []
                bio_prods_geral = []
                today = datetime.datetime.today()
                check_date = today + datetime.timedelta(days=15)

                # print('check_date: ', check_date)
                for i in qs:
                    cronograma = i['cronograma_programa']
                    area = i["area_colheita"]
                    parcela = i['talhao__id_talhao']
                    projeto = i['talhao__fazenda__nome']
                    # print(i)
                    # print('\n')
                    for program in cronograma[1:]:
                        if program['aplicado'] == False:
                            datetime_object = datetime.datetime.strptime(program['data prevista'], '%Y-%m-%d')
                            if datetime_object <=check_date:
                                check_prods = program['produtos']
                                for prods in check_prods:
                                    if prods['tipo'] == 'biologico':
                                        estagio = program['estagio']
                                        # print('estagio: ', estagio)
                                        # print('data Prevista: ',program["data prevista"])
                                        # print('check_date: ', check_date)
                                        # print('\n')
                                        # print(prods)
                                        prods_formated = prods
                                        prods_formated["quantidade aplicar"] = float(area) * float(prods["dose"])
                                        prods_formated["parcela"] = parcela
                                        prods_formated["projeto"] = projeto
                                        prods_formated["area"] = area
                                        prods_formated["estagio"] = estagio
                                        bio_prods.append(prods_formated)
                            check_prods_geral = program['produtos']
                            for prods in check_prods_geral:
                                if prods['tipo'] == 'biologico':
                                    estagio = program['estagio']
                                    # print('estagio: ', estagio)
                                    # print('data Prevista: ',program["data prevista"])
                                    # print('check_date: ', check_date)
                                    # print('\n')
                                    # print(prods)
                                    prods_formated_geral = prods
                                    prods_formated_geral["quantidade aplicar"] = float(area) * float(prods["dose"])
                                    prods_formated_geral["parcela"] = parcela
                                    prods_formated_geral["projeto"] = projeto
                                    prods_formated_geral["area"] = area
                                    prods_formated_geral["estagio"] = estagio
                                    bio_prods_geral.append(prods_formated_geral)

                # summed_quantities = defaultdict(int)
                # for obj in bio_prods:
                #     summed_quantities[obj['id_farmbox']] += obj['quantidade aplicar']
                # total_prods = [{'id': key, 'quantity': value} for key, value in summed_quantities.items()]
                # cout_total = 0
                # for i in total_prods:
                #     cout_total += i['quantity']
                # print('total: ', cout_total)
                # print(len(bio_prods))

                # summed_quantities_geral = defaultdict(int)
                # for obj in bio_prods_geral:
                #     summed_quantities_geral[obj['id_farmbox']] += obj['quantidade aplicar']
                # total_prods_geral = [{'id': key, 'quantity': value} for key, value in summed_quantities_geral.items()]
                # cout_total_geral = 0
                # for i in total_prods_geral:
                #     cout_total_geral += i['quantity']
                # print('total Geral: ', cout_total_geral)
                # print(len(bio_prods))
                response = {
                    "msg": "Consulta realizada com sucesso dos produtos previstos de Biológicos!!",
                    "data": bio_prods,
                    "data_geral": bio_prods_geral,
                }
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)

        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['GET', 'POST'])
    def save_planejamento_protheus(self, request, pk=None):
        if request.user.is_authenticated:
            try:
                projetos_response=[]
                format_data_to_send=[]
                safra_filter = request.data["safra"]
                cicle_filter = request.data["ciclo"]
                query_plantio = Plantio.objects.values(
                        "safra__safra",
                        "pk",
                        "ciclo__ciclo",
                        "talhao__id_talhao",
                        "talhao__fazenda__nome",
                        "talhao__fazenda__id_d",
                        "talhao__fazenda__fazenda__nome",
                        "variedade__cultura__cultura",
                        "variedade__cultura__id_protheus_planejamento",
                        "variedade__id_protheus_planejamento_second_option",
                        "variedade__variedade",
                        "variedade__id_farmbox",
                        "variedade__id_cultura_dif_protheus_planejamento",
                        "area_colheita",
                        'id_farmbox'
                    ).filter(
                        safra__safra=safra_filter,
                        ciclo__ciclo=cicle_filter,
                        plantio_descontinuado=False
                    ).filter(~Q(variedade=None) & ~Q(variedade__cultura=None))

                list_returned = [
                    {
                        'codigo_planejamento' : '??',
                        'codigo_cultura': x['variedade__cultura__id_protheus_planejamento'] if x['variedade__cultura__cultura'] != 'Feijão' else x['variedade__id_cultura_dif_protheus_planejamento'],
                        'variedade': x['variedade__variedade'],
                        "id_variedade": x['variedade__id_farmbox'],
                        'parcela': x['talhao__id_talhao'],
                        'area_parcela': x['area_colheita'],
                        'id_talhao_farm': x['id_farmbox'],
                        'projeto': x['talhao__fazenda__id_d'],
                        "projeto_nome": x["talhao__fazenda__nome"],
                        'index': index
                    }
                    for index, x in enumerate(query_plantio, start=1)
                ]

                # TRATAR PARA ENVIAR PROJETOS PARA ABRIR OS HEADERS DO PLANEJAMENTO
                farm_list = list(set([x['talhao__fazenda__nome'] for x in query_plantio]))
                query_projetos = Projeto.objects.values(
                    'nome',
                    'fazenda__nome',
                    'fazenda__id_d',
                    'id_d',
                )
                filtered_farm_list = [{**x, 'safra': safra_filter, 'ciclo': cicle_filter, 'projeto': x['id_d'], 'fazenda_planejamento': x['fazenda__nome'], 'id_fazenda_planejamento' : x['fazenda__id_d']} for x in query_projetos if x['nome'] in farm_list]

                print('dados para enviar', filtered_farm_list)

                # send to protheus saving headers
                headers = {
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "Authorization": f'Basic {PROTHEUS_TOKEN}',
                    "Access-Control-Allow-Origin": "*",
                    "tenantId": "02,0201"
                }
                url = "https://api.diamanteagricola.com.br:8089/rest/planejamento/cabecalho"

                payload = {
                    "projetos": filtered_farm_list
                }
                if len(farm_list) > 0:
                    try:
                        response_headers = requests.post(url, data=json.dumps(payload), headers=headers, verify=False)

                        print('response headers from protheus:', response_headers)
                        print('\n\n')
                        print('response:', response_headers.status_code, response_headers.text)
                        if response_headers.status_code == 201:
                            safra_id = Safra.objects.all()
                            cicle_id = Ciclo.objects.all()
                            projetos_to_query = Projeto.objects.all()
                            parsed_json = json.loads(response_headers.text)
                            print('\n')
                            print('Projetos of Response:', parsed_json['Projetos'])
                            projetos_response = parsed_json['Projetos']
                            for resp in projetos_response:
                                if resp.get('codigo_planejamento') != None:
                                    try:
                                        ciclo_to_save = [x for x in cicle_id if x.ciclo == int(cicle_filter)][0]
                                        safra_to_save = [ x for x in safra_id if x.safra == safra_filter][0]
                                        projeto_to_save = [x for x in projetos_to_query if x.id_d == resp['projeto']][0]
                                        codigo_to_save = resp['codigo_planejamento']
                                        if not HeaderPlanejamentoAgricola.objects.filter(
                                            projeto=projeto_to_save,
                                            # codigo_planejamento=codigo_to_save,
                                            safra=safra_to_save,
                                            ciclo=ciclo_to_save
                                            ).exists():
                                            new_planner = HeaderPlanejamentoAgricola(
                                                projeto=projeto_to_save,
                                                codigo_planejamento=codigo_to_save,
                                                safra=safra_to_save,
                                                ciclo=ciclo_to_save
                                            )
                                            new_planner.save()
                                            print(f'{Fore.GREEN}Novo Planejamento incluido com sucesso!! - {Fore.BLUE} {new_planner}{Style.RESET_ALL}')
                                        else:
                                            print(f'{Fore.GREEN}Header de Planejamento já existe!! - {Fore.YELLOW} {projeto_to_save} - {safra_to_save}/{ciclo_to_save} - {Style.RESET_ALL}')
                                    except Exception as e:
                                        print(f'{Fore.LIGHTYELLOW_EX}Erro ao Salvar o Planejamento {Fore.LIGHTRED_EX}{e}{Style.RESET_ALL}')
                                else:
                                    print('Projeto com erro de resposta', resp)
                    except Exception as e:
                        print('Erro ao enviar o cabeçalho para o protheus', e)

                get_planner_codes = HeaderPlanejamentoAgricola.objects.values('projeto__id_d', 'codigo_planejamento').filter(safra__safra=safra_filter, ciclo__ciclo=cicle_filter)
                # format_data_to_send = [{**x,'area_parcela': float(x['area_parcela']) ,'codigo_planejamento': [cod['codigo_planejamento'] for cod in get_planner_codes if cod['projeto__id_d'] == x['projeto']][0] } for x in list_returned ]
                format_data_to_send = []
                for x in list_returned:
                    codigos = [
                        cod['codigo_planejamento']
                        for cod in get_planner_codes
                        if cod['projeto__id_d'] == x['projeto']
                    ]

                    if not codigos:
                        raise ValueError(
                            f"Não foi encontrado código de planejamento para o projeto "
                            f"{x['projeto']} - {x['projeto_nome']}. "
                            f"Provavelmente o cabeçalho não foi criado no Protheus."
                        )

                    format_data_to_send.append({
                        **x,
                        'area_parcela': float(x['area_parcela']),
                        'codigo_planejamento': codigos[0],
                    })
                url_talhoes = 'https://api.diamanteagricola.com.br:8089/rest/planejamento/talhoes'
                payload_talhoes = {
                    'parcelas': format_data_to_send
                }

                print('Talhos a enviar: \n')
                print(format_data_to_send[0])

                if len(format_data_to_send) > 0:
                    try:
                        response_talhoes = requests.post(url_talhoes,data=json.dumps(payload_talhoes), headers=headers, verify=False)
                        print('response headers from protheus:', response_talhoes)
                        print('\n\n')
                        print('response:', response_talhoes.status_code, response_talhoes.text)

                    except Exception as e:
                        print('Erro ao enviar os talhoes para o protheus', e)

                response = {
                    "msg": "Dados consolidados para enviar ao protheus com Sucesso!!",
                    "projetos": projetos_response,
                    "parcelas": format_data_to_send,
                }
                return Response(response, status=status.HTTP_201_CREATED)
            except Exception as e:
                print('Problema em gerar os dados para enviar ao protheus', e)
                response = {
                    "message": "Erro ao gerar dados para o Protheus",
                    "problem": str(e),
                    "error_type": type(e).__name__,
                }
                return Response(response, status=status.HTTP_400_BAD_REQUEST)

        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['POST'])
    def open_bulcket_app_farmbox(self, request, pk=None):
        if request.user.is_authenticated:
            try:
                file = request.FILES["insumos"]
                dict_data = file.read()
                load_data = json.loads(dict_data)
                input_id = request.data['input_id']
                input_operation = request.data['input_operation']
                list_to_work = []
                dict_app = []
                today_date = datetime.datetime.today().strftime('%Y-%m-%d')

                
                query_projetos = Plantio.objects.filter(
                    safra__safra="2024/2025"
                ).values(
                    "talhao__fazenda__id_farmbox",
                    "id_farmbox",
                    "talhao__fazenda__fazenda__responsavel_farmbox__id_responsavel_farmbox",
                    "talhao__fazenda__fazenda__encarregado_farmbox__id_responsavel_farmbox",
                )

                for i in load_data:
                    projeto = i['Projeto']
                    area = i['Area']
                    id_plantio = i['ID FarmBox']
                    dose = i["Dose Kg"]
                    get_index = [(index, x) for index, x in enumerate(dict_app) if x['projeto'] == projeto and x['dose'] == dose]
                    if area:
                        plantation_to_append = {
                                        'sought_area': float(str(area).replace(',','.')),
                                        'plantation_id': id_plantio,
                                    }
                        if get_index:
                            index_of = get_index[0][0]
                            dict_app[index_of]['plantations'].append(plantation_to_append)
                        else:
                            get_id = query_projetos.filter(id_farmbox=id_plantio).first()
                            obj_to_add = {
                                'projeto': projeto,
                                'dose': dose,
                                'date': today_date,
                                'harvest_id': 3840,
                                'farm_id':get_id['talhao__fazenda__id_farmbox'],                                
                                'responsible_id': get_id[
                                    'talhao__fazenda__fazenda__responsavel_farmbox__id_responsavel_farmbox'
                                ],
                                'charge_id': get_id[
                                    'talhao__fazenda__fazenda__encarregado_farmbox__id_responsavel_farmbox'
                                ],
                                'plantations': [plantation_to_append],
                                'inputs' : [
                                    # OPERACAO
                                    {
                                        "dosage_value": 1,
                                        "dosage_unity": "un_ha",
                                        "input_id": input_operation
                                    },
                                    # PRODUTO
                                    {
                                        "dosage_value": dose,
                                        "dosage_unity": "kg_ha",
                                        "input_id": input_id
                                    }
                                ]
                            }
                            dict_app.append(obj_to_add)

                for i in dict_app:
                    i.pop('projeto')
                    i.pop('dose')   

                # for payload in dict_app:
                #     print(payload)
                #     print('\n')

                # for payload in dict_app[2:]:
                #     print(payload)
                #     print('\n')

                # LOGICA PARA ABRIR AS APS DENTRO DO FARM
                # for payload in dict_app:
                #     url = "https://farmbox.cc/api/v1/applications"
                #     payload = payload
                #     headers = {
                #         "content-type": "application/json",
                #         "Authorization": FARMBOX_ID,
                #     }
                #     response_farm = requests.post(url, data=json.dumps(payload), headers=headers)
                #     print('responseAll from farmbox:', response_farm)
                #     print('\n\n')
                #     print('response:', response_farm.status_code)

                #     if response_farm.status_code == 201:
                #         print('Ap Aberta com sucesso!!!')

                print('Total App to Open:')
                print(len(dict_app))

                data = {
                    'dados': 'dados tratados'
                }
                response = {
                    "msg": f"Aplicação Aberta com sucesso!!!!",
                    "dados": data,
                }
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=["GET"])
    def get_plantio_planner_data(self, request, *args, **kwargs):
        safra_filter = request.query_params.get("safra")
        cicle_filter = request.query_params.get("ciclo")
        
        
        print('safra filter', safra_filter)
        print('cicle filter', cicle_filter)
        try:
            qs_planned = (
                Plantio.objects.select_related(
                    "safra",
                    "ciclo",
                    "talhao",
                    "fazenda",
                    "variedade",
                    "variedade__cultura",
                    "talhao__fazenda__fazenda",
                )
                .values(
                    "area_planejamento_plantio",
                    "id_farmbox",
                    "data_prevista_plantio",
                    "data_plantio",
                    "finalizado_plantio",
                    "data_prevista_colheita",
                    "talhao__fazenda__nome",
                    "talhao__id_talhao",
                    "variedade__variedade",
                    'variedade__dias_ciclo',
                    "variedade__cultura__cultura"
                )
                # .filter(safra__safra="2024/2025", ciclo__ciclo="3")
                .filter(safra__safra=safra_filter)
                .filter(ciclo__ciclo=cicle_filter)
                .filter(plantio_descontinuado=False)
                .filter(variedade__variedade__isnull=False)
                .filter(ativo=True)
            )
            only_proj = list(set([x["talhao__fazenda__nome"] for x in qs_planned]))

            qs_executed = (
                PlantioExtratoArea.objects.select_related(
                    "plantio__safra",
                    "plantio__ciclo",
                    "plantio__talhao",
                    "plantio__fazenda",
                    "plantio__variedade",
                    "plantio__variedade__cultura",
                    "plantio__talhao__fazenda__fazenda",
                ).values(
                    "plantio__id_farmbox",
                    "plantio__talhao__fazenda__nome",
                    "plantio__talhao__id_talhao",
                    "plantio__variedade__variedade",
                    "plantio__variedade__cultura__cultura",
                    "data_plantio",
                    "area_plantada",
                    "aguardando_chuva"
                )
                # .filter(plantio__safra__safra="2024/2025", plantio__ciclo__ciclo="3")
                .filter(plantio__safra__safra=safra_filter)
                .filter(plantio__ciclo__ciclo=cicle_filter)
                .filter(plantio__plantio_descontinuado=False)
                .filter(ativo=True)
            )

            data = {
                "qs_planned_size": len(qs_planned),
                'qs_planned_area_total': qs_planned.aggregate(Sum('area_planejamento_plantio')),
                "qs_planned": qs_planned,
                "qs_planned_projetos": only_proj,
                "qs_executed_area": qs_executed,
                }
            response = {
                "msg": f"Aplicação Aberta com sucesso!!!!",
                "dados": data,
            }
            return Response(response, status=status.HTTP_200_OK)
        except Exception as e:
            print("erro ao pegar os dados do plantio", e)
            response = {
                "msg": f"Erro gerar os dados do plantio",
                "error": f"Error ao pegar os dados do plantio , Erro: {e}",  # General error message
            }
            return Response(response, status=status.HTTP_208_ALREADY_REPORTED)

    @action(detail=False, methods=["GET"])
    def get_map_plot_app_fetch_app(self, request, *args, **kwargs):
        cond_1 = Q(safra__safra="2025/2026", ciclo__ciclo__in=["2", "3"])
        cond_2 = Q(safra__safra="2026/2027", ciclo__ciclo="1")
        cond_3 = Q(safra__safra="2027/2028", ciclo__ciclo="1")
        try:
            print('Start to get Data to plot MAP on APP ')
            query_data = (
                Plantio.objects.select_related(
                    "safra",
                    "ciclo",
                    "talhao",
                    "fazenda",
                    "programa",
                    "variedade",
                    "variedade__cultura",
                    "talhao__fazenda__fazenda",
                )
                .values(
                    "talhao__id_talhao",
                    "talhao__fazenda__nome",
                    "talhao__fazenda__id_farmbox",
                    "talhao__fazenda_id",
                    "talhao__map_geo_points",
                    "talhao__map_centro_id",
                    "talhao__fazenda__map_centro_id",
                    "area_colheita",
                    "map_centro_id",
                    "id_farmbox",
                    "map_geo_points",
                    "map_centro_id",
                    "variedade__nome_fantasia",
                    "variedade__cultura__cultura",
                    "variedade__cultura__map_color",
                    "variedade__cultura__map_color_line",
                    "plantio_descontinuado",
                    "safra__safra",
                    "pk",
                    "ciclo__ciclo",
                    "finalizado_colheita",
                    "finalizado_plantio"
                )
                .filter(cond_1 | cond_2 | cond_3)
                .filter(ativo=True)
            )
            from diamante.farm_applicacoes.map_compat import normalize_map_rows
            response = {
                "msg": f"Aplicação Aberta com sucesso!!!!",
                "dados": normalize_map_rows(query_data),
            }
            print('Data to plot map successfully sent')
            return Response(response, status=status.HTTP_200_OK)
        except Exception as e:
            print("erro ao pegar os dados do plantio", e)
            response = {
                "msg": f"Erro gerar os dados do plantio",
                "error": f"Error ao pegar os dados do plantio , Erro: {e}",  # General error message
            }
        return Response(response, status=status.HTTP_208_ALREADY_REPORTED)

    @action(detail=False, methods=["GET"])
    def get_sent_seeds_data(self, request, *args, **kwargs):
        try:
            safra_filter = '2024/2025'
            cicle_filter = '3'
            
            safra_filter = request.query_params.get("safra")
            cicle_filter = request.query_params.get("ciclo")
            
            # # GET TOTAL PLANTED
            qs_plantio = (
                PlantioExtratoArea.objects.select_related(
                    "plantio",
                    "plantio__talhao__fazenda",
                    "plantio__talhao__fazenda__fazenda",
                    "plantio__safra",
                    "plantio__ciclo",
                    "plantio__variedade",
                    "plantio__variedade__cultura"
                ).values(
                "plantio__talhao__fazenda__fazenda__nome",  # Group by fazenda__nome
                "plantio__variedade__variedade",  # Group by variedade
                "plantio__variedade__cultura__cultura",  # Group by variedade
            ).annotate(
                total_area_plantada=Sum("area_plantada")  # Sum the area_plantada for each group
            ).filter(plantio__safra__safra=safra_filter, plantio__ciclo__ciclo=cicle_filter)
            .filter(plantio__plantio_descontinuado=False)
            ).filter(ativo=True)
            
            qs_sent_seeds = (
                SentSeeds.objects.select_related(
                    "variedade", 
                    "fazenda",
                ).values(
                "destino__nome",  # Group by fazenda__nome
                "variedade__variedade",  # Group by variedade
                "variedade__cultura__cultura", 
            ).annotate(
                total_area_plantada=Sum("peso_total")  # Sum the area_plantada for each group
            ).filter(safra__safra=safra_filter, ciclo__ciclo=cicle_filter)
            .filter(ativo=True)
            )
            
            qs_sent_seeds_totals = (
                SentSeeds.objects.select_related(
                    "variedade", 
                    "fazenda",
                ).values(
                "variedade__variedade",  # Group by variedade
                "variedade__cultura__cultura", 
            ).annotate(
                total_area_plantada=Sum("peso_total")  # Sum the area_plantada for each group
            ).filter(safra__safra=safra_filter, ciclo__ciclo=cicle_filter)
            .filter(ativo=True)
            )
            
            
            # Subquery to get the last (most recent) data_apontamento for each variedade and fazenda
            # latest_stock = SeedStock.objects.filter(
            #     fazenda=OuterRef('fazenda'),
            #     variedade=OuterRef('variedade')
            # ).order_by('-data_apontamento').values('estoque_atual')[:1]

            # Query to get the latest estoque_atual for each variedade and fazenda
            seed_stocks = SeedStock.objects.filter(
                data_apontamento=Subquery(
                    SeedStock.objects.filter(
                        fazenda=OuterRef('fazenda'),
                        variedade=OuterRef('variedade')
                    ).order_by('-data_apontamento').values('data_apontamento')[:1]
                )
            ).values(
                'fazenda__nome', 'variedade__variedade', 'estoque_atual', 'data_apontamento'
            )
            
            seed_config = SeedConfig.objects.filter(
                data_apontamento=Subquery(
                    SeedConfig.objects.filter(
                        fazenda=OuterRef('fazenda'),
                        variedade=OuterRef('variedade')
                    ).order_by('-data_apontamento').values('data_apontamento')[:1]
                )
            ).values(
                'fazenda__nome', 'variedade__variedade', 'regulagem', 'data_apontamento'
            )
            
            
            # def fetch_qs_plantio(safra_filter, cicle_filter):
            #     return (
            #         PlantioExtratoArea.objects.select_related(
            #             "plantio",
            #             "plantio__talhao__fazenda",
            #             "plantio__talhao__fazenda__fazenda",
            #             "plantio__safra",
            #             "plantio__ciclo",
            #             "plantio__variedade",
            #             "plantio__variedade__cultura"
            #         ).values(
            #             "plantio__talhao__fazenda__fazenda__nome",  # Group by fazenda__nome
            #             "plantio__variedade__variedade"  # Group by variedade
            #         ).annotate(
            #             total_area_plantada=Sum("area_plantada")  # Sum the area_plantada for each group
            #         ).filter(plantio__safra__safra=safra_filter, plantio__ciclo__ciclo=cicle_filter)
            #     )

            # def fetch_qs_sent_seeds(safra_filter, cicle_filter):
            #     return (
            #         SentSeeds.objects.select_related(
            #             "variedade", 
            #             "fazenda",
            #         ).values(
            #             "destino__nome",  # Group by fazenda__nome
            #             "variedade__variedade"  # Group by variedade
            #         ).annotate(
            #             total_area_plantada=Sum("peso_total")  # Sum the area_plantada for each group
            #         ).filter(safra__safra=safra_filter, ciclo__ciclo=cicle_filter)
            #     )

            # def fetch_seed_stocks():
            #     return SeedStock.objects.filter(
            #         data_apontamento=Subquery(
            #             SeedStock.objects.filter(
            #                 fazenda=OuterRef('fazenda'),
            #                 variedade=OuterRef('variedade')
            #             ).order_by('-data_apontamento').values('data_apontamento')[:1]
            #         )
            #     ).values(
            #         'fazenda__nome', 'variedade__variedade', 'estoque_atual', 'data_apontamento'
            #     )

            # def fetch_seed_config():
            #     return SeedConfig.objects.filter(
            #         data_apontamento=Subquery(
            #             SeedStock.objects.filter(
            #                 fazenda=OuterRef('fazenda'),
            #                 variedade=OuterRef('variedade')
            #             ).order_by('-data_apontamento').values('data_apontamento')[:1]
            #         )
            #     ).values(
            #         'fazenda__nome', 'variedade__variedade', 'regulagem', 'data_apontamento'
            #     )

            # def fetch_all_queries(safra_filter, cicle_filter):
            #     with ThreadPoolExecutor() as executor:
            #         # Submitting each query to the executor
            #         future_qs_plantio = executor.submit(fetch_qs_plantio, safra_filter, cicle_filter)
            #         future_qs_sent_seeds = executor.submit(fetch_qs_sent_seeds, safra_filter, cicle_filter)
            #         future_seed_stocks = executor.submit(fetch_seed_stocks)
            #         future_seed_config = executor.submit(fetch_seed_config)

            #         # Fetching the results
            #         qs_plantio = future_qs_plantio.result()
            #         qs_sent_seeds = future_qs_sent_seeds.result()
            #         seed_stocks = future_seed_stocks.result()
            #         seed_config = future_seed_config.result()

            #     return qs_plantio, qs_sent_seeds, seed_stocks, seed_config

            # qs_plantio, qs_sent_seeds, seed_stocks, seed_config = fetch_all_queries(safra_filter, cicle_filter)
            
            # Initialize an empty list to hold the data for the table
            table_data = []

            # Create a set of all unique (fazenda, variedade) pairs from qs_plantio and qs_sent_seeds
            all_fazenda_variedade_pairs = set()

            # Add pairs from qs_plantio
            for plantio in qs_plantio:
                fazenda_nome = plantio["plantio__talhao__fazenda__fazenda__nome"]
                variedade_nome = plantio["plantio__variedade__variedade"]
                all_fazenda_variedade_pairs.add((fazenda_nome, variedade_nome))

            # Add pairs from qs_sent_seeds
            for sent_seed in qs_sent_seeds:
                fazenda_nome = sent_seed["destino__nome"]
                variedade_nome = sent_seed["variedade__variedade"]
                all_fazenda_variedade_pairs.add((fazenda_nome, variedade_nome))

            # Loop through all unique (fazenda, variedade) pairs
            for fazenda_nome, variedade_nome in all_fazenda_variedade_pairs:
                # Fetch data from both querysets based on the current fazenda and variedade
                plantio = qs_plantio.filter(plantio__talhao__fazenda__fazenda__nome=fazenda_nome, plantio__variedade__variedade=variedade_nome).order_by('plantio__talhao__fazenda__fazenda__nome').first()
                sent_seeds = qs_sent_seeds.filter(destino__nome=fazenda_nome, variedade__variedade=variedade_nome).order_by('destino__nome').first()
                seed_stock = seed_stocks.filter(fazenda__nome=fazenda_nome, variedade__variedade=variedade_nome).order_by('fazenda__nome').first()
                seed_config_value = seed_config.filter(fazenda__nome=fazenda_nome, variedade__variedade=variedade_nome).order_by('fazenda__nome').first()

                # Fill in values for each column
                peso_total = sent_seeds["total_area_plantada"] if sent_seeds else 0
                estoque = seed_stock["estoque_atual"] if seed_stock else 0
                utilizado = peso_total - estoque
                area_plantada = plantio["total_area_plantada"] if plantio else 0
                semente_ha = round((utilizado / area_plantada), 2) if area_plantada else 0
                ultima_reg = seed_config_value["regulagem"] if seed_config_value else 0

                if ultima_reg > 0:
                    date_string = seed_config_value['data_apontamento']
                    formatted_date = date_string.strftime("%d/%m/%Y")
                    ultima_reg = f"{formatted_date} - {str(ultima_reg).replace('.', ',')} Kg"

                # Add the row to the table data
                row = {
                    "Destino": fazenda_nome,
                    "Produto": variedade_nome,
                    "Cultura": sent_seeds["variedade__cultura__cultura"] if sent_seeds else '',
                    "Peso_Total": peso_total,
                    "Estoque": estoque,
                    "Utilizado": utilizado,
                    "Area_Plantada": area_plantada,
                    "Semente_Ha": semente_ha,
                    "Ultima_Regulagem": ultima_reg
                }

                table_data.append(row)
                        
            table_data.sort(key = lambda x : x['Destino'])
            data = {
                'qs_plantio': qs_plantio,
                "qs_sent_seed": qs_sent_seeds,
                "qs_sent_seeds_totals": qs_sent_seeds_totals,
                'qs_stock': seed_stocks,
                'qs_regulagem': seed_config,
                'query_table': table_data,
                
            }
            response = {
                "msg": f"Consulta sobre as sementes realizada com sucesso!!",
                "dados": data,
            }
            return Response(response, status=status.HTTP_200_OK)
        except Exception as e:
            print("erro ao pegar os dados das Sementes", e)
            response = {
                "msg": f"Erro gerar os dados das Sementes",
                "error": f"Error ao pegar os dados das Sementes , Erro: {e}",  # General error message
            }
            return Response(response, status=status.HTTP_208_ALREADY_REPORTED)



    @action(detail=False, methods=["GET", "POST"])
    def get_plot_mapa_data_fetchrn_app(self, request, pk=None):
        if not request.user.is_authenticated:
            return Response(
                {"message": "Você precisa estar logado!!!"},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            # 1) Params básicos (query -> body -> default)
            safra_filter = (
                request.query_params.get("safra")
                or request.data.get("safra")
                or "2025/2026"
            )

            ciclo_filter = (
                request.query_params.get("ciclo")
                or request.data.get("ciclo")
                or "3"
            )

            farm_filter = (
                request.query_params.get("farm")
                or request.data.get("farm")
                or None
            )

            mode = (
                request.query_params.get("mode")
                or request.data.get("mode")
                or "default"
            )

            # 2) Pairs enviados pelo novo fluxo
            pairs_request = request.data.get("pairs") or []

            normalized_pairs_request = []

            if isinstance(pairs_request, (list, tuple)):
                for pair in pairs_request:
                    if not isinstance(pair, dict):
                        continue

                    safra = str(
                        pair.get("safra")
                        or pair.get("safra__safra")
                        or ""
                    ).strip()

                    ciclo = str(
                        pair.get("ciclo")
                        if pair.get("ciclo") is not None
                        else pair.get("ciclo__ciclo")
                        or ""
                    ).strip()

                    if not safra or not ciclo:
                        continue

                    pair_data = {
                        "safra": safra,
                        "ciclo": ciclo,
                    }

                    if pair_data not in normalized_pairs_request:
                        normalized_pairs_request.append(pair_data)

            # 3) onlyIds (query -> body)
            only_ids = (
                request.query_params.get("onlyIds")
                or request.data.get("onlyIds")
                or []
            )

            # Normaliza onlyIds (aceita lista ou "1,2,3")
            if isinstance(only_ids, str):
                only_ids = [
                    x.strip()
                    for x in only_ids.split(",")
                    if x.strip()
                ]

            normalized_only_ids = []

            if isinstance(only_ids, (list, tuple)):
                for x in only_ids:
                    if x is None:
                        continue

                    try:
                        normalized_only_ids.append(int(x))
                    except (TypeError, ValueError):
                        continue

            # 4) Base queryset (sempre exclui Milheto)
            base_qs = Plantio.objects.filter(
                ~Q(variedade__cultura__cultura="Milheto")
            ).filter(ativo=True).filter(plantio_descontinuado=False)

            if farm_filter is not None:
                farm_name = str(request.data.get("farmName") or request.query_params.get("farmName") or "").strip()
                project_candidates = Projeto.objects.filter(
                    Q(id_farmbox=farm_filter) |
                    Q(pk=farm_filter, id_farmbox__isnull=True)
                )
                if farm_name:
                    # FarmBox uses "Fazenda", while Django uses "Projeto".
                    # Compare normalized full names only within the ID candidates,
                    # keeping ambiguous operational IDs safely rejected.
                    import unicodedata

                    def normalize_project_name(value):
                        normalized = "".join(
                            char for char in unicodedata.normalize("NFD", str(value or ""))
                            if not unicodedata.combining(char)
                        ).casefold()
                        parts = normalized.split()
                        if parts and parts[0] in ("projeto", "fazenda"):
                            parts = parts[1:]
                        return " ".join(parts)

                    requested_name = normalize_project_name(farm_name)
                    project_ids = [
                        project_id
                        for project_id, name in project_candidates.values_list("pk", "nome")
                        if requested_name and normalize_project_name(name) == requested_name
                    ]
                else:
                    # Preserve legacy callers that only send a Farmbox identifier.
                    project_ids = list(
                        project_candidates.filter(id_farmbox=farm_filter)
                        .values_list("pk", flat=True)[:2]
                    )
                if len(project_ids) != 1:
                    return Response({"message": "Projeto não encontrado ou identificador ambíguo."}, status=400)
                base_qs = base_qs.filter(talhao__fazenda_id=project_ids[0])

            meta = {
                "farm": farm_filter,
                "mode": "default",
                "pairs": [
                    {
                        "safra": safra_filter,
                        "ciclo": ciclo_filter,
                    }
                ],
            }

            # 5) Novo modo: busca todos os talhões da fazenda
            # para os pares de safra/ciclo enviados
            if mode == "farmSafraCiclo" and normalized_pairs_request:
                pair_q = Q()

                for pair in normalized_pairs_request:
                    pair_q |= Q(
                        safra__safra=pair["safra"],
                        ciclo__ciclo=pair["ciclo"],
                    )

                qs = base_qs.filter(pair_q)

                meta["mode"] = "farmSafraCiclo"
                meta["pairs"] = normalized_pairs_request

            # 6) Fluxo antigo com onlyIds
            elif normalized_only_ids:
                meta["mode"] = "onlyIds"

                # 6.1 Descobre pares de safra/ciclo presentes nos IDs
                pairs = list(
                    base_qs
                    .filter(Q(id_farmbox__in=normalized_only_ids) |
                            Q(id_farmbox__isnull=True, pk__in=normalized_only_ids))
                    .values(
                        "safra__safra",
                        "ciclo__ciclo"
                    )
                    .distinct()
                )

                # Se por algum motivo não achou pares, faz fallback pro default
                if not pairs:
                    qs = base_qs.filter(
                        safra__safra=safra_filter,
                        ciclo__ciclo=ciclo_filter,
                    )

                    meta["mode"] = "fallback_default"
                    meta["pairs"] = [
                        {
                            "safra": safra_filter,
                            "ciclo": ciclo_filter,
                        }
                    ]

                else:
                    # 6.2 Monta OR de todos os pares
                    pair_q = Q()
                    normalized_pairs = []

                    for p in pairs:
                        s = p.get("safra__safra")
                        c = p.get("ciclo__ciclo")

                        if s is None or c is None:
                            continue

                        normalized_pairs.append(
                            {
                                "safra": s,
                                "ciclo": c,
                            }
                        )

                        pair_q |= Q(
                            safra__safra=s,
                            ciclo__ciclo=c
                        )

                    meta["pairs"] = normalized_pairs

                    # 6.3 Busca TODOS os talhões da fazenda
                    # que estão em qualquer par safra/ciclo
                    qs = base_qs.filter(pair_q)

            else:
                # 7) Sem pairs e sem onlyIds -> comportamento antigo
                qs = base_qs.filter(
                    safra__safra=safra_filter,
                    ciclo__ciclo=ciclo_filter,
                )

            # 8) Retorno do mapa
            data = qs.values(
                "talhao__id_talhao",
                "talhao__fazenda__nome",
                "talhao__fazenda__id_farmbox",
                "talhao__fazenda_id",
                "talhao__map_geo_points",
                "talhao__map_centro_id",
                "talhao__fazenda__map_centro_id",
                "area_colheita",
                "map_geo_points",
                "map_centro_id",
                "pk",
                "id_farmbox",
                "safra__safra",
                "ciclo__ciclo",
                "variedade__nome_fantasia",
                "variedade__cultura__cultura",
                "variedade__cultura__map_color",
                "variedade__cultura__map_color_line",
                "plantio_descontinuado",
                "finalizado_colheita",
                "finalizado_plantio",
            )

            from diamante.farm_applicacoes.map_compat import normalize_map_rows
            return Response(
                {
                    "msg": "Consulta realizada com sucesso!!",
                    "meta": meta,
                    "data": normalize_map_rows(data),
                },
                status=status.HTTP_200_OK
            )

        except Exception as e:
            return Response(
                {"message": f"Ocorreu um Erro: {e}"},
                status=status.HTTP_400_BAD_REQUEST
            )

    
    @action(detail=False, methods=['GET'])
    def check_how_fast(self, request, *args, **kwargs):
        start_time = time.time()

        # Record processing start time
        process_start = time.time()

        response_data = { 'msg': 'good' }

        # Processing done, measure the time taken
        process_end = time.time()

        # Send the response
        end_time = time.time()

        # Log the breakdown
        print(f"Total Time Taken: {end_time - start_time:.4f} seconds")
        print(f"Processing Time: {process_end - process_start:.4f} seconds")
        print(f"Other Overheads: {end_time - process_end:.4f} seconds")

        # Return the response
        return Response(response_data, status=status.HTTP_200_OK)
    
    @action(detail=False, methods=["POST"])
    def kml_merge_view(self, request):
        try:
            payload = json.loads(request.body.decode("utf-8"))
            # payload esperado:
            # {
            #   "farmName": "Projeto X",
            #   "parcelas": [
            #       {"talhao": "B12", "coords": [{"latitude": -10.66, "longitude": -49.83}, ...]},
            #       ...
            #   ],
            #   "tol_m": 20.0,            // opcional (default 20)
            #   "corridor_width_m": 1.0   // opcional (default 1.0)
            # }
            parcelas = payload.get("parcelas") or []
            tol_m = float(payload.get("tol_m", 20.0))
            corridor_width_m = float(payload.get("corridor_width_m", 0.1))

            kml_str = merge_no_flood(parcelas, tol_m=tol_m, corridor_width_m=corridor_width_m)

            resp = HttpResponse(kml_str, content_type="application/vnd.google-earth.kml+xml")
            resp["Content-Disposition"] = f'attachment; filename="talhoes-merge.kml"'
            return resp

        except Exception as e:
            return JsonResponse({"detail": f"Erro ao processar: {e}"}, status=400)
        
    
    @action(detail=False, methods=["GET", "POST"])
    def get_navigation_map_data(self, request, pk=None):
        if not request.user.is_authenticated:
            return Response(
                {"message": "Você precisa estar logado!!!"},
                status=status.HTTP_401_UNAUTHORIZED
            )
        
        def resolve_plantio_status(item, planning_pairs):
            item_pair = (
                str(item["safra__safra"]).strip(),
                str(item["ciclo__ciclo"]).strip(),
            )

            area_colheita = item.get("area_colheita") or Decimal("0")
            area_planejamento = item.get("area_planejamento_plantio") or Decimal("0")
            area_parcial = item.get("area_parcial") or Decimal("0")

            try:
                area_colheita = Decimal(str(area_colheita))
            except Exception:
                area_colheita = Decimal("0")

            try:
                area_planejamento = Decimal(str(area_planejamento))
            except Exception:
                area_planejamento = Decimal("0")

            try:
                area_parcial = Decimal(str(area_parcial))
            except Exception:
                area_parcial = Decimal("0")

            colheita_finalizada_por_area = (
                area_colheita > Decimal("0")
                and area_parcial >= area_colheita
            )

            plantio_finalizado_por_area = (
                item.get("inicializado_plantio")
                and area_planejamento > Decimal("0")
                and area_colheita >= area_planejamento
            )

            # 1. Colheita finalizada tem prioridade máxima
            if item.get("finalizado_colheita") or colheita_finalizada_por_area:
                return "colhido", "Colhido"

            # 2. Plantio finalizado
            if item.get("finalizado_plantio") or plantio_finalizado_por_area:
                return "plantado", "Plantado"

            # 3. Plantio iniciado
            if item.get("inicializado_plantio"):
                return "em_plantio", "Em plantio"

            # 4. Ciclo configurado como Planejamento
            if item_pair in planning_pairs:
                return "planejado", "Planejado"

            # 5. Plantio com variedade definida
            if item.get("variedade__cultura__cultura"):
                return "planejado", "Planejado"

            return "sem_planejamento", "Sem planejamento"
    
        try:
            safra_filter = None
            ciclo_filter = None

            # Aceita POST body e query params
            if request.method == "POST":
                safra_filter = request.data.get("safra")
                ciclo_filter = request.data.get("ciclo")
            else:
                safra_filter = request.query_params.get("safra")
                ciclo_filter = request.query_params.get("ciclo")

            safra_filter = str(safra_filter).strip() if safra_filter else None
            ciclo_filter = str(ciclo_filter).strip() if ciclo_filter else None

            # ------------------------------------------------------------
            # 1. Ciclos operacionais válidos para a navegação
            # ------------------------------------------------------------
            navigation_current_filters = (
                CicloAtual.objects
                .select_related("safra", "ciclo")
                .filter(nome__in=["Plantio", "Colheita", "Planejamento"])
            )

            navigation_pairs = []

            for current in navigation_current_filters:
                if current.safra and current.ciclo:
                    navigation_pairs.append({
                        "nome": current.nome,
                        "safra": str(current.safra.safra).strip(),
                        "ciclo": str(current.ciclo.ciclo).strip(),
                    })

            planning_pairs = {
                (pair["safra"], str(pair["ciclo"]))
                for pair in navigation_pairs
                if pair["nome"] == "Planejamento"
            }

            # Fallback: prioriza Plantio, depois Colheita
            default_filter = (
                next((x for x in navigation_pairs if x["nome"] == "Plantio"), None)
                or next((x for x in navigation_pairs if x["nome"] == "Colheita"), None)
            )

            if not safra_filter or not ciclo_filter:
                if default_filter:
                    safra_filter = default_filter["safra"]
                    ciclo_filter = default_filter["ciclo"]

            # Segurança final se CicloAtual estiver mal configurado
            safra_filter = safra_filter or "2025/2026"
            ciclo_filter = str(ciclo_filter or "1")

            # Se o app mandar safra/ciclo fora dos CicloAtual permitidos,
            # força para Plantio/Colheita configurado no banco.
            if navigation_pairs:
                requested_pair_is_valid = any(
                    pair["safra"] == safra_filter and pair["ciclo"] == str(ciclo_filter)
                    for pair in navigation_pairs
                )

                if not requested_pair_is_valid and default_filter:
                    safra_filter = default_filter["safra"]
                    ciclo_filter = default_filter["ciclo"]

            # Q exato para evitar combinação cruzada.
            navigation_q = Q()

            for pair in navigation_pairs:
                navigation_q |= Q(
                    safra__safra=pair["safra"],
                    ciclo__ciclo=pair["ciclo"],
                    ativo=True
                )

            # Se não houver CicloAtual configurado, evita retornar histórico inteiro.
            if not navigation_pairs:
                navigation_q = Q(
                    safra__safra=safra_filter,
                    ciclo__ciclo=ciclo_filter,
                    ativo=True
                )

            # ------------------------------------------------------------
            # 2. Índice leve de filtros
            # ------------------------------------------------------------
            qs_filters_index = (
                Plantio.objects
                .select_related(
                    "safra",
                    "ciclo",
                    "talhao",
                    "talhao__fazenda",
                    "talhao__fazenda__fazenda",
                    "variedade",
                    "variedade__cultura",
                )
                .values(
                    "safra__safra",
                    "ciclo__ciclo",

                    "talhao__fazenda__fazenda__nome",
                    "talhao__fazenda__nome",
                    "talhao__fazenda__id",
                    "talhao__fazenda__id_farmbox",

                    "variedade__nome_fantasia",
                    "variedade__variedade",
                    "variedade__cultura__cultura",

                    "finalizado_plantio",
                    "inicializado_plantio",
                    "finalizado_colheita",
                    "plantio_descontinuado",

                    # Necessários para calcular status "colhido" por área também no filters_index
                    "area_colheita",
                    "area_planejamento_plantio",
                    "area_parcial",
                )
                .filter(
                    navigation_q,
                    plantio_descontinuado=False,
                )
                .distinct()
                .order_by(
                    "talhao__fazenda__fazenda__nome",
                    "talhao__fazenda__nome",
                    "safra__safra",
                    "ciclo__ciclo",
                    "variedade__cultura__cultura",
                    "variedade__nome_fantasia",
                )
            )

            filters_index_map = {}

            for item in qs_filters_index:
                status_key, status_label = resolve_plantio_status(item, planning_pairs)

                row = {
                    "fazenda_grupo": item["talhao__fazenda__fazenda__nome"],
                    "projeto": item["talhao__fazenda__nome"],
                    "projeto_id": item["talhao__fazenda__id"],
                    "projeto_id_farmbox": item["talhao__fazenda__id_farmbox"],

                    "safra": item["safra__safra"],
                    "ciclo": str(item["ciclo__ciclo"]),

                    "cultura": item["variedade__cultura__cultura"],
                    "variedade": item["variedade__nome_fantasia"],
                    "variedade_nome": item["variedade__variedade"],

                    "status": status_key,
                    "status_label": status_label,
                }

                key = (
                    f'{row["fazenda_grupo"]}|'
                    f'{row["projeto"]}|'
                    f'{row["safra"]}|'
                    f'{row["ciclo"]}|'
                    f'{row["cultura"]}|'
                    f'{row["variedade"]}|'
                    f'{row["status"]}'
                )

                filters_index_map[key] = row

            filters_index = list(filters_index_map.values())

            # ------------------------------------------------------------
            # 3. Query principal do mapa
            # ------------------------------------------------------------
            qs_plantio = (
                Plantio.objects
                .select_related(
                    "safra",
                    "ciclo",
                    "talhao",
                    "talhao__fazenda",
                    "talhao__fazenda__fazenda",
                    "variedade",
                    "variedade__cultura",
                )
                .values(
                    "id",
                    "id_farmbox",

                    "safra__safra",
                    "ciclo__ciclo",

                    "talhao__id_talhao",
                    "talhao__id_unico",
                    "talhao_id",

                    "talhao__fazenda__id",
                    "talhao__fazenda__nome",
                    "talhao__fazenda__id_farmbox",
                    "talhao__fazenda__map_centro_id",
                    "talhao__fazenda__map_zoom",

                    "talhao__fazenda__fazenda__nome",

                    "variedade__nome_fantasia",
                    "variedade__variedade",
                    "variedade__dias_ciclo",
                    "variedade__cultura__cultura",
                    "variedade__cultura__map_color",
                    "variedade__cultura__map_color_line",

                    "finalizado_plantio",
                    "inicializado_plantio",
                    "finalizado_colheita",
                    "plantio_descontinuado",

                    "area_colheita",
                    "area_planejamento_plantio",
                    "area_parcial",

                    "data_plantio",
                    "data_prevista_plantio",
                    "data_prevista_colheita",

                    "map_centro_id",
                    "map_geo_points",
                )
                .filter(
                    navigation_q,
                    plantio_descontinuado=False,
                )
                .order_by(
                    "talhao__fazenda__fazenda__nome",
                    "talhao__fazenda__nome",
                    "talhao__id_talhao",
                )
            )

            plantio_ids = [x["id"] for x in qs_plantio]

            # ------------------------------------------------------------
            # 4. Cargas / Colheita agregada por plantio
            # ------------------------------------------------------------
            qs_colheita = (
                Colheita.objects
                .filter(plantio_id__in=plantio_ids)
                .values("plantio_id")
                .annotate(
                    peso_kg=Round(Sum("peso_liquido"), precision=2),
                    peso_scs=Round(Sum("peso_scs_limpo_e_seco"), precision=2),
                    total_romaneio=Count("romaneio"),
                )
            )

            colheita_by_plantio = {
                item["plantio_id"]: item
                for item in qs_colheita
            }

            result = []

            total_area = Decimal("0")
            total_area_plantada = Decimal("0")
            total_area_colhida = Decimal("0")
            total_peso_kg = Decimal("0")
            total_peso_scs = Decimal("0")

            for item in qs_plantio:
                plantio_id = item["id"]

                area = item["area_colheita"] or Decimal("0")
                area_planejamento = item["area_planejamento_plantio"] or Decimal("0")
                area_parcial = item["area_parcial"] or Decimal("0")

                colheita = colheita_by_plantio.get(plantio_id, {})

                peso_kg = colheita.get("peso_kg") or Decimal("0")
                peso_scs = colheita.get("peso_scs") or Decimal("0")
                total_romaneio = colheita.get("total_romaneio") or 0

                status_key, status_label = resolve_plantio_status(item, planning_pairs)

                if status_key == "colhido":
                    area_base_produtividade = area
                else:
                    area_base_produtividade = area_parcial

                produtividade = 0

                if area_base_produtividade and peso_scs:
                    try:
                        produtividade = round(float(peso_scs) / float(area_base_produtividade), 2)
                    except Exception:
                        produtividade = 0

                fill_color = item["variedade__cultura__map_color"]
                line_color = item["variedade__cultura__map_color_line"]

                if not fill_color:
                    if status_key == "sem_planejamento":
                        fill_color = "#FFFFFF"
                    elif status_key == "em_plantio":
                        fill_color = "#FACC15"
                    elif status_key == "plantado":
                        fill_color = "#22C55E"
                    elif status_key == "colhido":
                        fill_color = "#A16207"
                    else:
                        fill_color = "#CBD5E1"

                if not line_color:
                    line_color = "#334155"

                total_area += area
                total_area_plantada += area if status_key in ["plantado", "colhido"] else Decimal("0")

                # Mantive como estava: soma a área parcial computada.
                total_area_colhida += area_parcial if area_parcial else Decimal("0")

                total_peso_kg += peso_kg
                total_peso_scs += peso_scs

                data_plantio = item["data_plantio"]
                data_prevista_plantio = item["data_prevista_plantio"]
                data_prevista_colheita_db = item["data_prevista_colheita"]
                dias_ciclo = item["variedade__dias_ciclo"]

                data_base_colheita = data_plantio or data_prevista_plantio

                data_prevista_colheita_calc = add_days_to_date(
                    data_base_colheita,
                    dias_ciclo
                )

                data_prevista_colheita_final = (
                    data_prevista_colheita_db or data_prevista_colheita_calc
                )

                result.append({
                    "id": plantio_id,
                    "id_farmbox": item["id_farmbox"],

                    "safra": item["safra__safra"],
                    "ciclo": item["ciclo__ciclo"],

                    "fazenda_grupo": item["talhao__fazenda__fazenda__nome"],
                    "projeto": item["talhao__fazenda__nome"],
                    "projeto_id": item["talhao__fazenda__id"],
                    "projeto_id_farmbox": item["talhao__fazenda__id_farmbox"],

                    "parcela": item["talhao__id_talhao"],
                    "talhao_id": item["talhao_id"],
                    "talhao_id_unico": item["talhao__id_unico"],

                    "cultura": item["variedade__cultura__cultura"],
                    "variedade": item["variedade__nome_fantasia"],
                    "variedade_nome": item["variedade__variedade"],
                    "dias_ciclo": item["variedade__dias_ciclo"],

                    "status": status_key,
                    "status_label": status_label,

                    "finalizado_plantio": item["finalizado_plantio"],
                    "inicializado_plantio": item["inicializado_plantio"],
                    "finalizado_colheita": item["finalizado_colheita"],
                    "plantio_descontinuado": item["plantio_descontinuado"],

                    "area": float(area),
                    "area_planejamento_plantio": float(area_planejamento),
                    "area_parcial": float(area_parcial),

                    "data_plantio": item["data_plantio"],
                    "data_prevista_plantio": item["data_prevista_plantio"],
                    "data_prevista_colheita": data_prevista_colheita_final,

                    "peso_kg": float(peso_kg),
                    "peso_scs": float(peso_scs),
                    "produtividade": produtividade,
                    "total_romaneio": total_romaneio,

                    "map": {
                        "center": item["map_centro_id"],
                        "geo_points": item["map_geo_points"],
                        "projeto_center": item["talhao__fazenda__map_centro_id"],
                        "projeto_zoom": item["talhao__fazenda__map_zoom"],
                        "fill_color": fill_color,
                        "line_color": line_color,
                    },
                })

            # ------------------------------------------------------------
            # 5. Filtros baseados apenas nos CicloAtual válidos
            # ------------------------------------------------------------
            filters = {
                "safras": sorted(list(set([
                    x["safra"] for x in filters_index if x.get("safra")
                ]))),
                "ciclos": sorted(list(set([
                    str(x["ciclo"]) for x in filters_index if x.get("ciclo")
                ])), key=lambda x: int(x) if str(x).isdigit() else 999),
                "fazendas": sorted(list(set([
                    x["fazenda_grupo"] for x in filters_index if x.get("fazenda_grupo")
                ]))),
                "projetos": sorted(list(set([
                    x["projeto"] for x in filters_index if x.get("projeto")
                ]))),
                "culturas": sorted(list(set([
                    x["cultura"] for x in filters_index if x.get("cultura")
                ]))),
                "variedades": list({
                    f'{x.get("cultura")}|{x.get("variedade")}': {
                        "cultura": x.get("cultura"),
                        "variedade": x.get("variedade"),
                        "variedade_nome": x.get("variedade_nome"),
                    }
                    for x in filters_index
                    if x.get("variedade")
                }.values()),
                "statuses": [
                    {"key": "sem_planejamento", "label": "Sem planejamento"},
                    {"key": "planejado", "label": "Planejado"},
                    {"key": "em_plantio", "label": "Em plantio"},
                    {"key": "plantado", "label": "Plantado"},
                    {"key": "colhido", "label": "Colhido"},
                ],
                "operational_cycles": navigation_pairs,
            }

            response = {
                "msg": "Consulta realizada com sucesso!",
                "safra": safra_filter,
                "ciclo": ciclo_filter,
                "total_return": len(result),
                "filters": filters,
                "filters_index": filters_index,
                "totals": {
                    "total_parcelas": len(result),
                    "area_total": float(total_area),
                    "area_plantada": float(total_area_plantada),
                    "area_colhida": float(total_area_colhida),
                    "peso_kg": float(total_peso_kg),
                    "peso_scs": float(total_peso_scs),
                },
                "data": result,
            }

            return Response(response, status=status.HTTP_200_OK)

        except Exception as e:
            print("Erro em get_navigation_map_data:", e)
            return Response(
                {"message": f"Ocorreu um Erro: {e}"},
                status=status.HTTP_400_BAD_REQUEST
            )

class DefensivoViewSet(viewsets.ModelViewSet):
    queryset = Defensivo.objects.all().order_by("produto")
    serializer_class = DefensivoSerializer
    authentication_classes = (CachedTokenAuthentication,)
    permission_classes = (IsAuthenticated,)
    
    def _mask_sensitive_headers(self, headers: dict) -> dict:
        """
        Remove/mascara coisas sensíveis antes de enviar por e-mail/log.
        """
        masked = {}
        for k, v in (headers or {}).items():
            lk = str(k).lower()

            # mascara authorization/token/cookie etc
            if lk in ("authorization", "cookie", "set-cookie", "x-api-key"):
                if isinstance(v, str) and len(v) > 14:
                    masked[k] = v[:10] + "..." + v[-4:]
                else:
                    masked[k] = "***"
            else:
                masked[k] = v
        return masked


    def _dict_to_rows(self, obj, prefix=""):
        """
        Flatteia dict/list em linhas (key, value) para tabela.
        """
        rows = []

        if isinstance(obj, dict):
            for k, v in obj.items():
                key = f"{prefix}{k}" if prefix else str(k)
                if isinstance(v, (dict, list)):
                    rows.extend(self._dict_to_rows(v, prefix=key + "."))
                else:
                    rows.append((key, v))
            return rows

        if isinstance(obj, list):
            for i, v in enumerate(obj):
                key = f"{prefix}[{i}]"
                if isinstance(v, (dict, list)):
                    rows.extend(self._dict_to_rows(v, prefix=key + "."))
                else:
                    rows.append((key, v))
            return rows

        rows.append((prefix or "value", obj))
        return rows


    @action(detail=False, methods=["POST"])
    @observe_fiscal_callback("nf_deleted")
    def payload_from_protheus_delete_nf(self, request):

        # 1) Lê o body bruto primeiro
        try:
            raw_body = request.body.decode("utf-8") if request.body else ""
        except Exception as e:
            raw_body = f"Erro ao tentar ler o body: {e}"

        # 2) Depois request.data (DRF)
        try:
            payload_data = request.data
        except Exception:
            payload_data = None

        query_params = request.query_params

        # 3) Fallback se request.data vier vazio
        if (payload_data is None or payload_data == "" or payload_data == {} or payload_data == []) and raw_body:
            try:
                payload_data = json.loads(raw_body)
            except json.JSONDecodeError:
                payload_data = None

        payload = payload_data or {}

        # multipart/form-data pode vir como QueryDict
        if isinstance(payload, QueryDict):
            payload = payload.dict()

        record_payload(request, payload)
        received_at = timezone.now()

        headers_dict = dict(request.headers) if hasattr(request, "headers") else {}
        safe_headers = self._mask_sensitive_headers(headers_dict)

        print("\n================ DELETE NF PROTHEUS ================")
        print(f"Content-Type recebido: {request.content_type}")
        print(f"Headers (masked): {safe_headers}")
        print("---------------------------------------------------")
        print(f"request.body: {raw_body}")
        print(f"request.data: {payload_data}")
        print(f"query_params: {query_params}")
        print("===================================================\n")

        email_sent = False
        email_error = ""
        gmail_result = None

        try:

            body = f"""
                DELETE NF - PAYLOAD RECEBIDO

                Received at:
                {received_at}

                Content-Type:
                {request.content_type}

                Query Params:
                {json.dumps(dict(query_params), indent=2, ensure_ascii=False)}

                Headers (masked):
                {json.dumps(safe_headers, indent=2, ensure_ascii=False)}

                Raw Body:
                {raw_body}

                Parsed Payload:
                {json.dumps(payload, indent=2, ensure_ascii=False)}
            """

            subject = f"[Protheus][Delete NF] Payload recebido ({received_at.strftime('%Y-%m-%d %H:%M:%S')})"

            gmail_result = send_mail_gmail_api(
                subject=subject,
                body_html=f"<pre>{body}</pre>",
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", ""),
                to_emails=["marcelo@gdourado.com.br"],
                cc_emails=[],
                attachments=[],
                fail_silently=False,
            )

            email_sent = True

        except Exception as e:
            email_error = str(e)

        return Response(
            {
                "received": True,
                "received_at": received_at,
                "payload_type": type(payload).__name__,
                "keys": list(payload.keys()) if isinstance(payload, dict) else None,
                "email_sent": email_sent,
                "email_error": email_error,
                "gmail_result": gmail_result,
                "payload": payload,
            },
            status=status.HTTP_200_OK,
        )


    @action(detail=False, methods=["POST"])
    @observe_fiscal_callback("nf_received")
    def payload_from_protheus_to_farmbox(self, request):
        try:
            raw_body = request.body.decode("utf-8") if request.body else ""
        except Exception as e:
            raw_body = f"Erro ao tentar ler o body: {e}"

        try:
            payload_data = request.data
        except Exception:
            payload_data = None

        query_params = request.query_params

        parsed_data = None

        # 1) usa request.data se vier certo
        if isinstance(payload_data, dict) and payload_data:
            parsed_data = payload_data
            logger.warning("Protheus: usando request.data parseado pelo DRF.")

        # 2) fallback robusto via raw_body
        if not parsed_data:
            parsed_data = _parse_protheus_payload(raw_body)
            logger.warning("Protheus: usando parse robusto do raw_body.")

        # 3) garantia
        if not isinstance(parsed_data, dict):
            parsed_data = {}

        record_payload(request, parsed_data)
        logger.warning("PAYLOAD FINAL PROTHEUS: %s", parsed_data)

        doc = parsed_data.get("doc") or "-"
        filial_origem = parsed_data.get("filial_origem") or "-"
        itens = parsed_data.get("itens") or []

        if not isinstance(itens, list):
            itens = []

        itens_enriched = []
        total_quantidade = 0
        sucesso_count = 0
        erro_count = 0

        for idx, item in enumerate(itens, start=1):
            if isinstance(item, QueryDict):
                item = item.dict()

            if not isinstance(item, dict):
                item = {"raw_item": item}

            item_enriched = dict(item)

            quantidade = item_enriched.get("quantidade")
            try:
                total_quantidade += float(quantidade or 0)
            except Exception:
                pass

            sucesso_raw = item_enriched.get("sucesso")
            sucesso = bool(sucesso_raw)

            if sucesso:
                sucesso_count += 1
            else:
                erro_count += 1

            retorno_raw = item_enriched.get("retorno")
            retorno_parsed = retorno_raw

            # tenta interpretar retorno
            if isinstance(retorno_raw, dict):
                retorno_parsed = retorno_raw
            elif isinstance(retorno_raw, str):
                retorno_parsed = _safe_json_loads(retorno_raw)

                # se _safe_json_loads devolver a própria string ou não resolver,
                # tenta uma segunda abordagem leve
                if isinstance(retorno_parsed, str):
                    try:
                        retorno_parsed = json.loads(retorno_raw.replace('\\"', '"'))
                    except Exception:
                        retorno_parsed = retorno_raw

            input_id = None
            storage_id = None
            storage_name = None
            defensivo_nome = None

            if isinstance(retorno_parsed, dict):
                input_id = retorno_parsed.get("input_id")
                storage_id = retorno_parsed.get("storage_id")
            else:
                input_id = item_enriched.get("input_id")
                storage_id = item_enriched.get("storage_id")

            if storage_id is not None:
                try:
                    storage_name = resolve_storage_name(storage_id)
                except Exception:
                    storage_name = None

            if input_id is not None:
                try:
                    defensivo_nome = resolve_defensivo_nome(input_id)
                except Exception:
                    defensivo_nome = None

            item_enriched["retorno_parsed"] = retorno_parsed
            item_enriched["input_id"] = input_id
            item_enriched["storage_id"] = storage_id
            item_enriched["storage_name"] = storage_name
            item_enriched["defensivo_nome"] = defensivo_nome
            item_enriched["item_index"] = idx

            itens_enriched.append(item_enriched)

        payload_enriched = dict(parsed_data)
        payload_enriched["itens"] = itens_enriched
        record_enriched(request, payload_enriched)

        received_at = timezone.now()

        # headers mascarados
        headers_dict = dict(request.headers) if hasattr(request, "headers") else {}
        safe_headers = self._mask_sensitive_headers(headers_dict)

        # debug
        print("\n================ INVESTIGAÇÃO PROTHEUS ================")
        print(f"Content-Type recebido: {request.content_type}")
        print(f"Headers (masked): {safe_headers}")
        print("-------------------------------------------------------")
        print(f"1. request.body (Texto BRUTO lido primeiro): {raw_body}")
        print(f"2. request.data (Parseado pelo DRF): {payload_data}")
        print(f"3. request.query_params (URL): {query_params}")
        print(f"4. parsed_data final: {parsed_data}")
        print("=======================================================\n")

        # =========================================================
        # NOVO: montagem / print / envio para Farmbox input_values
        # =========================================================
        SEND_TO_FARMBOX_INPUT_VALUES = True

        farmbox_input_values_url = "https://farmbox.cc/api/v1/input_values"
        farmbox_input_values_payloads = []
        farmbox_input_values_sent = []
        farmbox_input_values_errors = []
        
        storage_ids = list(
            {
                int(item.get("storage_id"))
                for item in itens_enriched
                if item.get("sucesso") and item.get("storage_id") not in [None, ""]
            }
        )

        projetos_by_storage = {
            projeto.storage_id_farmbox: projeto
            for projeto in Projeto.objects.select_related("fazenda").filter(
                storage_id_farmbox__in=storage_ids
            )
        }
        

        for item in itens_enriched:
            try:
                sucesso_item = bool(item.get("sucesso"))
                if not sucesso_item:
                    continue

                input_id = item.get("input_id")
                storage_id = item.get("storage_id")
                nf_valor = item.get("nf_valor")

                if input_id in [None, ""] or nf_valor in [None, ""]:
                    farmbox_input_values_errors.append(
                        {
                            "item_index": item.get("item_index"),
                            "produto": item.get("produto"),
                            "motivo": "input_id ou nf_valor ausente",
                            "input_id": input_id,
                            "storage_id": storage_id,
                            "nf_valor": nf_valor,
                        }
                    )
                    continue

                # TODO:
                # Buscar farm_id e harvest_id reais a partir do storage_id
                # Exemplo:
                # farm_id, harvest_id = resolve_farm_and_harvest_by_storage(storage_id)
                farm_id, harvest_id = resolve_farm_and_harvest_by_storage(storage_id, projetos_by_storage)

                farmbox_payload = {
                    "input_id": str(input_id),
                    "farm_id": str(farm_id) if farm_id is not None else None,
                    "harvest_id": str(harvest_id) if harvest_id is not None else None,
                    "value": str(nf_valor),
                }

                farmbox_input_values_payloads.append(
                    {
                        "item_index": item.get("item_index"),
                        "produto": item.get("produto"),
                        "produto_desc": item.get("produto_desc"),
                        "storage_id": storage_id,
                        "payload": farmbox_payload,
                    }
                )

                print("\n================ FARMBOX INPUT_VALUES ================")
                print(f"ITEM INDEX: {item.get('item_index')}")
                print(f"PRODUTO: {item.get('produto')} - {item.get('produto_desc')}")
                print(f"STORAGE ID: {storage_id}")
                print("PAYLOAD A ENVIAR:")
                print(json.dumps(farmbox_payload, indent=2, ensure_ascii=False))
                print("======================================================\n")

                if not farmbox_payload.get("farm_id") or not farmbox_payload.get("harvest_id"):
                    farmbox_input_values_errors.append(
                        {
                            "item_index": item.get("item_index"),
                            "produto": item.get("produto"),
                            "motivo": "farm_id/harvest_id ainda não resolvidos",
                            "storage_id": storage_id,
                            "payload": farmbox_payload,
                        }
                    )
                    continue

                if SEND_TO_FARMBOX_INPUT_VALUES:
                    response_farmbox = requests.post(
                        farmbox_input_values_url,
                        data=farmbox_payload,
                        headers={
                            "Authorization": settings.FARMBOX_ID,
                        },
                        timeout=60,
                    )

                    farmbox_input_values_sent.append(
                        {
                            "item_index": item.get("item_index"),
                            "produto": item.get("produto"),
                            "status_code": response_farmbox.status_code,
                            "response_text": response_farmbox.text,
                            "payload": farmbox_payload,
                        }
                    )

                    print("\n================ RESPONSE FARMBOX INPUT_VALUES =======")
                    print(f"ITEM INDEX: {item.get('item_index')}")
                    print(f"STATUS: {response_farmbox.status_code}")
                    print(f"BODY: {response_farmbox.text}")
                    print("======================================================\n")

            except Exception as e:
                farmbox_input_values_errors.append(
                    {
                        "item_index": item.get("item_index"),
                        "produto": item.get("produto"),
                        "motivo": str(e),
                    }
                )
                logger.exception(
                    "Erro ao montar/enviar input_values para o Farmbox. item_index=%s",
                    item.get("item_index"),
                )

        email_sent = False
        email_error = ""
        gmail_result = None

        try:
            html = render_to_string(
                "email/protheus_payload.html",
                {
                    "received_at": received_at,
                    "content_type": request.content_type,
                    "query_params": dict(request.query_params),
                    "headers": safe_headers,
                    "raw_body": raw_body,
                    "payload_rows": self._dict_to_rows(payload_enriched)
                    if isinstance(payload_enriched, (dict, list))
                    else [("payload", payload_enriched)],
                    "payload": payload_enriched,
                    "doc": payload_enriched.get("doc") or "-",
                    "filial_origem": payload_enriched.get("filial_origem") or "-",
                    "itens": itens_enriched,
                    "itens_count": len(itens_enriched),
                    "sucesso_count": sucesso_count,
                    "erro_count": erro_count,
                    "total_quantidade": total_quantidade,
                },
            )

            subject = (
                f"[Protheus] Payload recebido - doc {payload_enriched.get('doc', '-')}"
                f" ({received_at.strftime('%Y-%m-%d %H:%M:%S')})"
            )
            to_emails = ["marcelo@gdourado.com.br"]

            gmail_result = send_mail_gmail_api(
                subject=subject,
                body_html=html,
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", ""),
                to_emails=to_emails,
                cc_emails=[],
                attachments=[],
                fail_silently=False,
            )

            email_sent = True

        except Exception as e:
            email_sent = False
            email_error = str(e)
            logger.exception("Erro ao enviar e-mail do payload do Protheus")

        return Response(
            {
                "received": True,
                "received_at": received_at,
                "payload_type": type(payload_enriched).__name__,
                "keys": list(payload_enriched.keys()) if isinstance(payload_enriched, dict) else None,
                "email_sent": email_sent,
                "email_error": email_error,
                "gmail_result": gmail_result,
                "doc": payload_enriched.get("doc") or "-",
                "filial_origem": payload_enriched.get("filial_origem") or "-",
                "itens_count": len(itens_enriched),
                "sucesso_count": sucesso_count,
                "erro_count": erro_count,
                "total_quantidade": total_quantidade,
                "farmbox_input_values_send_enabled": SEND_TO_FARMBOX_INPUT_VALUES,
                "farmbox_input_values_url": farmbox_input_values_url,
                "farmbox_input_values_payloads_count": len(farmbox_input_values_payloads),
                "farmbox_input_values_sent_count": len(farmbox_input_values_sent),
                "farmbox_input_values_errors_count": len(farmbox_input_values_errors),
                "farmbox_input_values_payloads": farmbox_input_values_payloads,
                "farmbox_input_values_sent": farmbox_input_values_sent,
                "farmbox_input_values_errors": farmbox_input_values_errors,
                "payload": payload_enriched,
            },
            status=status.HTTP_200_OK,
        )
        
    
    @action(detail=False, methods=["POST"])
    def resumo_pre_st_protheus_analista(self, request):
        try:
            raw_body = request.body.decode("utf-8") if request.body else ""
        except Exception as e:
            raw_body = f"Erro ao tentar ler o body: {e}"

        try:
            payload_data = request.data
        except Exception:
            payload_data = None

        query_params = request.query_params
        parsed_data = None

        # 1) usa request.data se vier certo
        if isinstance(payload_data, dict) and payload_data:
            parsed_data = payload_data
            logger.warning("resumo_pre_st_protheus_analista: usando request.data parseado pelo DRF.")

        # 2) fallback robusto via raw_body
        if not parsed_data:
            parsed_data = _parse_protheus_payload(raw_body)
            logger.warning("resumo_pre_st_protheus_analista: usando parse robusto do raw_body.")

        # 3) garantia
        if not isinstance(parsed_data, dict):
            parsed_data = {}

        logger.warning("PAYLOAD FINAL resumo_pre_st_protheus_analista: %s", parsed_data)

        received_at = timezone.now()

        headers_dict = dict(request.headers) if hasattr(request, "headers") else {}
        safe_headers = self._mask_sensitive_headers(headers_dict)

        print("\n================ RESUMO PRE ST PROTHEUS ANALISTA ================")
        print(f"Content-Type recebido: {request.content_type}")
        print(f"Headers (masked): {safe_headers}")
        print("---------------------------------------------------------------")
        print(f"1. request.body (Texto BRUTO lido primeiro): {raw_body}")
        print(f"2. request.data (Parseado pelo DRF): {payload_data}")
        print(f"3. request.query_params (URL): {query_params}")
        print(f"4. parsed_data final: {parsed_data}")
        print("================================================================\n")

        email_sent = False
        email_error = ""
        gmail_result = None

        try:
            html = render_to_string(
                "email/protheus_payload_analise.html",
                {
                    "received_at": received_at,
                    "content_type": request.content_type,
                    "query_params": dict(request.query_params),
                    "headers": safe_headers,
                    "raw_body": raw_body,
                    "payload_rows": self._dict_to_rows(parsed_data)
                    if isinstance(parsed_data, (dict, list))
                    else [("payload", parsed_data)],
                    "payload": parsed_data,
                    "doc": parsed_data.get("doc") or "-",
                    "filial_origem": parsed_data.get("filial_origem") or "-",
                    "itens": parsed_data.get("itens") or [],
                    "itens_count": len(parsed_data.get("itens") or []),
                    "sucesso_count": 0,
                    "erro_count": 0,
                    "total_quantidade": 0,
                },
            )

            subject = f"[Protheus] Resumo Pré ST Analista ({received_at.strftime('%Y-%m-%d %H:%M:%S')})"
            to_emails = ["marcelo@gdourado.com.br"]

            gmail_result = send_mail_gmail_api(
                subject=subject,
                body_html=html,
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", ""),
                to_emails=to_emails,
                cc_emails=[],
                attachments=[],
                fail_silently=False,
            )

            email_sent = True

        except Exception as e:
            email_sent = False
            email_error = str(e)
            logger.exception("Erro ao enviar e-mail do payload resumo_pre_st_protheus_analista")

        return Response(
            {
                "received": True,
                "endpoint": "resumo_pre_st_protheus_analista",
                "received_at": received_at,
                "payload_type": type(parsed_data).__name__,
                "keys": list(parsed_data.keys()) if isinstance(parsed_data, dict) else None,
                "email_sent": email_sent,
                "email_error": email_error,
                "gmail_result": gmail_result,
                "payload": parsed_data,
            },
            status=status.HTTP_200_OK,
        )


    @action(detail=False, methods=["POST"])
    def confirmacao_st_protheus_ubs(self, request):
        try:
            raw_body = request.body.decode("utf-8") if request.body else ""
        except Exception as e:
            raw_body = f"Erro ao tentar ler o body: {e}"

        try:
            payload_data = request.data
        except Exception:
            payload_data = None

        query_params = request.query_params
        parsed_data = None

        # 1) usa request.data se vier certo
        if isinstance(payload_data, dict) and payload_data:
            parsed_data = payload_data
            logger.warning("confirmacao_st_protheus_ubs: usando request.data parseado pelo DRF.")

        # 2) fallback robusto via raw_body
        if not parsed_data:
            parsed_data = _parse_protheus_payload(raw_body)
            logger.warning("confirmacao_st_protheus_ubs: usando parse robusto do raw_body.")

        # 3) garantia
        if not isinstance(parsed_data, dict):
            parsed_data = {}

        logger.warning("PAYLOAD FINAL confirmacao_st_protheus_ubs: %s", parsed_data)

        received_at = timezone.now()

        headers_dict = dict(request.headers) if hasattr(request, "headers") else {}
        safe_headers = self._mask_sensitive_headers(headers_dict)

        print("\n================ CONFIRMACAO ST PROTHEUS UBS ================")
        print(f"Content-Type recebido: {request.content_type}")
        print(f"Headers (masked): {safe_headers}")
        print("------------------------------------------------------------")
        print(f"1. request.body (Texto BRUTO lido primeiro): {raw_body}")
        print(f"2. request.data (Parseado pelo DRF): {payload_data}")
        print(f"3. request.query_params (URL): {query_params}")
        print(f"4. parsed_data final: {parsed_data}")
        print("============================================================\n")

        email_sent = False
        email_error = ""
        gmail_result = None

        try:
            html = render_to_string(
                "email/protheus_payload_analise.html",
                {
                    "received_at": received_at,
                    "content_type": request.content_type,
                    "query_params": dict(request.query_params),
                    "headers": safe_headers,
                    "raw_body": raw_body,
                    "payload_rows": self._dict_to_rows(parsed_data)
                    if isinstance(parsed_data, (dict, list))
                    else [("payload", parsed_data)],
                    "payload": parsed_data,
                    "doc": parsed_data.get("doc") or "-",
                    "filial_origem": parsed_data.get("filial_origem") or "-",
                    "itens": parsed_data.get("itens") or [],
                    "itens_count": len(parsed_data.get("itens") or []),
                    "sucesso_count": 0,
                    "erro_count": 0,
                    "total_quantidade": 0,
                },
            )

            
            subject = f"[Protheus] Confirmação ST UBS ({received_at.strftime('%Y-%m-%d %H:%M:%S')})"
            
            to_emails = ["marcelo@gdourado.com.br"]

            gmail_result = send_mail_gmail_api(
                subject=subject,
                body_html=html,
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", ""),
                to_emails=to_emails,
                cc_emails=[],
                attachments=[],
                fail_silently=False,
            )

            email_sent = True

        except Exception as e:
            email_sent = False
            email_error = str(e)
            logger.exception("Erro ao enviar e-mail do payload confirmacao_st_protheus_ubs")

        return Response(
            {
                "received": True,
                "endpoint": "confirmacao_st_protheus_ubs",
                "received_at": received_at,
                "payload_type": type(parsed_data).__name__,
                "keys": list(parsed_data.keys()) if isinstance(parsed_data, dict) else None,
                "email_sent": email_sent,
                "email_error": email_error,
                "gmail_result": gmail_result,
                "payload": parsed_data,
            },
            status=status.HTTP_200_OK,
        )
        
        
    def processar_em_background(self, task_id):
        # ✅ threads precisam disso (evita usar conexão herdada do request)
        close_old_connections()

        # 1) Marca como running (sem depender de get/objeto carregado)
        updated = BackgroundTaskStatus.objects.filter(task_id=task_id).update(
            status="running",
            started_at=timezone.now(),
            ended_at=None,
            result=None,
        )

        if updated == 0:
            # Se acontecer, é sintoma de race/roteamento/commit
            print(f"[BG] task_id não encontrado para iniciar: {task_id}")
            close_old_connections()
            return

        try:
            number_of_days_before = 10 if DEBUG else 7
            from_date = get_date(number_of_days_before)
            last_up = get_miliseconds(from_date)

            number_of_days_before_pluvi = 5 if DEBUG else 4
            from_date_pluvi = get_date(number_of_days_before_pluvi)
            last_up_pluvi = get_miliseconds(from_date_pluvi)

            data_applications = get_applications(updated_last=last_up)
            data_applications_pluvi = get_applications_pluvi(updated_last=last_up_pluvi)

            print("Iniciando atualização de aplicações...")
            generate_file_run("Aplicacoes", data_applications)
            print("Aplicações Atualizadas.\n")

            print("Iniciando atualização de pluviometria...")
            generate_file_run("Pluvi", data_applications_pluvi)
            print("Pluviometrias Atualizadas.\n")

            # 2) Done
            BackgroundTaskStatus.objects.filter(task_id=task_id).update(
                status="done",
                ended_at=timezone.now(),
                result={"message": "Atualização concluída com sucesso!"},
            )

        except Exception as e:
            # 3) Failed (grava erro)
            BackgroundTaskStatus.objects.filter(task_id=task_id).update(
                status="failed",
                ended_at=timezone.now(),
                result={"error": str(e)},
                # se você tiver um campo extra:
                # error_message=str(e)[:1000],
            )
            print("Erro no processamento em segundo plano:", e)

        finally:
            # ✅ fecha qualquer conexão aberta nessa thread
            close_old_connections()

    @action(detail=True, methods=["POST"])
    def save_defensivo_data(self, request, pk=None):
        if request.user.is_authenticated:
            if "defensivos" in request.data:
                try:
                    file = request.FILES["defensivos"]
                    entradas = openpyxl.load_workbook(file, data_only=True)
                    worksheet = entradas["defensivos"]
                    for col in worksheet.iter_rows(min_row=1, max_col=5, max_row=3000):
                        if col[1].value != None and col[0].value != "ID":
                            produto = col[0].value.strip()
                            unidade_medida = col[1].value
                            formulacao = col[2].value
                            tipo = col[3].value

                            try:
                                new_product = Defensivo(
                                    produto=produto,
                                    unidade_medida=unidade_medida,
                                    formulacao=formulacao,
                                    tipo=tipo,
                                )
                                new_product.save()
                                print(
                                    f"Novo Defensivo Salvo com sucesso!! - {new_product.produto}"
                                )
                            except Exception as e:
                                print(f"Erro ao Salvar o produto {produto} - Erro: {e}")
                    qs_defensivos = Defensivo.objects.all()
                    serializer_defensivos = DefensivoSerializer(
                        qs_defensivos, many=True
                    )

                    response = {
                        "msg": f"Defensivos Atualizados com sucesso!!",
                        "total_return": len(qs_defensivos),
                        "dados": serializer_defensivos.data,
                    }
                    return Response(response, status=status.HTTP_200_OK)
                except Exception as e:
                    response = {"message": f"Ocorreu um Erro: {e}"}
                    return Response(response, status=status.HTTP_400_BAD_REQUEST)
            else:
                response = {"message": "Arquivo desconhecido"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)


# --------------------- ---------------------- DEFENSIVOS API END  --------------------- ----------------------#


# --------------------- ---------------------- FARMBOX APPLICATIONS UPDATE API START  --------------------- ----------------------#
    
    @action(detail=False, methods=["POST", "GET"])  # importante: POST, não GET
    def update_farmbox_mongodb_data(self, request, pk=None):

        exists_running = BackgroundTaskStatus.objects.filter(
            task_name="update_farmbox",
            status__in=["pending", "running"]
        ).exists()

        if exists_running:
            return Response({
                "msg": "Já existe uma tarefa 'update_farmbox' em andamento.",
                "status": "locked"
            }, status=status.HTTP_429_TOO_MANY_REQUESTS)

        task_id = str(uuid.uuid4())

        BackgroundTaskStatus.objects.create(
            task_id=task_id,
            task_name="update_farmbox",
            status="pending",
        )

        def start_bg():
            t = Thread(target=self.processar_em_background, args=(task_id,), daemon=True)
            t.start()

        # ✅ garante que o registro foi commitado antes da thread rodar
        transaction.on_commit(start_bg)

        return Response({
            "msg": "Processamento iniciado em segundo plano!",
            "task_id": task_id,
        }, status=status.HTTP_200_OK)
    
    @action(detail=False, methods=["GET"])
    def get_defensivos_integration_farmbox(self, request):
        try:
            qs = (
                Defensivo.objects
                .filter(ativo=True)
                .filter(**({} if request.query_params.get("include_internal") == "true" else {"id_farmbox__isnull": False}))
                .exclude(tipo="operacao")    
                .annotate(
                    name        = F("produto"),          # produto ➜ name
                    dosage_unity= F("unidade_medida"),   # unidade_medida ➜ dosage_unity
                    input_id    = F("id_farmbox"),       # id_farmbox ➜ input_id
                )
                .values("name", "dosage_unity", "input_id", "id")  # só os aliases
            )
            response = {
                    "msg": f"Consulta realizada com sucesso!!",
                    "total_return": len(qs),
                    "dados": qs,
                }
            return Response(response, status=status.HTTP_200_OK)
        except Exception as e:
            response = {"message": f"Ocorreu um Erro em pegar os defensivos: {e}"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)


# --------------------- ---------------------- FARMBOX APPLICATIONS UPDATE API END  --------------------- ----------------------#


# --------------------- ---------------------- DEFENSIVOS API END  --------------------- ----------------------#


# --------------------- ---------------------- PROGRAMS API START  --------------------- ----------------------#


class ProgramasDetails(viewsets.ModelViewSet):
    queryset = Aplicacao.objects.all()
    serializer_class = AplicacaoSerializer
    authentication_classes = (CachedTokenAuthentication,)
    permission_classes = (IsAuthenticated,)

    @action(detail=False, methods=["GET", "POST"])
    def get_operacoes(self, request):
        if request.user.is_authenticated:
            try:
                safra_filter = None
                cicle_filter = None
                try:
                    safra_filter = request.data["safra"]
                    cicle_filter = request.data["ciclo"]
                except Exception as e:
                    print(e)
                print(safra_filter)
                print(cicle_filter)
                safra_filter = "2024/2025" if safra_filter == None else safra_filter
                cicle_filter = "1" if cicle_filter == None else cicle_filter
                qs = Aplicacao.objects.values(
                    "criados",
                    # "modificado",
                    "dose",
                    "obs",
                    "operacao__estagio",
                    "operacao__prazo_dap",
                    "operacao__programa__nome",
                    "valor_aplicacao",
                    "valor_final",
                    # "operacao__programa__nome_fantasia",
                    "operacao__programa__cultura__cultura",
                    "operacao__programa__safra__safra",
                    "operacao__programa__ciclo__ciclo",
                    "defensivo__produto",
                    "defensivo__tipo",
                    "defensivo__id_farmbox",
                ).filter(
                    Q(ativo=True)
                    & Q(operacao__programa__ativo=True)
                    & Q(operacao__ativo=True)
                ).filter(~Q(defensivo__tipo="operacao"))
                qs_estagios = Operacao.objects.values(
                    "estagio", "programa__nome", "prazo_dap", "obs"
                ).filter(Q(programa__ativo=True) & Q(ativo=True))
                qs_programas = (
                    Programa.objects.values(
                        "id",
                        "nome",
                        "nome_fantasia",
                        "safra__safra",
                        "ciclo__ciclo",
                        "cultura__cultura",
                        "versao",
                        "start_date",
                        "end_date",
                    )
                    .order_by(
                        "cultura__cultura",
                        "safra__safra",
                        "ciclo__ciclo",
                        "nome",
                    )
                    .filter(Q(ativo=True))
                )
                # qs_area_total_program = (
                #     Plantio.objects.values("programa__nome")
                #     .annotate(total=Sum("area_colheita"))
                #     .filter(~Q(programa=None) & Q(programa__ativo=True))
                # )
                
                qs_area_total_program = (
                    Programa.objects.filter(ativo=True)
                    .annotate(
                        programa__nome=F("nome"),
                        total=Coalesce(
                            Sum("programa_related_plantio__area_colheita"),
                            Value(0, output_field=DecimalField(max_digits=8, decimal_places=2)),
                        ),
                    )
                    .values("programa__nome", "total")
                    .order_by("programa__nome")
                )
                # serializer = AplicacaoSerializer(qs, many=True)
                response = {
                    "msg": f"Consulta realizada com sucesso!!",
                    "total_return": len(qs),
                    "dados": qs,
                    "estagios": qs_estagios,
                    "programas": qs_programas,
                    "area_total": qs_area_total_program,
                }
                return Response(response, status=status.HTTP_200_OK)
            except Exception as e:
                response = {"message": f"Ocorreu um Erro: {e}"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)


# --------------------- ---------------------- PROGRAMS API END  --------------------- ----------------------#


def remove_leading_zeros(num):
    return num.lstrip("0")


def adjust_parcelas(parcelas):
    list_parcelas = parcelas.replace("'", "").split(";")
    if len(list_parcelas) == 2:
        return list_parcelas[:-1]
    return parcelas.replace("'", "").split(";")[0:-1]


def adjust_percent_parcelas(percent):
    if len(percent) > 0:
        list_percent = percent.split(";")
        if len(list_percent) > 2:
            new_list = [float(x) / 100 for x in list_percent[0:-1]]
            return new_list
        else:
            return list_percent[0]
    else:
        return ""
    
def normalize(text):
    if not text:
        return ""
    return unicodedata.normalize("NFKD", str(text)).encode("ASCII", "ignore").decode("ASCII").upper()



def save_from_protheus_logic(data_json, user_id):
    # date_file = request.data["plantio"]
                # data_json = json.load(date_file)
                # plantio_query = Plantio.objects.all().filter(
                #     finalizado_plantio=True,
                #     finalizado_colheita=False,
                #     plantio_descontinuado=False,
                # )
                request_start = time.time()
                print('startTime: ', request_start)
                current_safra = CicloAtual.objects.filter(nome="Colheita")[0]
                plantio_objs = {
                    (p.safra.safra, p.ciclo.ciclo, p.talhao.fazenda.id_d, p.talhao.id_talhao): p
                    for p in Plantio.objects.select_related('safra', 'ciclo', 'talhao', 'talhao__fazenda')
                    .filter(finalizado_plantio=True, finalizado_colheita=False, plantio_descontinuado=False, safra=current_safra.safra)
                }
                
                # deposito_query = Deposito.objects.all()
                deposito_objs = {d.pk: d for d in Deposito.objects.all()}
                succes = 0
                failed = 0
                problem = []
                success_list = []
                
                data_json = sorted(data_json, key=lambda x: (x["Projeto"], int(x["Ticket"])))
                
                # Passo 1: preparar lista de possíveis duplicatas
                tickets_set = set()
                plantio_ids_cache = {}  # evita resolver o mesmo plantio várias vezes
                request_end = time.time()
                print(f"Tempo da requisição: {round(request_end - request_start, 2)} segundos")
                for item in data_json:
                    safra = item["Safra"]
                    ciclo = int(item["Ciclo"])
                    origem_id = int(remove_leading_zeros(str(item["Cod Projeto"])))  # 👈 Corrigido!
                    
                    
                    if normalize(item["Projeto"]) == "PROJETO SANTA MARIA":
                        origem_id = 11
                    
                    
                    parcelas = adjust_parcelas(item["Parcela"])
                    
                    for parcela in parcelas:
                        plantio = plantio_objs.get((safra, ciclo, origem_id, parcela))
                        if plantio:
                            plantio_id = plantio.id
                            plantio_ids_cache[(safra, ciclo, origem_id, parcela)] = plantio_id

                            final_ticket = f"{item['Filial']}{remove_leading_zeros(str(item['Ticket']))}"
                            romaneio = remove_leading_zeros(str(item["Num Romaneio"]))

                            tickets_set.add((final_ticket, plantio_id, romaneio))
                        else:
                            print(f"⚠️ Plantio não encontrado para {safra}/{ciclo} - {origem_id}/{parcela}")
                
                print('plantio id cache', plantio_ids_cache)
                # 2. Construir Q object para consulta em lote
                query = Q()
                for ticket, plantio_id, romaneio in tickets_set:
                    query |= Q(ticket=ticket, plantio_id=plantio_id, romaneio=romaneio)

                # 3. Fazer a consulta uma única vez
                existing_records = set(
                    Colheita.objects.filter(query).values_list("ticket", "plantio_id", "romaneio")
                )
                print('ecisting record', existing_records)
                
                for i in data_json:
                    try:
                        if len(i["Placa do veiculo"]) > 0:
                            data = i["Data de Pesagem Tara"]
                            if "/" in data:
                                data = datetime.datetime.strptime(
                                    data, "%d/%m/%Y"
                                ).strftime("%Y-%m-%d")
                            romaneio = remove_leading_zeros(str(i["Num Romaneio"]))
                            filial = i["Filial"]
                            ticket = remove_leading_zeros(str(i["Ticket"]))
                            placa = i["Placa do veiculo"]
                            motorista = i["Motorista"]
                            origem = i["Projeto"]
                            origem_id = remove_leading_zeros(str(i["Cod Projeto"]))
                            if normalize(i["Projeto"]) == "PROJETO SANTA MARIA":
                                origem_id = "11"

                            parcelas = adjust_parcelas(i["Parcela"])
                            peso_bruto = i["Peso Bruto"]
                            peso_tara = i["Peso Tara"]
                            peso_liquido = i["Peso Liquido"]
                            umidade = str(i["Umidade Entrada %"]).replace(',', '.')
                            impureza = str(i["Impureza Entrada %"]).replace(',', '.')
                            safra = i["Safra"]
                            ciclo = i["Ciclo"]
                            destino = i["Destino"]
                            percent_parcelas = adjust_percent_parcelas(
                                i["Percentual_Parcela"]
                            )
                            id_farmtruck = i["ID_Integracao"]
                            
                            destino_norm = normalize(destino)

                            if "UBS" in destino_norm:
                                destino = 2
                            elif "BADU" in destino_norm:
                                destino = 10
                            elif "FAZENDAO" in destino_norm:
                                destino = 4
                            elif "DIAMANTE" in destino_norm:
                                destino = 1
                            elif "BIGUA" in destino_norm:
                                destino = 3
                            elif "AGB" in destino_norm:
                                destino = 11
                            elif "JK" in destino_norm:
                                destino = 7

                            final_ticket = f"{filial}{ticket}"
                            print(i)
                            if len(parcelas) > 1:
                                for index, parcela in enumerate(parcelas):
                                    print('get plantoid: ', str(safra), int(ciclo), int(origem_id), str(parcela))
                                    plantio_id = plantio_ids_cache.get((str(safra), int(ciclo), int(origem_id), str(parcela)))
                                    if not plantio_id:
                                        print('plantio id nao encontrado')
                                        get_proj = Projeto.objects.get(id_d=int(origem_id))
                                        print('plantio id: ', plantio_id)
                                        print('Projeto: ', get_proj.nome)
                                        print('data to Find: ', str(safra), int(ciclo), int(origem_id), str(parcela))
                                        failed += 1
                                        problem_load = {
                                            "parcela": parcela,
                                            "projeto": get_proj.nome,
                                            "romaneio": romaneio,
                                            "ticket": ticket if ticket else 'Sem Ticket',
                                            "error": 'ID NAO ENCONTRADO',
                                            "id_farmtruck": id_farmtruck,
                                        }
                                        problem.append(problem_load)
                                        continue  # plantio não encontrado, já foi avisado

                                    if len(percent_parcelas) > 0:
                                        peso_bruto_considerado = int(
                                            peso_bruto * percent_parcelas[index]
                                        )
                                        peso_tara_considerado = int(
                                            peso_tara * percent_parcelas[index]
                                        )

                                    else:
                                        if index + 1 == len(parcelas):
                                            peso_bruto_considerado = int(
                                                peso_bruto / len(parcelas)
                                            )
                                            peso_tara_considerado = int(
                                                peso_tara / len(parcelas)
                                            )
                                            if peso_bruto % len(parcelas) != 0:
                                                peso_bruto_ajuste = peso_bruto % len(
                                                    parcelas
                                                )
                                                peso_bruto_considerado += peso_bruto_ajuste
                                            if peso_tara % len(parcelas) != 0:
                                                peso_tara_ajuste = peso_tara % len(parcelas)
                                                peso_tara_considerado += peso_tara_ajuste
                                    peso_liquido_considerado = int(
                                        peso_bruto_considerado - peso_tara_considerado
                                    )
                                    carga = {
                                        "data": data,
                                        "romaneio": romaneio,
                                        "ticket": final_ticket,
                                        "placa": placa,
                                        "motorista": motorista,
                                        "origem": origem,
                                        "origem_id": origem_id,
                                        "parcela": parcela,
                                        "peso_bruto": peso_bruto_considerado,
                                        "peso_tara": peso_tara_considerado,
                                        "peso_liquido": peso_liquido_considerado,
                                        "umidade": umidade,
                                        "impureza": impureza,
                                        "safra": safra,
                                        "ciclo": ciclo,
                                        "destino": destino,
                                        "id_farmtruck": id_farmtruck,
                                    }
                                    print(
                                        "Nova Carga: ",
                                        f"{Fore.CYAN}{carga}{Style.RESET_ALL}",
                                    )
                                    try:
                                        # plantio_id = plantio_query.get(
                                        #     safra__safra=safra,
                                        #     ciclo__ciclo=ciclo,
                                        #     talhao__fazenda__id_d=origem_id,
                                        #     talhao__id_talhao=parcela,
                                        # )
                                        # plantio_id = plantio_objs.get((safra, ciclo, origem_id, parcela))
                                        
                                        # deposito_id = deposito_query.get(pk=destino)
                                        deposito_id = deposito_objs.get(destino)

                                        if plantio_id and deposito_id:
                                            try:
                                                #  Check if a record with the same ticket and plantio_id already exists
                                                # if Colheita.objects.filter(ticket=final_ticket, plantio=plantio_id, romaneio=romaneio).exists():
                                                if (final_ticket, plantio_id, romaneio) in existing_records:
                                                    print(f"Duplicate record: ticket={final_ticket}, plantio={plantio_id}")
                                                    raise ValueError("Carga já cadastrada para este ticket e plantio.")
                                                new_carga = Colheita(
                                                    plantio_id=plantio_id,
                                                    deposito=deposito_id,
                                                    data_colheita=data,
                                                    romaneio=romaneio,
                                                    placa=placa,
                                                    motorista=motorista,
                                                    ticket=final_ticket,
                                                    peso_tara=peso_tara_considerado,
                                                    peso_bruto=peso_bruto_considerado,
                                                    umidade=Decimal(umidade),
                                                    impureza=Decimal(impureza),
                                                    id_farmtruck=id_farmtruck,
                                                )
                                                new_carga.save()
                                                succes += 1
                                                print(
                                                    f"{Fore.GREEN}Nova Carga incluida com sucesso: {new_carga}{Style.RESET_ALL}"
                                                )
                                                success_load = {
                                                    "parcela": parcela,
                                                    "projeto": origem,
                                                    "romaneio": romaneio,
                                                    "ticket": ticket,
                                                    "id_farmtruck": id_farmtruck,
                                                }
                                                success_list.append(success_load)
                                            except Exception as e:
                                                print(
                                                    f"Proglema em salvar a carga: {Fore.LIGHTRED_EX}{e}{Style.RESET_ALL}"
                                                )
                                                failed += 1
                                                problem_load = {
                                                    "parcela": parcela,
                                                    "projeto": origem,
                                                    "romaneio": romaneio,
                                                    "ticket": ticket if ticket else 'Sem Ticket',
                                                    "error": str(e),
                                                    "id_farmtruck": id_farmtruck,
                                                }

                                                problem.append(problem_load)
                                            print(f"{Fore.BLUE}{deposito_id}{Style.RESET_ALL}")
                                            print(f"{Fore.BLUE}{plantio_id}{Style.RESET_ALL}")
                                        else:
                                            print('plantio id: ', plantio_id)
                                            print('data to Find: ', str(safra), int(ciclo), int(origem_id), str(parcela))
                                            print('deposito id: ', deposito_id)
                                            print('Projeto: ', get_proj.nome)
                                            get_proj = Projeto.objects.get(id_d=int(origem_id))
                                            failed += 1
                                            problem_load = {
                                                "parcela": parcela,
                                                "projeto": get_proj.nome,
                                                "romaneio": romaneio,
                                                "ticket": ticket if ticket else 'Sem Ticket',
                                                "error": 'ID NAO ENCONTRADO',
                                                "id_farmtruck": id_farmtruck,
                                            }
                                            problem.append(problem_load)
                                    except Exception as e:
                                        print(
                                            f"plantio não encontrado - {Fore.LIGHTRED_EX}Origem: {origem} | Parcela: {parcela} | Erro: {e}{Style.RESET_ALL}"
                                        )
                                        failed += 1
                                        problem_load = {
                                            "parcela": parcela,
                                            "projeto": origem,
                                            "romaneio": romaneio,
                                            "ticket": ticket if ticket else 'Sem Ticket',
                                            "error": str(e),
                                            "id_farmtruck": id_farmtruck,
                                        }
                                        problem.append(problem_load)
                            else:
                                carga = {
                                    "data": data,
                                    "romaneio": romaneio,
                                    "ticket": final_ticket,
                                    "placa": placa,
                                    "motorista": motorista,
                                    "origem": origem,
                                    "origem_id": origem_id,
                                    "parcela": parcelas[0],
                                    "peso_bruto": peso_bruto,
                                    "peso_tara": peso_tara,
                                    "peso_liquido": peso_liquido,
                                    "umidade": umidade,
                                    "impureza": impureza,
                                    "safra": safra,
                                    "ciclo": ciclo,
                                    "destino": destino,
                                    "id_farmtruck": id_farmtruck,
                                }
                                print(
                                    "Nova Carga 1 parcela :",
                                    f"{Fore.LIGHTCYAN_EX}{carga}{Style.RESET_ALL}",
                                )
                                try:
                                    # plantio_id = plantio_query.get(
                                    #     safra__safra=safra,
                                    #     ciclo__ciclo=ciclo,
                                    #     talhao__fazenda__id_d=origem_id,
                                    #     talhao__id_talhao=parcelas[0],
                                    # )
                                    # plantio_id = plantio_objs.get((safra, ciclo, origem_id, parcela))
                                    plantio_id = plantio_ids_cache.get((str(safra), int(ciclo), int(origem_id), str(parcelas[0])))
                                    deposito_id = deposito_objs.get(destino)
                                    if plantio_id and deposito_id:
                                        try:
                                            # if Colheita.objects.filter(ticket=final_ticket, plantio=plantio_id, romaneio=romaneio).exists():
                                            if (final_ticket, plantio_id, romaneio) in existing_records:
                                                print(f"Duplicate record: ticket={final_ticket}, plantio={plantio_id}")
                                                raise ValueError("Carga já cadastrada para este ticket e plantio.")
                                            new_carga = Colheita(
                                                plantio_id=plantio_id,
                                                deposito=deposito_id,
                                                data_colheita=data,
                                                romaneio=romaneio,
                                                placa=placa,
                                                motorista=motorista,
                                                ticket=final_ticket,
                                                peso_tara=peso_tara,
                                                peso_bruto=peso_bruto,
                                                umidade=Decimal(umidade),
                                                impureza=Decimal(impureza),
                                                id_farmtruck=id_farmtruck,
                                            )
                                            new_carga.save()
                                            succes += 1
                                            print(
                                                f"{Fore.GREEN}Nova Carga incluida com sucesso: {new_carga}{Style.RESET_ALL}"
                                            )
                                            success_load = {
                                                "parcela": parcelas[0],
                                                "projeto": origem,
                                                "romaneio": romaneio,
                                                "ticket": ticket,
                                                "id_farmtruck": id_farmtruck,
                                            }
                                            success_list.append(success_load)
                                        except Exception as e:
                                            print(
                                                f"Proglema em salvar a carga: {Fore.LIGHTRED_EX}{e}{Style.RESET_ALL}"
                                            )
                                            failed += 1
                                            problem_load = {
                                                "parcela": parcelas[0],
                                                "projeto": origem,
                                                "romaneio": romaneio,
                                                "ticket": ticket if ticket else 'Sem Ticket',
                                                "error": str(e),
                                                "id_farmtruck": id_farmtruck,
                                            }
                                            problem.append(problem_load)
                                        print(f"{Fore.BLUE}{deposito_id}{Style.RESET_ALL}")
                                        print(f"{Fore.BLUE}{plantio_id}{Style.RESET_ALL}")
                                    else:
                                        get_proj = Projeto.objects.get(id_d=int(origem_id))
                                        print('plantio id: ', plantio_id)
                                        print('Projeto: ', get_proj.nome)
                                        print('data to Find: ', str(safra), int(ciclo), int(origem_id), str(parcelas[0]))
                                        print('deposito id: ', deposito_id)
                                        failed += 1
                                        problem_load = {
                                            "parcela": parcelas[0],
                                            "projeto": get_proj.nome,
                                            "romaneio": romaneio,
                                            "ticket": ticket if ticket else 'Sem Ticket',
                                            "error": 'ID NAO ENCONTRADO',
                                            "id_farmtruck": id_farmtruck,
                                        }
                                        problem.append(problem_load)
                                except Exception as e:
                                    print(
                                        f"plantio não encontrado - {Fore.LIGHTRED_EX}Origem: {origem} | Parcela: {parcelas[0]} | Erro: {e}{Style.RESET_ALL}"
                                    )
                                    failed += 1
                                    problem_load = {
                                        "parcela": parcelas[0],
                                        "projeto": origem,
                                        "romaneio": romaneio,
                                        "ticket": ticket if ticket else 'Sem Ticket',
                                        "error": str(e),
                                        "id_farmtruck": id_farmtruck,
                                    }
                                    problem.append(problem_load)
                            print("\n")
                        else:
                            print("Carga sem Placa e para ser computada")
                            problem_load = {
                                "parcela": "SEM PLACA",
                                "projeto": "SEM PLACA",
                                "romaneio": remove_leading_zeros(str(i["Ticket"])),
                                "error": "SEM PLACA",
                                "ticket": "SEM TICKET",
                                "id_farmtruck": id_farmtruck,
                            }
                            problem.append(problem_load)
                    except Exception as e:
                        print(
                            f"{Fore.LIGHTRED_EX}Erro ao salvar a carga, verificar os campos fornecidos: {e}{Style.RESET_ALL}"
                        )
                # qs = Colheita.objects.all()
                # serializer = ColheitaSerializer(qs, many=True)
                # TODO
                id_farmtruck_problem_list = list(set([x["id_farmtruck"] for x in problem if len(x["id_farmtruck"]) > 5]))
                id_farmtruck_list = list(set([x["id_farmtruck"] for x in success_list if len(x["id_farmtruck"]) > 5 and x["id_farmtruck"] not in id_farmtruck_problem_list]))
                print(
                    "IDs Farmtruck incluido com sucesso: \n",
                )

                print('ids inseridos: ', id_farmtruck_list)
                if len(id_farmtruck_list) > 0:
                    headers = {
                        "Content-Type": "application/json",
                        "Authorization": f"Token {user_id}",
                    }
                    try:
                        response = requests.post(
                            f"{main_path_upload_ids}/romaneios/update-status-protheus-uploaded/",
                            headers=headers,
                            data=json.dumps(id_farmtruck_list),
                        )
                        print("response from send Ids:", response)
                    except Exception as e:
                        print(f"erro ao enviar os Ids para o servidor: {e}")
                request_end = time.time()  
                print(f"Tempo da requisição: {round(request_end - request_start, 2)} segundos")
                response = {
                        "msg": f"Cadastro das Cargas efetuado com sucesso!!!",
                        # "quantidade": len(serializer.data),
                        "data": {"includes": succes, "notincludes": failed},
                        "failed_load": problem,
                        "success_load": success_list,
                        # "data": serializer.data,
                    }
                return response
class ColheitaApiSave(viewsets.ModelViewSet):
    queryset = Colheita.objects.all()
    serializer_class = ColheitaSerializer
    authentication_classes = (CachedTokenAuthentication,)
    permission_classes = (IsAuthenticated,)

    @action(detail=True, methods=["GET"])
    def get_colheita_detail_react_native(self, request, pk=None):
        try:
            # qs = Colheita.objects.filter(plantio__id=pk).select_related("plantio", "deposito").prefetch_related("plantio__variedade", "plantio__talhao")
            qs = Colheita.objects.filter(plantio__id=pk).values(
                "data_colheita",
                "romaneio",
                "placa",
                "motorista",
                "ticket",
                "peso_tara",
                "peso_bruto",
                "umidade",
                "desconto_umidade",
                "impureza",
                "desconto_impureza",
                "peso_liquido",
                "peso_scs_liquido",
                "id_farmtruck",
            )
            # serializer = ColheitaResumoSerializer(qs, many=True)
            response ={
                "msg": 'Consulta realizada com sucesso!!',
                "data": qs
            }
            return Response(response, status=status.HTTP_201_CREATED)
        except Exception as e:
            print("Error here:", e)
            response = {
                "msg": "Erro ao pegar os dados",
                "error": f"Erro ao pegar os dados, Erro: {str(e)}",
            }
            return Response(response, status=status.HTTP_208_ALREADY_REPORTED)

    @action(detail=False, methods=["GET", "POST"])
    def save_from_protheus(self, request):
        start_time = time.time()
        print('startTime: ', start_time)
        user_id = Token.objects.get(user=request.user)
        try:
            if request.user.is_authenticated:
                data_json = request.data
                result = save_from_protheus_logic(data_json, user_id)
                try:
                    
                    return Response(result, status=status.HTTP_200_OK)
                except Exception as e:
                    response = {"message": f"Ocorreu um Erro: {e}"}
                    return Response(response, status=status.HTTP_400_BAD_REQUEST)
            else:
                response = {"message": "Você precisa estar logado!!!"}
                return Response(response, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            print('erro na requisicao: ', e)


class VisitasConsultasApi(viewsets.ModelViewSet):
    queryset = Visitas.objects.all()
    serializer_class = VisitasSerializer
    authentication_classes = (CachedTokenAuthentication,)
    permission_classes = (IsAuthenticated,)

    @method_decorator(cache_page(300))
    @action(detail=False, methods=["GET"])
    def get_visitas(self, request):
        qs_registros = (
            RegistroVisitas.objects.all()
            .order_by("visita__id")
            .distinct("visita")
            .select_related("visita", "visita__fazenda")
        )
        serializer_registros = RegistroVisitasSerializer(qs_registros, many=True)

        qs_visitas = (
            Visitas.objects.all()
            .order_by("-id")
            .select_related("fazenda")
            .prefetch_related("projeto")
        )
        serializer_visitas = VisitasSerializer(qs_visitas, many=True)

        response = {
            "msg": "Consulta das Visitas realizada com sucesso!!",
            "data_registros": serializer_registros.data,
            "data_visitas": serializer_visitas.data,
        }
        return Response(response, status=status.HTTP_200_OK)


class RegistroVisitasApi(viewsets.ModelViewSet):
    queryset = RegistroVisitas.objects.all()
    serializer_class = RegistroVisitasSerializer
    authentication_classes = (CachedTokenAuthentication,)
    permission_classes = (IsAuthenticated,)

    @action(detail=False, methods=["GET", "POST"])
    def get_registro_visita(self, request, pk=None):
        if request.method == "POST":
            id_filtered = None
            if request.data:
                print(request.data)
                id_filtered = request.data["idfilter"]
                print(id_filtered)
                qs = (
                    RegistroVisitas.objects.filter(visita_id=id_filtered).values(
                        "visita",
                        "image_title",
                        "obs",
                        "visita__fazenda__nome",
                        "visita__data",
                    )
                    # .select_related("visita", "visita__fazenda")
                )
                # qs = RegistroVisitas.objects.filter(
                #     visita_id=id_filtered
                # ).select_related("visita", "visita__fazenda")
                serialize = RegistroVisitasSerializer(qs, many=True)
                response = {
                    "msg": "Consulta da Visita e as informações Realizada com sucesso!!",
                    "data": qs,
                }
                return Response(response, status.HTTP_200_OK)
            else:
                response = {
                    "msg": "Não foi informado nenhuma visita para Filtro",
                    "data": [],
                }
            return Response(response, status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=["GET", "POST"])
    def get_registro_visita_url(self, request, pk=None):
        if request.method == "POST":
            id_filtered = None
            if request.data:
                print(request.data)
                id_filtered = request.data["idfilter"]
                print(id_filtered)
                qs = RegistroVisitas.objects.filter(
                    visita_id=id_filtered
                ).select_related("visita", "visita__fazenda")
                # qs = RegistroVisitas.objects.filter(
                #     visita_id=id_filtered
                # ).select_related("visita", "visita__fazenda")
                serialize = RegistroVisitasSerializer(qs, many=True)
                response = {
                    "msg": "Consulta da Visita e as informações Realizada com sucesso!!",
                    "data": serialize.data,
                }
                return Response(response, status.HTTP_200_OK)
            else:
                response = {
                    "msg": "Não foi informado nenhuma visita para Filtro",
                    "data": [],
                }
            return Response(response, status.HTTP_400_BAD_REQUEST)


class PlantioDetailResumoApi(viewsets.ModelViewSet):
    queryset = PlantioDetail.objects.all()
    authentication_classes = (CachedTokenAuthentication,)
    permission_classes = (IsAuthenticated,)

    @action(detail=False, methods=["GET"])
    def get_colheita_resumo(self, request):
        try:
            safra_filter = None
            cicle_filter = None
            try:
                print(request)
                safra_filter = request.data["safra"]
                cicle_filter = request.data["ciclo"]
                print('safra e ciclo passadas pela URL:')
                print(safra_filter, cicle_filter)
            except Exception as e:
                print(e)
            if safra_filter == None or cicle_filter == None:
                print("Sem Safra e/ou ciclo informados")
                safracicle_filter = CicloAtual.objects.filter(nome="Colheita")[0]
                safra_filter = safracicle_filter.safra.safra
                cicle_filter = safracicle_filter.ciclo.ciclo
            metrics = {
                "area_total": Sum("area_colheita"),
                "area_finalizada": Case(
                    When(
                        finalizado_colheita=True, then=Coalesce(Sum("area_colheita"), 0)
                    ),
                    When(
                        finalizado_colheita=False, then=Coalesce(Sum("area_parcial"), 0)
                    ),
                    default=Value(0),
                    output_field=DecimalField(),
                    # ),
                    # "area_parcial": Case(
                    #     When(finalizado_colheita=False, then=Coalesce(Sum("area_parcial"), 0)),
                    #     default=Value(0),
                    #     output_field=DecimalField(),
                ),
            }
            query_data = (
                PlantioDetail.objects.filter(
                    safra__safra=safra_filter,
                    ciclo__ciclo=cicle_filter,
                    finalizado_plantio=True,
                    plantio_descontinuado=False,
                )
                .filter(~Q(variedade__cultura__cultura="Milheto"))
                .values(
                    "talhao__fazenda__nome",
                    "variedade__cultura__cultura",
                    "variedade__variedade",
                )
                .annotate(**metrics)
                .order_by("talhao__fazenda__nome")
            )
            cargas = get_cargas_model(safra_filter, cicle_filter, Colheita)
            new_dict = []
            for i in query_data:
                filtered_dict = filter(
                    lambda obj: obj[1]["talhao__fazenda__nome"]
                    == i["talhao__fazenda__nome"]
                    and obj[1]["variedade__cultura__cultura"]
                    == i["variedade__cultura__cultura"]
                    and obj[1]["variedade__variedade"] == i["variedade__variedade"],
                    enumerate(new_dict),
                )
                if len(list(filtered_dict)) > 0:
                    filtered_dict = list(
                        filter(
                            lambda obj: obj[1]["talhao__fazenda__nome"]
                            == i["talhao__fazenda__nome"]
                            and obj[1]["variedade__cultura__cultura"]
                            == i["variedade__cultura__cultura"]
                            and obj[1]["variedade__variedade"]
                            == i["variedade__variedade"],
                            enumerate(new_dict),
                        )
                    )
                    index_find = filtered_dict[0][0]
                    area_total = new_dict[index_find]["area_total"] + i["area_total"]
                    area_finalizada = (
                        new_dict[index_find]["area_finalizada"] + i["area_finalizada"]
                    )
                    new_dict[index_find].update(
                        {"area_total": area_total, "area_finalizada": area_finalizada}
                    )
                else:
                    new_dict.append(i)

            for carga in cargas:
                filtered_dict = list(
                    filter(
                        lambda obj: obj[1]["talhao__fazenda__nome"]
                        == carga["plantio__talhao__fazenda__nome"]
                        and obj[1]["variedade__cultura__cultura"]
                        == carga["plantio__variedade__cultura__cultura"]
                        and obj[1]["variedade__variedade"]
                        == carga["plantio__variedade__variedade"],
                        enumerate(new_dict),
                    )
                )
                index_find = filtered_dict[0][0]
                peso_total = carga["peso_scs"]
                new_dict[index_find].update({"peso_kg": peso_total})

            response = {"msg": "Consulta realizada com sucesso!!", "data": new_dict}
            return Response(response, status=status.HTTP_200_OK)
        except Exception as e:
            response = {"msg": f"Ocorreu um Erro: {e}"}
            return Response(response, status.HTTP_400_BAD_REQUEST)


def format_input_numbers(input_list):
    def format_number(value):
        # rounded_value = str(round(value, 2)).replace('.', ',')
        rounded_value = round(value, 2)
        return rounded_value
    return [{**x, "quantidade": format_number(x['quantidade'])} for x in input_list]

def format_input_numbers_for_geral(input_list):
    def format_number(value):
        # rounded_value = str(round(value, 2)).replace('.', ',')
        rounded_value = round(value, 2)
        return rounded_value
    return [{**x, "totalQuantityOpen": format_number(x['totalQuantityOpen'])} for x in input_list]

def formart_ap_list(input_list):
    formated_list = [ x.split('|')[0].strip().replace('AP', 'AP ') for x in input_list]
    return formated_list

class StViewSet(viewsets.ModelViewSet):
    queryset = StProtheusIntegration.objects.all()
    serializer_class = StProtheusIntegrationSerializer
    authentication_classes = (CachedTokenAuthentication,)
    permission_classes = (IsAuthenticated,)

    # emails_list_by_farm = [
    #     {
    #         "projetos": ["Fazenda Benção de Deus"],
    #         "emails_abertura_st": [
    #             "matheus.silva@diamanteagricola.com.br",
    #             "gisely.alencar@diamanteagricola.com.br",
    #             "juliana.silva@diamanteagricola.com.br"
    #         ],
    #     },
    #     {
    #         "projetos": ["Fazenda Cacique", "Fazenda Campo Guapo", "Fazenda Safira"],
    #         "emails_abertura_st": [
    #             "Willian.junior@diamanteagricola.com.br",
    #             "joao.neto@diamanteagricola.com.br"
    #             ],
    #     },
    #     {
    #         "projetos": [
    #             "Fazenda Capivara",
    #             "Fazenda Cervo",
    #             "Fazenda Jacaré",
    #             "Fazenda Tucano",
    #             "Fazenda Tuiuiu",
    #         ],
    #         "emails_abertura_st": [
    #             "lara.rodrigues@diamanteagricola.com.br",
    #             "jordana.souza@diamanteagricola.com.br"
    #         ],
    #     },
    #     {
    #         "projetos": [
    #             "Fazenda Lago Verde",
    #             "Fazenda Fazendinha",
    #             "Fazenda Santa Maria",
    #         ],
    #         "emails_abertura_st": [
    #             "marcelo.pata@diamanteagricola.com.br",
    #             "juliana.silva@diamanteagricola.com.br",
    #             "gisely.alencar@diamanteagricola.com.br",
    #         ],
    #     },
    # ]

    # def find_emails_by_farm(self, farm, emails_list_by_farm):
    #     for entry in emails_list_by_farm:
    #         if farm in entry["projetos"]:
    #             return entry["emails_abertura_st"]
    #     return None  # Return None if the farm is not found
    
    
    @action(detail=False, methods=["get"], url_path="project-config")
    def project_config(self, request):
        from .pre_st_config import project_catalog, project_config
        return Response([project_config(project) for project in project_catalog()])

    @action(detail=False, methods=["get"], url_path="open-requirements")
    def open_requirements(self, request):
        from .pre_st_config import project_catalog, resolve_request_route, current_requirements
        catalog = project_catalog()
        try:
            _, route = resolve_request_route(catalog, request.query_params.getlist("projeto"))
            return Response(current_requirements(catalog, route))
        except ValueError as exc:
            return Response({"msg": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception:
            logger.exception("Erro ao consultar necessidade geral da Pré-ST")
            return Response({"msg": "Não foi possível consultar as aplicações em aberto."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    @action(detail=True, methods=["patch"], url_path="pre-st-image")
    def pre_st_image(self, request, pk=None):
        st = self.get_object()
        serializer = self.get_serializer(data={
            "pre_st_image_url": request.data.get("pre_st_image_url"),
        })
        serializer.is_valid(raise_exception=True)
        st.pre_st_image_url = serializer.validated_data["pre_st_image_url"]
        st.save(update_fields=["pre_st_image_url", "modificado"])
        return Response({"pre_st_image_url": st.pre_st_image_url})

    @action(detail=False, methods=["GET", "POST"])
    def open_st_by_protheus(self, request, pk=None):

        # Define if should open pre st
        generate_pre_st = True

        # Define if should send email
        if generate_pre_st:
            should_send_email = False
        else:
            should_send_email = True

        list_emails = []
        if request.user.is_authenticated:
            req_data = None
            try:
                # get data from request
                req_data = request.data['dados_st']
                # string = response.read().decode('utf-8')
                req_data = json.loads(req_data)
            except Exception as e:
                print('erro ao pegar os dados', e)
                response = {
                    "msg": f"Erro ao Pegar os dados",
                    "error": f"Error ao pegar os dados vindos do farm, Erro: {e}"  # General error message
                }
                return Response(response, status=status.HTTP_208_ALREADY_REPORTED)
            # The browser is not authoritative for either destination or consolidated stock.
            from .pre_st_config import project_catalog, resolve_request_route, current_requirements, pre_st_email_recipients, number, normalize
            if not isinstance(req_data, dict):
                return Response({"msg": "Dados da Pré-ST inválidos."}, status=status.HTTP_400_BAD_REQUEST)
            try:
                catalog = project_catalog()
                mode, route = resolve_request_route(catalog, req_data.get("Projeto"))
                requested_mode = request.data.get("request_mode", "protheus")
                if requested_mode != mode:
                    raise ValueError("O modo da solicitação não corresponde à configuração atual dos projetos. Atualize a página.")
                generate_pre_st = mode == "protheus"
                req_data.pop("request_mode", None)
                req_data["fazendaDestino"] = route[1] if generate_pre_st else ""
                req_data["armazemDestino"] = route[2] if generate_pre_st else ""
                req_data["produtosGeral"] = current_requirements(catalog, route)
                if not req_data.get("Ap") or not req_data.get("produtos"):
                    raise ValueError("Selecione as aplicações e os insumos da Pré-ST.")
                if not generate_pre_st:
                    aps = req_data["Ap"]
                    products = req_data["produtos"]
                    if not isinstance(aps, list) or any(not isinstance(a, str) or not a.strip() for a in aps):
                        raise ValueError("Aplicações inválidas.")
                    if not isinstance(products, list) or any(
                        not isinstance(p, dict) or not str(p.get("insumo") or "").strip()
                        or p.get("inputId") is None or normalize(p.get("inputType")) == "operacao"
                        or number(p.get("quantidade")) <= 0 for p in products
                    ):
                        raise ValueError("Informe insumos válidos e quantidades positivas.")
            except ValueError as exc:
                return Response({"msg": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
            except Exception:
                logger.exception("Erro ao calcular necessidade geral antes da Pré-ST")
                return Response({"msg": "Não foi possível calcular os insumos em aberto. Nenhuma Pré-ST foi enviada."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
            image_serializer = self.get_serializer(data={
                "pre_st_image_url": request.data.get("pre_st_image_url", ""),
            })
            image_serializer.is_valid(raise_exception=True)
            pre_st_image_url = image_serializer.validated_data["pre_st_image_url"]

            if not generate_pre_st:
                # Persist internal requests without calling Protheus.
                req_data["request_mode"] = "internal"
                req_data["produtos"] = [{**p, "quantidade": float(number(p["quantidade"]))} for p in req_data["produtos"]]
                now = timezone.now()
                minute_code = timezone.localtime(now).strftime("%Y%m%d%H%M")
                with transaction.atomic():
                    # Serialize internal numbering within the same minute on PostgreSQL.
                    # Keep the short code normally; only collisions need a PK suffix.
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [int(minute_code)])
                    duplicate = StProtheusIntegration.objects.filter(st_numero=minute_code).exists()
                    st = StProtheusIntegration.objects.create(
                        st_fazenda=req_data["Projeto"][0], app=req_data,
                        pre_st_image_url=pre_st_image_url,
                        integracao_ativa=False,
                        status_fluxo=StProtheusIntegration.STATUS_CONCLUIDA,
                        concluido_em=now,
                    )
                    st.st_numero = f"{minute_code}-{st.pk}" if duplicate else minute_code
                    st.save(update_fields=["st_numero", "modificado"])
                st_id = st.pk
                st_number_protheus = st.st_numero
                should_send_email = True
            else:
                st_id = None
                st_number_protheus = 0

            if req_data:
                # handle data and format properly
                projetos = req_data.get("Projeto")
                if projetos:
                    try:
                        list_emails = pre_st_email_recipients(catalog, projetos)
                    except Exception:
                        if generate_pre_st:
                            raise
                        logger.exception("Erro ao consultar destinatários da solicitação interna %s", st_number_protheus)
                        should_send_email = False
                    if not list_emails:
                        logger.warning("Nenhum destinatário ativo de Abertura St para os projetos %s", projetos)
                        if not generate_pre_st:
                            should_send_email = False
                print('\n')
                print('should sent to: ', list_emails)
                print('\n')
                datas = req_data.get("Data")

                if req_data.get("Ap"):
                    apps = formart_ap_list(req_data.get("Ap"))

                if req_data.get('produtos'):
                    produtos = format_input_numbers(req_data.get('produtos'))

                print('produtos: ', produtos)
                fazenda_destino = req_data.get('fazendaDestino')
                armazem_destino  = req_data.get('armazemDestino')
                observacao  = req_data.get('observacao')

                produtos_geral = req_data.get('produtosGeral')
                if produtos_geral:
                    produtos_geral = format_input_numbers_for_geral(produtos_geral)

                headers = {
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "Authorization": f'Basic {PROTHEUS_TOKEN}',
                    "Access-Control-Allow-Origin": "*",
                    "tenantId": "02,0201"
                }

                url = "https://api.diamanteagricola.com.br:8089/rest/apisolicitacao/new"
                payload = req_data

                try:
                    if generate_pre_st:
                        response_headers = requests.post(url, data=json.dumps(payload), headers=headers, verify=False)
                        print('response headers from protheus:', response_headers)
                        print('\n\n')
                        print('response:', response_headers.status_code, response_headers.text)
                        if response_headers.status_code == 201:
                            print('ST Aberta com sucesso!!!')
                            parsed_json = json.loads(response_headers.text)
                            number_opened = parsed_json["codigo_pre_st"]
                            st_number_protheus = int(number_opened)
                            should_send_email = True
                            
                            try:
                                st = StProtheusIntegration.objects.create(
                                    st_numero=st_number_protheus,
                                    st_fazenda=projetos[0],
                                    app=req_data,
                                    pre_st_image_url=pre_st_image_url,
                                )
                                st_id = st.pk
                            except DatabaseError:
                                logger.exception("Erro ao salvar a Pré-ST %s no Django", st_number_protheus)
                        else:
                            parsed_json = json.loads(response_headers.text)
                            response = {
                                "msg": f"Erro ao abrir a ST no Protheus - Code: {response_headers.status_code}",
                                "error": f"Error ao Abrir ST no Protheus, erro: {parsed_json['message']}"  # General error message
                            }
                            return Response(response, status=status.HTTP_208_ALREADY_REPORTED)
                except requests.RequestException as exc:
                    logger.exception("Erro ao enviar ST ao Protheus", str(exc))

                    return Response(
                        {
                            "msg": "Erro ao enviar a ST ao Protheus",
                            "error": str(exc),
                        },
                        status=status.HTTP_502_BAD_GATEWAY,
                    )

            try:
                # create context to send as response to frontend
                context = {
                    "fazendas": projetos,
                    "datas": datas,
                    "aplicacoes": apps,
                    "produtos": produtos,
                    'fazenda_destino': fazenda_destino,
                    'armazem_destino': armazem_destino,
                    'st_number': st_number_protheus,
                    'observacao': observacao,
                    'produtosGeral': produtos_geral,
                    'internal_request': not generate_pre_st,
                }

                # send email function and logic
                df = pd.DataFrame(produtos_geral, columns=["inputId", "inputName", "inputType", "totalQuantityOpen"])
                df_prest = pd.DataFrame(produtos)

                # Keep only the desired columns and rename them
                df = df[['inputName', 'totalQuantityOpen']].rename(columns={
                    'inputName': 'Produto',
                    'totalQuantityOpen': 'Quantidade'
                })

                # Merge df and df_prest on inputName (renamed to Produto)
                df_prest = df_prest.rename(columns={"insumo": "Produto"})
                df_combined = pd.merge(df_prest, df, on="Produto", how="left")

                # Fill NaN values in 'Quantidade' with 0 for non-matching rows
                title_column = f'Pre ST {st_number_protheus}' if generate_pre_st else f'Solicitação {st_number_protheus}'

                df_combined['quantidade'] = df_combined['quantidade'].fillna(0)
                df_combined['Estoque'] = ''
                df_combined = df_combined[['Produto', 'Quantidade', 'quantidade', 'Estoque']].rename(columns={
                    "quantidade": title_column,
                    'Quantidade': 'Necessidade Geral'
                })

                print("Columns in df_combined:", df_combined.columns)

                print(df)
                print('\n')
                print(df_combined)

                if should_send_email == True:

                    # Path to the pre-existing Excel file in your Django project
                    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                    file_path = os.path.join(BASE_DIR, "diamante/files", "Produtos.xlsx")

                    # Load the existing Excel file
                    workbook = load_workbook(file_path)
                    sheet_name = "Produtos"

                    # Load the target sheet or create it if it doesn't exist
                    if sheet_name in workbook.sheetnames:
                        sheet = workbook[sheet_name]
                    else:
                        sheet = workbook.create_sheet(sheet_name)
                    if len(projetos) > 1:
                        farms_names = " - ".join(name.split("Fazenda ")[-1] for name in projetos)
                    else:
                        farms_names = projetos[0].split('Fazenda ')[-1]
                    sheet.cell(row=1, column=1, value=farms_names)
                    sheet.cell(row=2, column=1, value="Produto")
                    sheet.cell(row=2, column=2, value="Necessidade Geral")
                    sheet.cell(row=2, column=3, value=title_column)
                    sheet.cell(row=2, column=4, value="Estoque")
                    # Write DataFrame to the sheet (starting from row 2 to keep headers)
                    for i, row in df_combined.iterrows():
                        sheet.cell(row=i+1 + 2, column=1, value=row["Produto"])
                        # Write "Necessidade Geral" column as a number with thousand separator
                        necessidade_cell = sheet.cell(row=i+1 + 2, column=2, value=row["Necessidade Geral"])
                        necessidade_cell.number_format = numbers.FORMAT_NUMBER_COMMA_SEPARATED1

                        # Write dynamic title column as a number with thousand separator
                        dynamic_column_cell = sheet.cell(row=i+1 + 2, column=3, value=row[title_column])
                        dynamic_column_cell.number_format = numbers.FORMAT_NUMBER_COMMA_SEPARATED1

                        sheet.cell(row=i + 1 + 2, column=4, value=row["Estoque"])

                    sheet_name2 = "Produtos Geral"
                    if sheet_name2 not in workbook.sheetnames:
                        sheet2 = workbook.create_sheet(sheet_name2)
                    else:
                        sheet2 = workbook[sheet_name2]

                    # Write the second DataFrame to the new tab
                    for i, row in df.iterrows():
                        sheet2.cell(row=i + 2, column=1, value=row["Produto"])
                        # Write the "Quantidade" column as a number with thousand separator
                        quantity_cell = sheet2.cell(row=i + 2, column=2, value=row["Quantidade"])
                        quantity_cell.number_format = numbers.FORMAT_NUMBER_COMMA_SEPARATED1

                    # Save the updated workbook to memory
                    excel_file = BytesIO()
                    workbook.save(excel_file)
                    excel_file.seek(0)

                    subject = f"Pré ST Aberta: {st_number_protheus}" if generate_pre_st else f"Solicitação interna de insumos: {st_number_protheus}"
                    from_email = 'patamarcelo@gmail.com'

                    if generate_pre_st:
                        cc_list = [
                            "marcelo.pata@diamanteagricola.com.br",
                        ]
                    else:
                        cc_list = []  # Internal requests notify only configured project recipients.

                    template_name = "email/st_open.html"
                    convert_to_html_content =  render_to_string(
                        template_name=template_name, context=context
                    )

                    # plain_message = strip_tags(convert_to_html_content)

                    # email = EmailMultiAlternatives(
                    #     subject=subject,
                    #     body=convert_to_html_content,  # Set plain text version
                    #     from_email=from_email,
                    #     to=list_emails,
                    #     cc=cc_list or [],  # Add CC list (default to empty if not provided)
                    # )

                    # email.attach_alternative(convert_to_html_content, "text/html")  # Add HTML alternative
                    current_date = datetime.datetime.now().strftime("%d-%m-%Y")

                    # # Attach the Excel file
                    # email.attach(
                    #     f"produtos_geral-{current_date}_{title_column}.xlsx",
                    #     excel_file.read(),
                    #     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    # )

                    # # Attach HTML file
                    # email.attach(
                    #     f"resumo_solicitacao-{current_date}.html",
                    #     convert_to_html_content,
                    #     "text/html"  # MIME type for HTML
                    # )

                    # result = email.send()
                    # check_here = 'Sim' if result > 0 else 'Não'
                    # print('Email foi enviado: ', check_here)
                    
                    
                    
                    # ------------------------ nova formula de email ------------------------ #
                    # Monta a lista de anexos
                    attachments = [
                        (f"produtos_geral-{current_date}_{title_column}.xlsx",
                        excel_file.read(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                        (f"resumo_solicitacao-{current_date}.html",
                        convert_to_html_content.encode('utf-8'),
                        "text/html")
                    ]

                    # Envia usando Gmail API
                    result = send_mail_gmail_api(
                        subject=subject,
                        body_html=convert_to_html_content,
                        from_email=from_email,
                        to_emails=list_emails,
                        cc_emails=cc_list or [],
                        attachments=attachments
                    )

                    check_here = 'Sim' if result.get('id') else 'Não'
                    print("E-mail enviado?", check_here)
                    
                    

                else:
                    print('Email não enviado, devido as configurações')
                    check_here = 'Não'
            except Exception as e:
                if not st_number_protheus:
                    return Response(
                        {"msg": "Erro ao enviar o E-mail", "error": str(e)},
                        status=status.HTTP_208_ALREADY_REPORTED,
                    )
                logger.exception("Erro ao enviar o e-mail da Pré-ST %s", st_number_protheus)
                check_here = 'Não'

            response = {
                'msg': 'St Aberta com Successo' if generate_pre_st else 'Solicitação interna registrada com sucesso.',
                'st_number': st_number_protheus,
                'st_id': st_id,
                'sent_by_email': check_here,
                'request_mode': 'protheus' if generate_pre_st else 'internal',
                'dados_recebidos': req_data
            }
            return Response(response, status=status.HTTP_201_CREATED)
        else:
            response = {"message": "Você precisa estar logado!!!"}
            return Response(response, status=status.HTTP_400_BAD_REQUEST)


class ColheitaPlantioExtratoAreaViewSet(viewsets.ModelViewSet):
    queryset = ColheitaPlantioExtratoArea.objects.all()
    serializer_class = StProtheusIntegrationSerializer
    authentication_classes = (CachedTokenAuthentication,)
    permission_classes = (IsAuthenticated,)
    
    
    @action(detail=False, methods=["GET", "POST"])
    def update_colheita_area_from_farmbox(self, request, pk=None):
        if request.user.is_authenticated:
            req_data = None

            try:
                req_data = request.data
            except Exception as e:
                print("erro ao pegar os dados", e)

            if not req_data:
                return Response(
                    {"message": "Nenhum dado recebido."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            list_of_ids = [
                x["plantioId"]
                for x in req_data
                if x.get("plantioId")
            ]

            filtered_query = Plantio.objects.filter(
                id_farmbox__in=list_of_ids
            )

            plantios_by_farmbox_id = {
                plantio.id_farmbox: plantio
                for plantio in filtered_query
            }

            # Ordena cronologicamente para processar os apontamentos
            # na sequência correta.
            req_data_sorted = sorted(
                req_data,
                key=lambda x: (
                    x.get("Data Aplicacao") or "",
                    x.get("Hora Aplicacao") or "",
                    x.get("plantioId") or 0,
                )
            )

            salvos = 0
            atualizados = 0
            corrigidos_por_excesso = 0
            ignorados_por_regra_7_dias = 0
            ignorados_sem_saldo = 0
            ignorados_area_zero = 0
            ignorados_duplicados_payload = 0
            erros = 0

            # ---------------------------------------------------------
            # Cache da soma REAL dos extratos existentes por plantio.
            #
            # Não usamos Plantio.area_parcial como fonte da verdade.
            # A fonte da verdade é ColheitaPlantioExtratoArea.
            # ---------------------------------------------------------
            soma_extratos_por_plantio = {}

            for plantio in filtered_query:
                soma_salva = (
                    ColheitaPlantioExtratoArea.objects
                    .filter(plantio=plantio)
                    .aggregate(
                        total=Sum("area_colhida")
                    )["total"]
                    or Decimal("0")
                )

                soma_extratos_por_plantio[plantio.id] = soma_salva

            # ---------------------------------------------------------
            # Evita processar duas vezes o MESMO apontamento dentro
            # do próprio payload recebido.
            #
            # A chave considerada é:
            # plantio + data + hora
            #
            # Essa é a mesma regra usada no banco para localizar
            # extrato existente.
            # ---------------------------------------------------------
            apontamentos_processados = set()

            for i in req_data_sorted:
                try:
                    check_this = is_older_than_7_days(i["editado"])

                    projeto = str(
                        i.get("Projeto", "")
                    ).strip().lower()

                    is_lago_verde = (
                        projeto == "fazenda lago verde"
                    )

                    if not check_this and not is_lago_verde:
                        ignorados_por_regra_7_dias += 1

                        print(
                            "[IGNORADO REGRA 7 DIAS]",
                            i
                        )

                        continue

                    if not check_this and is_lago_verde:
                        print(
                            "[LIBERADO EXCEÇÃO LAGO VERDE]",
                            i
                        )

                    print("check here:", i)

                    plantio_id_to_save = i["plantioId"]

                    plantio_to_save = (
                        plantios_by_farmbox_id.get(
                            plantio_id_to_save
                        )
                    )

                    if not plantio_to_save:
                        raise ValueError(
                            f"Plantio with "
                            f"id_farmbox={plantio_id_to_save} "
                            f"not found"
                        )

                    area_to_save = Decimal(
                        str(
                            i["Area Aplicada"]
                        ).replace(",", ".")
                    )

                    data_to_save = i["Data Aplicacao"]

                    hour_to_save, minute_to_save = map(
                        int,
                        i["Hora Aplicacao"].split(":")
                    )

                    hora_to_save = dateTime(
                        hour_to_save,
                        minute_to_save
                    )

                    total_aplicado_to_save = Decimal(
                        str(
                            i["Total Aplicado"]
                        ).replace(",", ".")
                    )

                    area_colheita = (
                        plantio_to_save.area_colheita
                        or Decimal("0")
                    )

                    # -------------------------------------------------
                    # Proteção contra duplicidade dentro do MESMO
                    # payload recebido.
                    # -------------------------------------------------
                    chave_apontamento = (
                        plantio_to_save.id,
                        str(data_to_save),
                        hora_to_save,
                    )

                    if chave_apontamento in apontamentos_processados:
                        ignorados_duplicados_payload += 1

                        print(
                            f"[IGNORADO DUPLICADO PAYLOAD] "
                            f"Plantio {plantio_to_save.id} / "
                            f"Farmbox {plantio_id_to_save}: "
                            f"data={data_to_save}, "
                            f"hora={hora_to_save}"
                        )

                        continue

                    apontamentos_processados.add(
                        chave_apontamento
                    )

                    # -------------------------------------------------
                    # Não salva extrato zerado vindo do Farmbox.
                    # -------------------------------------------------
                    if area_to_save <= Decimal("0"):
                        ignorados_area_zero += 1

                        area_parcial_final = min(
                            total_aplicado_to_save,
                            area_colheita
                        )

                        plantio_to_save.area_parcial = (
                            area_parcial_final
                        )

                        plantio_to_save.save(
                            update_fields=[
                                "area_parcial"
                            ]
                        )

                        print(
                            f"[IGNORADO AREA ZERO] "
                            f"Plantio "
                            f"{plantio_to_save.id} / "
                            f"Farmbox "
                            f"{plantio_id_to_save}: "
                            f"area_to_save="
                            f"{area_to_save}"
                        )

                        continue

                    # -------------------------------------------------
                    # Soma atual dos extratos do plantio.
                    # -------------------------------------------------
                    soma_extratos_atual = (
                        soma_extratos_por_plantio.get(
                            plantio_to_save.id,
                            Decimal("0")
                        )
                    )

                    # -------------------------------------------------
                    # MUITO IMPORTANTE:
                    #
                    # Descobre ANTES do cálculo se o apontamento
                    # já existe.
                    #
                    # A regra de não duplicidade continua:
                    #
                    # plantio + data + hora
                    #
                    # Se existir:
                    #     atualiza.
                    #
                    # Se não existir:
                    #     cria.
                    # -------------------------------------------------
                    extrato_existente = (
                        ColheitaPlantioExtratoArea.objects
                        .filter(
                            plantio=plantio_to_save,
                            data_colheita=data_to_save,
                            time=hora_to_save,
                        )
                        .first()
                    )

                    area_antiga = Decimal("0")

                    if extrato_existente:
                        area_antiga = (
                            extrato_existente.area_colhida
                            or Decimal("0")
                        )

                    # -------------------------------------------------
                    # CORREÇÃO PRINCIPAL
                    #
                    # A soma atual contém o próprio extrato quando
                    # estamos atualizando um apontamento existente.
                    #
                    # Portanto precisamos removê-lo antes de calcular
                    # o saldo disponível.
                    # -------------------------------------------------
                    soma_outros_extratos = (
                        soma_extratos_atual
                        - area_antiga
                    )

                    if soma_outros_extratos < Decimal("0"):
                        soma_outros_extratos = Decimal("0")

                    saldo_disponivel = (
                        area_colheita
                        - soma_outros_extratos
                    )

                    # -------------------------------------------------
                    # Se OUTROS extratos já preencheram toda a área,
                    # não existe espaço para este apontamento.
                    #
                    # Atenção:
                    # aqui não estamos considerando o próprio extrato
                    # existente, porque ele já foi removido acima.
                    # -------------------------------------------------
                    if saldo_disponivel <= Decimal("0"):
                        ignorados_sem_saldo += 1

                        soma_final_atual = min(
                            soma_extratos_atual,
                            area_colheita
                        )

                        plantio_to_save.area_parcial = (
                            soma_final_atual
                        )

                        plantio_to_save.save(
                            update_fields=[
                                "area_parcial"
                            ]
                        )

                        print(
                            f"[IGNORADO SEM SALDO] "
                            f"Plantio "
                            f"{plantio_to_save.id} / "
                            f"Farmbox "
                            f"{plantio_id_to_save}: "
                            f"soma_extratos_atual="
                            f"{soma_extratos_atual}, "
                            f"area_antiga="
                            f"{area_antiga}, "
                            f"soma_outros_extratos="
                            f"{soma_outros_extratos}, "
                            f"area_colheita="
                            f"{area_colheita}. "
                            f"Nenhum saldo disponível "
                            f"para este apontamento."
                        )

                        continue

                    # -------------------------------------------------
                    # REGRA PRINCIPAL CORRIGIDA
                    #
                    # Por padrão salva exatamente o valor apontado
                    # pelo Farmbox.
                    # -------------------------------------------------
                    area_colhida_extrato = area_to_save

                    # -------------------------------------------------
                    # Só limita se:
                    #
                    # soma dos OUTROS extratos
                    # +
                    # apontamento atual
                    #
                    # ultrapassar a área total do plantio.
                    # -------------------------------------------------
                    if area_to_save > saldo_disponivel:
                        area_colhida_extrato = (
                            saldo_disponivel
                        )

                        corrigidos_por_excesso += 1

                        print(
                            f"[CORREÇÃO EXCESSO] "
                            f"Plantio "
                            f"{plantio_to_save.id} / "
                            f"Farmbox "
                            f"{plantio_id_to_save}: "
                            f"Total Aplicado="
                            f"{total_aplicado_to_save}, "
                            f"Area Aplicada="
                            f"{area_to_save}, "
                            f"area_colheita="
                            f"{area_colheita}, "
                            f"soma_extratos_atual="
                            f"{soma_extratos_atual}, "
                            f"area_antiga="
                            f"{area_antiga}, "
                            f"soma_outros_extratos="
                            f"{soma_outros_extratos}, "
                            f"saldo_disponivel="
                            f"{saldo_disponivel}, "
                            f"area_colhida_extrato="
                            f"{area_colhida_extrato}"
                        )

                    # -------------------------------------------------
                    # Segurança extra.
                    # -------------------------------------------------
                    if area_colhida_extrato <= Decimal("0"):
                        ignorados_sem_saldo += 1

                        print(
                            f"[IGNORADO EXTRATO ZERO] "
                            f"Plantio "
                            f"{plantio_to_save.id} / "
                            f"Farmbox "
                            f"{plantio_id_to_save}: "
                            f"area_colhida_extrato="
                            f"{area_colhida_extrato}"
                        )

                        continue

                    # -------------------------------------------------
                    # Salva/atualiza de forma atômica.
                    # -------------------------------------------------
                    with transaction.atomic():

                        if extrato_existente:
                            # -----------------------------------------
                            # JÁ EXISTE:
                            # atualiza o MESMO extrato.
                            #
                            # Não cria duplicado.
                            # -----------------------------------------
                            extrato_existente.area_colhida = (
                                area_colhida_extrato
                            )

                            extrato_existente.save(
                                update_fields=[
                                    "area_colhida"
                                ]
                            )

                            new_colheita = (
                                extrato_existente
                            )

                            created = False

                        else:
                            # -----------------------------------------
                            # NÃO EXISTE:
                            # cria novo extrato.
                            # -----------------------------------------
                            new_colheita = (
                                ColheitaPlantioExtratoArea
                                .objects
                                .create(
                                    plantio=plantio_to_save,
                                    area_colhida=(
                                        area_colhida_extrato
                                    ),
                                    data_colheita=(
                                        data_to_save
                                    ),
                                    time=hora_to_save,
                                )
                            )

                            created = True

                        # -------------------------------------------------
                        # Como soma_outros_extratos já removeu a área
                        # antiga do registro atual, basta adicionar
                        # a nova área.
                        # -------------------------------------------------
                        soma_final_extratos = (
                            soma_outros_extratos
                            + area_colhida_extrato
                        )

                        soma_extratos_por_plantio[
                            plantio_to_save.id
                        ] = soma_final_extratos

                        # -------------------------------------------------
                        # area_parcial acompanha a soma REAL dos extratos.
                        # Nunca ultrapassa area_colheita.
                        # -------------------------------------------------
                        plantio_to_save.area_parcial = min(
                            soma_final_extratos,
                            area_colheita
                        )

                        plantio_to_save.save(
                            update_fields=[
                                "area_parcial"
                            ]
                        )

                    if created:
                        salvos += 1

                        print(
                            f"{Fore.GREEN}"
                            f"Colheita Salva com sucesso!!"
                            f"{Style.RESET_ALL}"
                        )

                    else:
                        atualizados += 1

                        print(
                            f"{Fore.GREEN}"
                            f"Colheita Atualizada com sucesso!!"
                            f"{Style.RESET_ALL}"
                        )

                    print(new_colheita)

                    print(
                        f"[RESUMO EXTRATO] "
                        f"Plantio={plantio_to_save.id}, "
                        f"Farmbox={plantio_id_to_save}, "
                        f"Area Aplicada={area_to_save}, "
                        f"Area Salva={area_colhida_extrato}, "
                        f"Area Antiga={area_antiga}, "
                        f"Soma Outros={soma_outros_extratos}, "
                        f"Soma Final={soma_final_extratos}, "
                        f"Area Colheita={area_colheita}, "
                        f"created={created}"
                    )

                    print("\n")

                except Exception as e:
                    erros += 1

                    print(
                        f"{Fore.LIGHTYELLOW_EX}"
                        f"Problema em Salvar o Plantio: "
                        f"{i} \n"
                        f"{Fore.LIGHTRED_EX}"
                        f"Error: {e} "
                        f"{Style.RESET_ALL}"
                    )

            response = {
                "msg": "Colheita Atualizada com sucesso!!",
                "total_recebido": len(req_data),
                "salvos": salvos,
                "atualizados": atualizados,
                "corrigidos_por_excesso_area_colheita": (
                    corrigidos_por_excesso
                ),
                "ignorados_por_regra_7_dias": (
                    ignorados_por_regra_7_dias
                ),
                "ignorados_sem_saldo": (
                    ignorados_sem_saldo
                ),
                "ignorados_area_zero": (
                    ignorados_area_zero
                ),
                "ignorados_duplicados_payload": (
                    ignorados_duplicados_payload
                ),
                "erros": erros,
            }

            return Response(
                response,
                status=status.HTTP_201_CREATED
            )

        else:
            response = {
                "message": "Você precisa estar logado!!!"
            }

            return Response(
                response,
                status=status.HTTP_400_BAD_REQUEST
            )
class BackgroundTaskStatusViewSet(viewsets.ModelViewSet):
    queryset = BackgroundTaskStatus.objects.all()
    serializer_class = BackgroundTaskStatusSerializer
    authentication_classes = (CachedTokenAuthentication,)
    permission_classes = (IsAuthenticated,)
    lookup_field = "task_id"  # ✅ Adicionado

    
    # @action(detail=True, methods=["GET"])
    @action(detail=True, methods=["GET"])
    def task_status(self, request, task_id=None):
        task = self.get_object()  # usa lookup_field automaticamente
        return Response({
            "status": task.status,
            "name": task.task_name,
            "result": task.result,
            "started_at": task.started_at,
            "ended_at": task.ended_at
        })
    
    @action(detail=False, methods=["GET"])
    def enviar_email_teste(self, request):
        try:
            send_mail(
                subject="Teste de envio Django",
                message="Se você recebeu este e-mail, o SMTP está funcionando 🎉",
                from_email=settings.EMAIL_HOST_USER,
                recipient_list=["matheus.carvalho@diamanteagricola.com.br"],  # coloque aqui o destino
                fail_silently=False,
            )
            return Response(
                {"msg": "E-mail enviado com sucesso 🎉"},
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                {"msg": "Falha ao enviar e-mail", "erro": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
    
    @action(detail=False, methods=["GET"])
    def finalizar_parcelas_encerradas(self, request):
        try:
            # roda em background para não travar a resposta
            Thread(target=finalizar_parcelas_encerradas).start()
            return Response(
                {"msg": "Parcelas serão processadas em background 🎉"},
                status=status.HTTP_200_OK
            )
        except Exception as e:
            return Response(
                {"msg": "Falha ao enviar e-mail", "erro": str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

@api_view(["GET"])
def task_status_view(request, task_id):
    print("🔍 Buscando status da task:", task_id)
    try:
        task = BackgroundTaskStatus.objects.get(task_id=task_id)
        return Response({
            "status": task.status,
            "name": task.task_name,
            "result": task.result,
            "started_at": task.started_at,
            "ended_at": task.ended_at
        })
    except BackgroundTaskStatus.DoesNotExist:
        return Response({"error": "Task não encontrada"}, status=status.HTTP_404_NOT_FOUND)



class FarmPolygonViewSet(viewsets.ModelViewSet):
    serializer_class = FarmPolygonSerializer
    authentication_classes = (CachedTokenAuthentication,)
    permission_classes = (IsAuthenticated,)

    def get_queryset(self):
        user = self.request.user
        return FarmPolygon.objects.filter(created_by=user).order_by("-created_at")