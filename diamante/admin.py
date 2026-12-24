from __future__ import annotations

import codecs
import csv
import json
import logging
import re
import time
import uuid
from collections import defaultdict
import datetime as py_datetime
from datetime import date, time as dt_time, timedelta
from decimal import Decimal, DivisionByZero, InvalidOperation
from threading import Thread
from types import SimpleNamespace
from typing import Any
from uuid import UUID
from django.core.serializers.json import DjangoJSONEncoder
from django.contrib.admin.views.autocomplete import AutocompleteJsonView


import dropbox
import requests
from admin_confirm.admin import AdminConfirmMixin, confirm_action
from admin_extra_buttons.api import (
    ExtraButtonsMixin,
    button,
    confirm_action,
    link,
    view,
)
from admin_extra_buttons.utils import HttpResponseRedirectToReferrer
from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin import DateFieldListFilter
from django.contrib.admin import SimpleListFilter, helpers
from django.contrib.admin.helpers import ActionForm as AdminActionForm
from django.core import serializers
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage, default_storage
from django.db import connection, transaction, close_old_connections
from django.db import models
from django.db.models import (
    Q,
    Sum,
    F,
    Exists,
    CharField,
    Subquery,
    OuterRef,
    Case,
    When,
    DecimalField,
    Value,
    IntegerField,
)
from django.db.models.functions import Coalesce, Round
from django.db.models.query import QuerySet
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.http.request import HttpRequest
from django.shortcuts import render, redirect, get_object_or_404
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.formats import date_format, localize
from django.utils.html import escape, format_html
from django.utils.http import urlencode
from django.utils.safestring import mark_safe
from django.utils.timezone import is_naive, make_aware
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.csrf import csrf_exempt
from django.views.generic.detail import DetailView
from django.contrib.auth.mixins import LoginRequiredMixin
from django_json_widget.widgets import JSONEditorWidget
from rest_framework.authtoken.models import Token

from qualidade_project.settings import DEBUG
from usuario.models import CustomUsuario as User

from .models import (
    AgrofitProduto,
    Aplicacao,
    AppFarmboxIntegration,
    BackgroundTaskStatus,
    BuyProducts,
    Ciclo,
    CicloAtual,
    Colheita,
    ColheitaPlantioExtratoArea,
    CotacaoDolar,
    Cultura,
    Defensivo,
    Deposito,
    EmailAberturaST,
    Fazenda,
    HeaderPlanejamentoAgricola,
    Maquina,
    Operacao,
    PlannerPlantio,
    Plantio,
    PlantioDetail,
    PlantioDetailPlantio,
    PlantioExtratoArea,
    Programa,
    Projeto,
    RegistroVisitas,
    Safra,
    SeedConfig,
    SeedStock,
    SentSeeds,
    StProtheusIntegration,
    Talhao,
    TiposAtividadeEmails,
    Variedade,
    Visitas,
    AlertRule,
    FarmPolygon,
    AplicacaoPlantio,
    TIPO_CHOICES,
    FarmboxPlantioSyncState
)

from .forms import (
    AplicacoesProgramaInlineFormSet,
    BulkReplaceAplicacaoForm,
    PlantioExtratoAreaForm,
    ProgramaAdminForm,
    TalhaoAdminForm,
    UpdateDataPrevistaPlantioForm,
)

from .services.generate_kml import create_kml
from .utils import (
    admin_form_alter_programa_and_save,
    admin_form_remove_index,
    close_plantation_and_productivity,
    duplicate_existing_operations_program_and_applications,
    processar_programa_em_background,
    update_farmbox_data,
)
from .views_api import save_from_protheus_logic

logger = logging.getLogger(__name__)

from opscheckin.models import Manager

def parse_date_start(date_str):
    if not date_str:
        return None
    parsed = parse_date(date_str)
    if not parsed:
        return None
    dt = py_datetime.datetime.combine(parsed, dt_time.min)
    return make_aware(dt) if is_naive(dt) else dt


def parse_date_end(date_str):
    if not date_str:
        return None
    parsed = parse_date(date_str)
    if not parsed:
        return None
    dt = py_datetime.datetime.combine(parsed, dt_time.max)
    return make_aware(dt) if is_naive(dt) else dt

def build_created_filters(created_at_gte=None, created_at_lte=None, field_name="criados"):
    filters = Q()
    dt_gte = parse_date_start(created_at_gte)
    dt_lte = parse_date_end(created_at_lte)

    if dt_gte:
        filters &= Q(**{f"{field_name}__gte": dt_gte})
    if dt_lte:
        filters &= Q(**{f"{field_name}__lte": dt_lte})

    return filters


def build_date_filters(data_gte=None, data_lte=None, field_name="data_colheita"):
    filters = Q()

    if data_gte:
        filters &= Q(**{f"{field_name}__gte": data_gte})
    if data_lte:
        filters &= Q(**{f"{field_name}__lte": data_lte})

    return filters



main_path = (
    "http://127.0.0.1:8000"
    if DEBUG == True
    else "https://diamante-quality.up.railway.app"
)


def get_cargas_model(
    safra_filter,
    ciclo_filter,
    list_ids=None,
    created_at_gte=None,
    created_at_lte=None,
    data_gte=None,
    data_lte=None,
):
    list_ids = list_ids or []

    created_filters = build_created_filters(
        created_at_gte=created_at_gte,
        created_at_lte=created_at_lte,
        field_name="criados",
    )

    data_filters = build_date_filters(
        data_gte=data_gte,
        data_lte=data_lte,
        field_name="data_colheita",
    )

    cargas_qs = (
        Colheita.objects.values(
            "plantio__talhao__fazenda__nome",
            "plantio__variedade__cultura__cultura",
            "plantio__variedade__variedade",
        )
        .annotate(
            peso_kg=Sum(F("peso_liquido") * 60),
            peso_scs=Round(Sum("peso_scs_limpo_e_seco"), precision=2),
        )
        .order_by("plantio__talhao__fazenda__nome")
        .filter(~Q(plantio__variedade__cultura__cultura="Milheto"))
        .filter(
            plantio__safra__safra=safra_filter,
            plantio__ciclo__ciclo=ciclo_filter,
        )
        .filter(~Q(plantio__id_farmbox__in=list_ids))
        .filter(plantio__acompanhamento_medias=True)
    )

    if created_at_gte or created_at_lte:
        cargas_qs = cargas_qs.filter(created_filters)

    if data_gte or data_lte:
        cargas_qs = cargas_qs.filter(data_filters)

    return [x for x in cargas_qs]




# class MyAdminSite(admin.AdminSite):
#     site_header = "teste para site header"
#     site_title = "teste para site title"
#     index_title = "Welcome to Admin index_title"
    
#     def get_urls(self):
#         urls = super().get_urls()
#         return urls
    
# admin_site = MyAdminSite(name="myadmin")

@admin.register(PlantioDetail)
class PlantioDetailAdmin(admin.ModelAdmin):
    model = PlantioDetail
    change_list_template = "admin/custom_temp.html"

    cicle_filter = None
    safra_filter = None

    exclude_j = False

    if exclude_j:
        list_ids = [263066, 264740]
    else:
        list_ids = []

    CUSTOM_QUERY_PARAMS = (
        "ciclo",
        "safra",
        "created_at_gte",
        "created_at_lte",
        "data_gte",
        "data_lte",
    )

    def get_queryset(self, request):
        """
        Queryset principal da listagem do admin.

        Retorna somente Plantios ativos.
        Os filtros customizados de safra e ciclo são armazenados no request
        antes de serem removidos para o processamento padrão do Django Admin.
        """

        ciclo = getattr(
            request,
            "_plantio_ciclo_filter",
            request.GET.get("ciclo"),
        )

        safra = getattr(
            request,
            "_plantio_safra_filter",
            request.GET.get("safra"),
        )

        queryset = (
            super()
            .get_queryset(request)
            .filter(
                ativo=True,
            )
            .select_related(
                "talhao",
                "talhao__fazenda",
                "safra",
                "ciclo",
                "variedade",
                "variedade__cultura",
                "programa",
            )
        )

        if ciclo and safra:
            safra_normalizada = safra.replace("_", "/").strip()

            queryset = queryset.filter(
                ciclo__ciclo=ciclo,
                ciclo__ativo=True,
                safra__safra=safra_normalizada,
                safra__ativo=True,
            )

        return queryset.order_by("data_plantio")

    def changelist_view(self, request, extra_context=None):
        request.GET = request.GET.copy()

        # =========================================================
        # CAPTURA OS FILTROS CUSTOMIZADOS
        # =========================================================

        ciclo = request.GET.get("ciclo")
        safra = request.GET.get("safra")

        created_at_gte = request.GET.get("created_at_gte")
        created_at_lte = request.GET.get("created_at_lte")

        data_gte = request.GET.get("data_gte")
        data_lte = request.GET.get("data_lte")

        # Salva ciclo e safra no request para o get_queryset conseguir
        # utilizá-los mesmo após a limpeza do request.GET.
        request._plantio_ciclo_filter = ciclo
        request._plantio_safra_filter = safra

        # =========================================================
        # LIMPA PARÂMETROS QUE NÃO PERTENCEM AO DJANGO ADMIN
        # =========================================================

        clean_get = request.GET.copy()

        for param in self.CUSTOM_QUERY_PARAMS:
            clean_get.pop(param, None)

        request.GET = clean_get
        request.META["QUERY_STRING"] = clean_get.urlencode()

        response = super().changelist_view(
            request,
            extra_context=extra_context,
        )

        # Em redirects, erros ou outras respostas sem context_data,
        # não há resumo para processar.
        try:
            qs = response.context_data["cl"].queryset
        except (AttributeError, KeyError, TypeError):
            return response

        # =========================================================
        # DEFINE SAFRA E CICLO
        # =========================================================

        safra_ciclo_atual = (
            CicloAtual.objects
            .filter(
                nome="Colheita",
                ativo=True,
                safra__ativo=True,
                ciclo__ativo=True,
            )
            .select_related(
                "safra",
                "ciclo",
            )
            .first()
        )

        if ciclo and safra:
            safra_filter = safra.replace("_", "/").strip()
            cicle_filter = ciclo

        elif safra_ciclo_atual:
            safra_filter = safra_ciclo_atual.safra.safra
            cicle_filter = safra_ciclo_atual.ciclo.ciclo

        else:
            # Sem configuração de safra/ciclo atual, devolve a página
            # sem tentar executar as agregações.
            response.context_data["summary_2"] = json.dumps(
                [],
                cls=DjangoJSONEncoder,
            )

            response.context_data["colheita_2"] = json.dumps(
                [],
                cls=DjangoJSONEncoder,
            )

            response.context_data["created_at_gte"] = created_at_gte or ""
            response.context_data["created_at_lte"] = created_at_lte or ""
            response.context_data["data_gte"] = data_gte or ""
            response.context_data["data_lte"] = data_lte or ""

            return response

        # =========================================================
        # BASE DO PLANTIO
        #
        # A área total não recebe filtros de data de criação nem de
        # data de colheita. Ela representa o total da safra/ciclo.
        # =========================================================

        base_qs = (
            qs.filter(
                ativo=True,
                safra__ativo=True,
                safra__safra=safra_filter,
                ciclo__ativo=True,
                ciclo__ciclo=cicle_filter,
                finalizado_plantio=True,
                plantio_descontinuado=False,
                acompanhamento_medias=True,
                variedade__isnull=False,
                variedade__ativo=True,
                variedade__cultura__ativo=True,
            )
            .exclude(
                variedade__cultura__cultura__in=[
                    "Milheto",
                    "Algodão",
                ]
            )
        )

        if self.list_ids:
            base_qs = base_qs.exclude(
                id_farmbox__in=self.list_ids,
            )

        area_total_qs = (
            base_qs
            .values(
                "talhao__fazenda__nome",
                "variedade__cultura__cultura",
                "variedade__variedade",
            )
            .annotate(
                area_total=Coalesce(
                    Sum("area_colheita"),
                    Value(0),
                    output_field=DecimalField(),
                )
            )
            .order_by(
                "talhao__fazenda__nome",
                "variedade__cultura__cultura",
                "variedade__variedade",
            )
        )

        # =========================================================
        # ÁREA COLHIDA
        #
        # A área colhida é obtida dos extratos ativos.
        # Além do extrato ativo, o Plantio relacionado também precisa
        # estar ativo.
        # =========================================================

        colheita_extrato_qs = (
            ColheitaPlantioExtratoArea.objects
            .filter(
                ativo=True,

                plantio__ativo=True,

                plantio__safra__ativo=True,
                plantio__safra__safra=safra_filter,

                plantio__ciclo__ativo=True,
                plantio__ciclo__ciclo=cicle_filter,

                plantio__plantio_descontinuado=False,
                plantio__acompanhamento_medias=True,

                plantio__variedade__isnull=False,
                plantio__variedade__ativo=True,
                plantio__variedade__cultura__ativo=True,
            )
            .exclude(
                plantio__variedade__cultura__cultura__in=[
                    "Milheto",
                    "Algodão",
                ]
            )
        )

        if self.list_ids:
            colheita_extrato_qs = colheita_extrato_qs.exclude(
                plantio__id_farmbox__in=self.list_ids,
            )

        # =========================================================
        # FILTRO PELA DATA DE CRIAÇÃO DO EXTRATO
        # =========================================================

        if created_at_gte or created_at_lte:
            created_q = build_created_filters(
                created_at_gte=created_at_gte,
                created_at_lte=created_at_lte,
                field_name="criados",
            )

            colheita_extrato_qs = colheita_extrato_qs.filter(
                created_q
            )

        # =========================================================
        # FILTRO PELA DATA EFETIVA DA COLHEITA
        # =========================================================

        if data_gte or data_lte:
            data_q = build_date_filters(
                data_gte=data_gte,
                data_lte=data_lte,
                field_name="data_colheita",
            )

            colheita_extrato_qs = colheita_extrato_qs.filter(
                data_q
            )

        area_colhida_qs = (
            colheita_extrato_qs
            .values(
                "plantio__talhao__fazenda__nome",
                "plantio__variedade__cultura__cultura",
                "plantio__variedade__variedade",
            )
            .annotate(
                area_finalizada=Coalesce(
                    Sum("area_colhida"),
                    Value(0),
                    output_field=DecimalField(),
                )
            )
            .order_by(
                "plantio__talhao__fazenda__nome",
                "plantio__variedade__cultura__cultura",
                "plantio__variedade__variedade",
            )
        )

        # =========================================================
        # JUNTA ÁREA TOTAL E ÁREA COLHIDA
        # =========================================================

        summary_dict = {}

        for item in area_total_qs:
            key = (
                item["talhao__fazenda__nome"],
                item["variedade__cultura__cultura"],
                item["variedade__variedade"],
            )

            summary_dict[key] = {
                "talhao__fazenda__nome": (
                    item["talhao__fazenda__nome"]
                ),
                "variedade__cultura__cultura": (
                    item["variedade__cultura__cultura"]
                ),
                "variedade__variedade": (
                    item["variedade__variedade"]
                ),
                "area_total": item["area_total"] or 0,
                "area_finalizada": 0,
            }

        for item in area_colhida_qs:
            key = (
                item["plantio__talhao__fazenda__nome"],
                item["plantio__variedade__cultura__cultura"],
                item["plantio__variedade__variedade"],
            )

            if key not in summary_dict:
                summary_dict[key] = {
                    "talhao__fazenda__nome": (
                        item["plantio__talhao__fazenda__nome"]
                    ),
                    "variedade__cultura__cultura": (
                        item[
                            "plantio__variedade__cultura__cultura"
                        ]
                    ),
                    "variedade__variedade": (
                        item["plantio__variedade__variedade"]
                    ),
                    "area_total": 0,
                    "area_finalizada": 0,
                }

            summary_dict[key]["area_finalizada"] = (
                item["area_finalizada"] or 0
            )

        summary_list = list(summary_dict.values())

        # Ordenação final após a junção dos dois querysets.
        summary_list.sort(
            key=lambda item: (
                item["talhao__fazenda__nome"] or "",
                item["variedade__cultura__cultura"] or "",
                item["variedade__variedade"] or "",
            )
        )

        # =========================================================
        # CONTEXTO DO TEMPLATE
        # =========================================================

        response.context_data["summary_2"] = json.dumps(
            summary_list,
            cls=DjangoJSONEncoder,
        )

        response.context_data["colheita_2"] = json.dumps(
            get_cargas_model(
                safra_filter,
                cicle_filter,
                self.list_ids,
                created_at_gte=created_at_gte,
                created_at_lte=created_at_lte,
                data_gte=data_gte,
                data_lte=data_lte,
            ),
            cls=DjangoJSONEncoder,
        )

        response.context_data["created_at_gte"] = (
            created_at_gte or ""
        )

        response.context_data["created_at_lte"] = (
            created_at_lte or ""
        )

        response.context_data["data_gte"] = (
            data_gte or ""
        )

        response.context_data["data_lte"] = (
            data_lte or ""
        )

        response.context_data["safra_filter"] = safra_filter
        response.context_data["cicle_filter"] = cicle_filter

        return response
    
@admin.register(PlantioDetailPlantio)
class PlantioDetailPlantioAdmin(admin.ModelAdmin):
    model = PlantioDetailPlantio
    change_list_template = "admin/custom_temp_plantio.html"

    # cargas_model = [
    #     x
    #     for x in Colheita.objects.values(
    #         "plantio__talhao__id_talhao", "plantio__id", "peso_liquido", "data_colheita"
    #     )
    # ]
    cicle_filter = None
    safra_filter = None

    def get_queryset(self, request):
        global cicle_filter, safra_filter

        request.GET = request.GET.copy()

        ciclo = request.GET.pop("ciclo", None)
        safra = request.GET.pop("safra", None)

        queryset = (
            super()
            .get_queryset(request)
            .filter(ativo=True)
            .select_related(
                "talhao",
                "safra",
                "ciclo",
                "talhao__fazenda",
                "variedade",
                "variedade__cultura",
                "programa",
            )
        )

        if ciclo and safra:
            ciclo_index = ciclo[0]
            safra_value = safra[0].replace("_", "/").strip()

            cicle_filter = Ciclo.objects.get(
                ciclo=ciclo_index,
                ativo=True,
            )

            safra_filter = Safra.objects.get(
                safra=safra_value,
                ativo=True,
            )

            return (
                queryset
                .filter(
                    ciclo=cicle_filter,
                    safra=safra_filter,
                )
                .order_by("data_plantio")
            )

        ciclo_atual = (
            CicloAtual.objects
            .select_related("ciclo", "safra")
            .filter(
                nome="Plantio",
                ativo=True,
            )
            .first()
        )

        if ciclo_atual:
            cicle_filter = ciclo_atual.ciclo
            safra_filter = ciclo_atual.safra
        else:
            cicle_filter = None
            safra_filter = None

        return queryset.order_by("data_plantio")

    def changelist_view(self, request, extra_context=None):
        # global safra_filter
        request.GET = request.GET.copy()
        ciclo = request.GET.pop("ciclo", None)
        safra = request.GET.pop("safra", None)
        print('cicle here: ', ciclo)
        print('safra here: ', safra)
        response = super().changelist_view(
            request,
            extra_context=extra_context,
        )
        safra_ciclo = CicloAtual.objects.filter(nome="Plantio")[0]
        safra_filter = safra_ciclo.safra.safra
        cicle_filter = safra_ciclo.ciclo.ciclo
        
        print('self cicle filter', cicle_filter)
        if ciclo and safra:
            print('filter here: ')
            safra_filter = safra[0].replace('_', '/')
            cicle_filter = ciclo[0]
        # ciclo_filter = "1"
        # cicle_filter = Ciclo.objects.all()[0]
        try:
            qs = response.context_data["cl"].queryset
        except (AttributeError, KeyError):
            return response

        metrics = {
            "area_total": Sum("area_planejamento_plantio"),
            "area_plantada": Case(
                When(
                    Q(finalizado_plantio=True) | Q(inicializado_plantio=True),
                    then=Coalesce(Sum("area_colheita"), 0)),
                default=Value(0),
                output_field=DecimalField(),
            ),
            "area_projetada": Case(
                When(
                    Q(finalizado_plantio=False) | Q(inicializado_plantio=False),
                    then=Coalesce(Sum("area_planejamento_plantio"), 0)),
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
            qs.filter(
                ativo=True,
                safra__safra=safra_filter,
                ciclo__ciclo=cicle_filter,
                plantio_descontinuado=False,
            )
            .exclude(
                variedade__cultura__cultura__in=[
                    "Milheto",
                    "Algodão",
                ]
            )
            .exclude(variedade__isnull=True)
            .values(
                "talhao__fazenda__nome",
                "talhao__fazenda__fazenda__nome",
                "variedade__cultura__cultura",
                "variedade__variedade",
                "finalizado_plantio",
            )
            .annotate(**metrics)
            .order_by("talhao__fazenda__nome")
        )

        response.context_data["summary_2"] = json.dumps(
            list(query_data), cls=DjangoJSONEncoder
        )

        response.context_data["colheita_2"] = json.dumps(
            get_cargas_model(safra_filter, cicle_filter), cls=DjangoJSONEncoder
        )

        return response


# --------------------------- DELETAR SE NÃO FIZER FALTA - 18/10/2023 ---------------------------#
# class ExportCsvMixin:
#     def export_as_csv(self, request, queryset):
#         meta = self.model._meta
#         field_names = [field.name for field in meta.fields]
#         response = HttpResponse(content_type="text/csv")
#         response["Content-Disposition"] = "attachment; filename={}.csv".format(meta)
#         writer = csv.writer(response)

#         writer.writerow(field_names)
#         for obj in queryset:
#             row = writer.writerow([getattr(obj, field) for field in field_names])

#         return response

#     export_as_csv.short_description = "Export Selected"
# --------------------------- DELETAR SE NÃO FIZER FALTA - 18/10/2023 ---------------------------#


class EstagiosProgramaInline(admin.TabularInline):
    model = Operacao
    extra = 0
    fields = ["ativo", "estagio", "operacao_numero", "prazo_dap"]
    
    class Media:
        css = {
            'all': ('admin/css/custom_admin.css',)  # Add your custom CSS file here
        }


class AplicacoesProgramaInline(admin.TabularInline):
    model = Aplicacao
    extra = 0
    # fields = ["defensivo", "dose", "ativo", 'preco']
    fields = ["defensivo", "dose", "ativo"]
    autocomplete_fields = ["defensivo"]
    formset = AplicacoesProgramaInlineFormSet

    
    class Media:
        css = {
            'all': ('admin/css/custom_admin.css',)  # Add your custom CSS file here
        }


@admin.register(CotacaoDolar)
class CotacaoDolarAdmin(admin.ModelAdmin):
    list_display = ("data", "valor_formatado")

    def valor_formatado(self, obj):
        valor = obj.valor or 0
        valor_str = f"R$ {valor:,.2f}".replace(",", "v").replace(".", ",").replace("v", ".")
        return valor_str

    valor_formatado.short_description = "Valor (R$)"

@admin.register(Deposito)
class DepositoAdmin(admin.ModelAdmin):
    list_display = ("nome", "id_d")
    ordering = ("nome",)



@admin.register(Fazenda)
class FazendaAdmin(admin.ModelAdmin):

    list_display = (
        "nome",
        "id_d",
        "get_plantio_dia",
        "responsavel_farmbox",
        "encarregado_farmbox",
    )

    ordering = ("nome",)

    show_full_result_count = False

    search_fields = ("nome",)

    autocomplete_fields = (
        "responsavel_farmbox",
        "encarregado_farmbox",
    )

    # Mantém os IDs antigos no model e no banco,
    # mas os remove do formulário de edição.
    exclude = (
        "id_responsavel_farmbox",
        "id_encarregado_farmbox",
    )

    list_select_related = (
        "responsavel_farmbox",
        "encarregado_farmbox",
    )

    def get_plantio_dia(self, obj):
        return f"{obj.capacidade_plantio_ha_dia} ha/dia"

    get_plantio_dia.short_description = "Plantio / Dia"


class EmailInline(admin.TabularInline):
    model = EmailAberturaST.projetos.through
    extra = 1

@admin.register(Projeto)
class ProjetoAdmin(admin.ModelAdmin):
    inlines = [EmailInline]
    def get_queryset(self, request):
        return (
            super(ProjetoAdmin, self)
            .get_queryset(request)
            .select_related(
                "fazenda",
            )
        )

    formfield_overrides = {
        models.JSONField: {
            "widget": JSONEditorWidget(width="200%", height="50vh", mode="tree")
        },
    }
    show_full_result_count = False
    list_display = (
        "nome",
        "id_d",
        "fazenda",
        "quantidade_area_produtiva",
        "quantidade_area_total",
        "get_map_centro_id",
        "storage_id_farmbox",
        "protheus_enabled",
        "protheus_filial",
        "protheus_armazem",
        "farmbox_enabled",
        "farm_applicacoes_enabled",
    )

    search_fields = ["nome", "fazenda__nome", "protheus_filial", "protheus_armazem"]

    list_filter = ("protheus_enabled", ("map_centro_id", admin.EmptyFieldListFilter))

    def get_map_centro_id(self, obj):
        if obj.map_centro_id:
            return True
        return False

    get_map_centro_id.boolean = True
    get_map_centro_id.short_description = "MAP ID"
    ordering = ("nome",)


@admin.register(Talhao)
class TalhaoAdmin(admin.ModelAdmin):
    form = TalhaoAdminForm
    list_display = ("id_talhao", "fazenda", "id_unico", "area_total", "modulo", "draw_default")
    list_filter = ("draw_default",)
    ordering = ("id_talhao",)
    search_fields = ["id_talhao", "id_unico", "area_total", "modulo", "fazenda__nome"]
    change_list_template = "admin/diamante/talhao/change_list.html"
    change_form_template = "admin/diamante/talhao/change_form.html"
    actions = ("export_selected_excel", "export_selected_kml")

    def save_model(self, request, obj, form, change):
        if not form.cleaned_data.get("kml_upload"):
            return super().save_model(request, obj, form, change)

        from .services.plantio_geometry import sync_missing_plantio_geometry
        with transaction.atomic():
            # Same project lock used by Planner creation, division and editing.
            Projeto.objects.select_for_update().get(pk=obj.fazenda_id)
            super().save_model(request, obj, form, change)
            count = sync_missing_plantio_geometry(obj)
        if count:
            self.message_user(
                request,
                f"Geometria atribuída a {count} plantio(s) sem polígono. Áreas preservadas.",
                level=messages.SUCCESS,
            )

    def changelist_view(self, request, extra_context=None):
        response = super().changelist_view(request, extra_context=extra_context)
        context = getattr(response, "context_data", None)
        if context and "cl" in context:
            total = context["cl"].queryset.aggregate(total=Sum("area_total"))["total"]
            context["talhao_filtered_total"] = format(total or Decimal("0"), "f")
        return response

    @admin.action(description="Exportar selecionados para Excel (.xlsx)", permissions=["view"])
    def export_selected_excel(self, request, queryset):
        from .services.talhao_export import export_talhoes_excel
        response = HttpResponse(
            export_talhoes_excel(queryset.select_related("fazenda__fazenda").iterator()),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = 'attachment; filename="talhoes_selecionados.xlsx"'
        return response

    @admin.action(description="Exportar selecionados para KML (.kml)", permissions=["view"])
    def export_selected_kml(self, request, queryset):
        from .services.talhao_export import export_talhoes_kml
        try:
            content, exported_count, skipped = export_talhoes_kml(
                queryset.select_related("fazenda__fazenda").iterator(), allow_partial=True
            )
        except ValueError as exc:
            self.message_user(request, f"{exc} Nenhum talhão foi exportado.", level=messages.ERROR)
            return None
        if skipped:
            self.message_user(
                request,
                f"KML gerado com {exported_count} talhão(ões). "
                f"{len(skipped)} ignorado(s): {', '.join(skipped)} (contorno ausente ou inválido).",
                level=messages.WARNING,
            )
        response = HttpResponse(content, content_type="application/vnd.google-earth.kml+xml")
        response["X-KML-Exported-Count"] = str(exported_count)
        response["X-KML-Skipped-Count"] = str(len(skipped))
        response["Content-Disposition"] = 'attachment; filename="talhoes_selecionados.kml"'
        return response



@admin.register(Cultura)
class CulturaAdmin(admin.ModelAdmin):
    list_display = ("cultura", "tipo_producao", 'id_protheus_planejamento')
    ordering = ("cultura",)
    search_fields = ("cultura",)           # <-- necessário pro autocomplete



@admin.register(Variedade)
class VariedadeAdmin(admin.ModelAdmin):
    show_full_result_count = False

    list_display = (
        "variedade",
        "nome_fantasia",
        "cultura",
        "dias_ciclo",
        "dias_germinacao",
        "id_farmbox"
    )
    ordering = ("variedade",)
    list_filter = [
        "cultura",
    ]
    search_fields = ["variedade", "id_farmbox"]


admin.site.register(Safra)
admin.site.register(Ciclo)


@admin.action(description="Exportar Plantio para Excel")
def export_plantio(modeladmin, request, queryset):
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="Plantio.csv"'
    response.write(codecs.BOM_UTF8)

    writer = csv.writer(
        response,
        delimiter=";"
    )

    writer.writerow(
        [
            "Fazenda",
            "Projeto",
            "Talhao",
            "Safra",
            "Ciclo",
            "Cultura",
            "Variedade",
            "Plantio Finalizado",
            "Colheita Finalizada",
            "Plantio Descontinuado",
            "Area Planejada",
            "Data Prev Colheita",
            "Area Plantada",
            "Data Plantio",
            "Ciclo Variedade",
            "Programa",
            "ID FarmBox",
            "Data Prevista Plantio",
            "Plantio Iniciado",

            # CARGAS
            "Cargas Carregadas",
            "1ª Carga",
            "Últ. Carga",
            "Carregado Kg",

            "Produtividade",
            "Area Parcial",
            "lat",
            "long",
            "dap",
            "Area Saldo Carregar",
            "Area Aferida",
            "Saldo Plantar",
            "Data Prevista Colheita Real",
        ]
    )

    plantios = queryset.values_list(
        "pk",
        "talhao__fazenda__fazenda__nome",
        "talhao__fazenda__nome",
        "talhao__id_talhao",
        "safra__safra",
        "ciclo__ciclo",
        "variedade__cultura__cultura",
        "variedade__variedade",
        "finalizado_plantio",
        "finalizado_colheita",
        "plantio_descontinuado",
        "area_planejamento_plantio",
        "area_colheita",
        "data_plantio",
        "variedade__dias_ciclo",
        "programa__nome",
        "area_parcial",
        "map_centro_id",
        "id_farmbox",
        "data_prevista_plantio",
        "inicializado_plantio",
        "variedade__dias_germinacao",
        "area_aferida",
        "data_prevista_colheita_real",
    )

    # ---------------------------------------------------------
    # Já contém:
    #
    # x[0] = plantio_id
    # x[1] = peso_scs_limpo_e_seco
    # x[2] = data_colheita
    #
    # É a mesma fonte usada pelas colunas do Django Admin.
    # ---------------------------------------------------------
    cargas_list = modeladmin.total_c_2

    # ---------------------------------------------------------
    # Monta cache por plantio para não ficar percorrendo
    # TODAS as cargas várias vezes para cada linha exportada.
    # ---------------------------------------------------------
    cargas_por_plantio = defaultdict(list)

    for carga in cargas_list:
        plantio_id = carga[0]

        cargas_por_plantio[plantio_id].append(
            carga
        )

    def get_total_prod(cargas_plantio, plantio):
        total_filt_list = sum(
            [
                (x[1] * 60)
                for x in cargas_plantio
                if x[1] is not None
            ]
        )

        prod_scs = 0

        if plantio[8]:
            try:
                prod = (
                    total_filt_list
                    / plantio[11]
                )

                prod_scs = prod / 60

            except (
                ZeroDivisionError,
                TypeError,
            ):
                prod_scs = 0

        if plantio[14]:
            try:
                if plantio[16] is not None:
                    prod = (
                        total_filt_list
                        / plantio[16]
                    )

                    prod_scs = prod / 60

            except (
                ZeroDivisionError,
                TypeError,
            ):
                prod_scs = 0

        if prod_scs:
            return localize(
                round(prod_scs, 2)
            )

        return " - "

    def get_prev_colheita(
        data_plantio,
        time_delta,
    ):
        if time_delta != " - ":
            if data_plantio:
                prev_date_delta = timedelta(
                    days=time_delta
                )

                return (
                    data_plantio
                    + prev_date_delta
                )

        return " - "

    def get_dap(data_plantio):
        dap = 0
        today = date.today()

        if data_plantio:
            dap = today - data_plantio
            dap = dap.days + 1

        return dap

    # ---------------------------------------------------------
    # Formatação das datas das cargas.
    # ---------------------------------------------------------
    def formatar_data_carga(value):
        if not value:
            return " - "

        try:
            return date_format(
                value,
                format="SHORT_DATE_FORMAT",
                use_l10n=True,
            )

        except Exception:
            return str(value)

    # ---------------------------------------------------------
    # Primeiro e último carregamento do plantio.
    # ---------------------------------------------------------
    def get_primeira_ultima_carga(
        cargas_plantio,
    ):
        datas = [
            carga[2]
            for carga in cargas_plantio
            if carga[2] is not None
        ]

        if not datas:
            return " - ", " - "

        datas.sort()

        primeira = formatar_data_carga(
            datas[0]
        )

        ultima = formatar_data_carga(
            datas[-1]
        )

        return primeira, ultima

    for plantio in plantios:
        plantio_id = plantio[0]

        # -----------------------------------------------------
        # Todas as cargas deste plantio.
        # -----------------------------------------------------
        cargas_plantio = (
            cargas_por_plantio.get(
                plantio_id,
                []
            )
        )

        primeira_carga, ultima_carga = (
            get_primeira_ultima_carga(
                cargas_plantio
            )
        )

        plantio_detail = list(
            plantio
        )

        data_prevista_colheita_real = (
            plantio_detail.pop()
        )

        time_delta_variedade_germinacao = (
            plantio_detail[-2]
        )

        area_aferida = (
            plantio_detail.pop()
        )

        area_aferida = (
            "Sim"
            if area_aferida is True
            else "Não"
        )

        val_11 = plantio_detail[11]
        val_12 = plantio_detail[12]

        area_plantada_math = (
            val_12
            if (
                val_11 is not None
                and val_12 is not None
                and val_11 > 0
                and val_12 > 0
            )
            else 0
        )

        area_planejada_math = (
            val_11
            if (
                val_11 is not None
                and val_12 is not None
                and val_11 > 0
                and val_12 > 0
            )
            else 0
        )

        saldo_plantar = (
            area_planejada_math
            - area_plantada_math
        )

        plantio_detail.pop()

        lat = ""
        lng = ""

        area_parcial_number = (
            plantio_detail[16]
            if plantio_detail[16]
            else 0
        )

        area_parcial = (
            str(
                area_parcial_number
            ).replace(".", ",")
            if area_parcial_number
            else 0
        )

        area_plantada_number = (
            plantio_detail[12]
            if plantio_detail[12]
            else 0
        )

        area_plantada = (
            str(
                area_plantada_number
            ).replace(".", ",")
            if plantio_detail[20] is True
            else " - "
        )

        area_saldo_carregar = (
            area_plantada_number
            - area_parcial_number
        )

        if isinstance(
            plantio_detail[17],
            dict,
        ):
            lat = (
                str(
                    plantio_detail[17]["lat"]
                ).replace(".", ",")
                if (
                    plantio_detail[17].get(
                        "lat"
                    )
                    is not None
                )
                else ""
            )

            lng = (
                str(
                    plantio_detail[17]["lng"]
                ).replace(".", ",")
                if (
                    plantio_detail[17].get(
                        "lng"
                    )
                    is not None
                )
                else ""
            )

        # Remove map_centro_id
        plantio_detail.pop(17)

        data_plantio = (
            plantio_detail[13]
            if plantio_detail[13]
            else plantio_detail[-2]
        )

        time_delta_plantio = (
            plantio_detail[14]
        )

        if plantio_detail[11] is not None:
            plantio_detail[11] = localize(
                plantio_detail[11]
            )

        # -----------------------------------------------------
        # Cargas
        # -----------------------------------------------------
        cargas_carregadas_filter = [
            (x[1] * 60)
            for x in cargas_plantio
            if x[1] is not None
        ]

        cargas_carregadas_kg = (
            localize(
                sum(
                    cargas_carregadas_filter
                )
            )
        )

        cargas_carregadas_quantidade = (
            len(cargas_plantio)
        )

        try:
            produtividade = get_total_prod(
                cargas_plantio,
                plantio,
            )
        except Exception:
            produtividade = 0

        # Remove area_parcial original,
        # pois será reinserida formatada.
        plantio_detail.pop(16)

        # -----------------------------------------------------
        # Adiciona colunas calculadas.
        #
        # ORDEM precisa acompanhar o cabeçalho.
        # -----------------------------------------------------
        plantio_detail.append(
            cargas_carregadas_quantidade
        )

        # NOVOS CAMPOS
        plantio_detail.append(
            primeira_carga
        )

        plantio_detail.append(
            ultima_carga
        )

        plantio_detail.append(
            cargas_carregadas_kg
        )

        plantio_detail.append(
            produtividade
        )

        plantio_detail.append(
            str(
                area_parcial
            ).replace(".", ",")
        )

        plantio_detail.append(lat)
        plantio_detail.append(lng)

        # Remove PK.
        plantio_detail.pop(0)

        time_delta_calc = (
            time_delta_plantio
            + time_delta_variedade_germinacao
            if (
                time_delta_plantio
                is not None
                and
                time_delta_variedade_germinacao
                is not None
            )
            else " - "
        )

        plantio_detail.insert(
            11,
            get_prev_colheita(
                data_plantio,
                time_delta_calc,
            )
        )

        plantio_detail.append(
            get_dap(
                data_plantio
            )
        )

        plantio_detail[12] = (
            area_plantada
        )

        plantio_detail.append(
            str(
                area_saldo_carregar
            ).replace(".", ",")
        )

        plantio_detail.append(
            area_aferida
        )

        plantio_detail.append(
            str(
                saldo_plantar
                if saldo_plantar >= 1
                else 0
            ).replace(".", ",")
        )

        plantio_detail.append(
            data_prevista_colheita_real
        )

        writer.writerow(
            tuple(plantio_detail)
        )

    return response


def get_cargas_colheita():
    total_c_2 = [
        x
        for x in Colheita.objects.values_list(
            "plantio__id", "peso_liquido", "data_colheita"
        )
    ]
    return total_c_2


class ExcludeOperacaoFilter(SimpleListFilter):
    title = 'Tipo de Defensivo'
    parameter_name = 'tipo_defensivo'

    def lookups(self, request, model_admin):
        return [
            ('sem_operacao', 'Todos exceto "Operação"'),
            ('so_operacao', 'Somente "Operação"'),
        ]

    def queryset(self, request, queryset):
        if self.value() == 'sem_operacao':
            return queryset.exclude(defensivo__tipo='operacao')
        elif self.value() == 'so_operacao':
            return queryset.filter(defensivo__tipo='operacao')
        return queryset

class ColheitaFilter(SimpleListFilter):
    title = "Cargas"  # or use _('country') for translated title
    parameter_name = "cargas"

    def lookups(self, request, model_admin):
        # id_list = [x['plantio__id'] for x in model_admin.total_c_2]
        # filtered_query = model_admin.model.objects.filter(id__in=id_list)
        # return filtered_query
        return [
            ("Carregados", "Carregados"),
            ("Sem Cargas", "Sem Cargas"),
        ]

    def queryset(self, request, queryset):
        id_list = [x[0] for x in get_cargas_colheita()]
        if self.value() == "Carregados":
            return queryset.filter(id__in=id_list)
        if self.value() == "Sem Cargas":
            return queryset.exclude(id__in=id_list)


# class VariedadeInProgramaFilter(SimpleListFilter):
#     title = "Variedade in Programa"
#     parameter_name = "variedade_in_programa"

#     def lookups(self, request, model_admin):
#         return (
#             ("yes", "Sim"),
#             ("no", "Não"),
#         )

#     def queryset(self, request, queryset):
#         """
#         Filters the queryset based on the selected value.
#         """
#         queryset = queryset.select_related("variedade")
#         print('queryset', queryset)
        
#         if self.value() == "yes":
#             return queryset.filter(
#                 programa__variedade__pk__in=queryset.values_list("variedade__pk", flat=True)
#             ).distinct()
#         elif self.value() == "no":
#             return queryset.exclude(
#                 programa__variedade__pk__in=queryset.values_list("variedade__pk", flat=True)
#             ).distinct()
#         return queryset
class ColheitaFilterNoProgram(SimpleListFilter):
    title = "Sem Programa"  # or use _('country') for translated title
    parameter_name = "programas"

    def lookups(self, request, model_admin):
        return [
            ("com_programa", "Programa"),
            ("sem_programa", "Sem Programa"),
        ]

    def queryset(self, request, queryset):
        if self.value() == "com_programa":
            return queryset.filter(~Q(programa_id=None))
        if self.value() == "sem_programa":
            return queryset.filter(Q(programa_id=None))


class ProgramaFilter(SimpleListFilter):
    title = "Programas"  # or use _('country') for translated title
    parameter_name = "programas"

    def lookups(self, request, model_admin):
        programas = Programa.objects.filter(ativo=True)
        return [(x.id, x.nome) for x in programas]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(Q(programa_id=self.value()))
        return queryset

class PrecoPreenchidoFilter(admin.SimpleListFilter):
    title = "Preço"
    parameter_name = "preco_preenchido"

    def lookups(self, request, model_admin):
        return (
            ("com_preco", "Com Preço"),
            ("sem_preco", "Sem Preço"),
        )

    def queryset(self, request, queryset):
        if self.value() == "com_preco":
            return queryset.filter(preco__isnull=False).exclude(preco=0)
        elif self.value() == "sem_preco":
            return queryset.filter(models.Q(preco__isnull=True) | models.Q(preco=0))
        return queryset
class ProgramaAplicacaoFilter(SimpleListFilter):
    title = "Programas"  # or use _('country') for translated title
    parameter_name = "programas"

    def lookups(self, request, model_admin):
        programas = Programa.objects.filter(ativo=True)
        return [(x.id, x.nome) for x in programas]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(Q(operacao__programa_id=self.value()))
        return queryset

class DefensivoIdFarmboxFilter(admin.SimpleListFilter):
    """
    Filtro para verificar se o defensivo associado à aplicação
    possui ou não um id_farmbox cadastrado.
    """
    # Título que aparecerá acima das opções do filtro na sidebar do admin.
    title = 'ID Farmbox do Defensivo'

    # Parâmetro que será usado na URL do admin (ex: ?id_farmbox_status=cadastrado)
    parameter_name = 'id_farmbox_status'

    def lookups(self, request, model_admin):
        """
        Retorna uma lista de tuplas. A primeira parte da tupla é o valor
        que será passado na URL, e a segunda é o texto que o usuário verá.
        """
        return (
            ('cadastrado', 'Com ID Farmbox'),
            ('nao_cadastrado', 'Sem ID Farmbox'),
        )

    def queryset(self, request, queryset):
        """
        Aplica o filtro no queryset principal com base no valor selecionado.
        """
        # self.value() retorna o valor selecionado pelo usuário ('cadastrado' ou 'nao_cadastrado')
        if self.value() == 'cadastrado':
            # Filtra por aplicações cujo defensivo tem um id_farmbox que NÃO é nulo.
            # Adicionamos .exclude() para o caso do campo ser um CharField e permitir strings vazias.
            return queryset.filter(defensivo__id_farmbox__isnull=False)

        if self.value() == 'nao_cadastrado':
            # Filtra por aplicações cujo defensivo tem um id_farmbox que É nulo OU uma string vazia.
            # Usamos Q objects para criar uma condição OR.
            return queryset.filter(
                Q(defensivo__id_farmbox__isnull=True)
            )
        
        # Se nenhum filtro for selecionado, retorna o queryset original
        return queryset


@admin.action(description="Aferição das Áreas")
def area_aferida(modeladdmin, request, queryset):
    count_true = 0
    ha_positivo = 0

    count_false = 0
    ha_negativo = 0
    for i in queryset:
        aferido = i.area_aferida
        if aferido == True:
            i.area_aferida = False
            count_false += 1
            ha_negativo += i.area_colheita
        else:
            i.area_aferida = True
            count_true += 1
            ha_positivo += i.area_colheita
        i.save()
    if count_true > 0:
        messages.add_message(
            request,
            messages.SUCCESS,
            f"{count_true} Áreas informadas como aferidas: {ha_positivo} hectares",
        )
    if count_false > 0:
        messages.add_message(
            request,
            messages.INFO,
            f"{count_false} Áreas informadas como NÃO aferidas: {ha_negativo} hectares",
        )

@admin.action(description="Gerar Formulário Plantio")
def gerar_formulario_plantio(self, request, queryset):
    # Otimização do queryset
    queryset = queryset.select_related(
        'safra',
        'ciclo',
        'talhao__fazenda__fazenda',  # acessa: p.talhao.fazenda.fazenda
        'variedade__cultura'         # acessa: p.variedade.cultura
    )
    
    ids_in_order = request.POST.getlist('_selected_action')
    id_to_obj = {str(obj.pk): obj for obj in queryset}
    ordered_queryset = [id_to_obj[pk] for pk in ids_in_order if pk in id_to_obj]
    
    # Token do usuário autenticado
    user_token = Token.objects.get(user=request.user)

    # Área total e dados dos plantios
    total_area = sum(p.area_colheita for p in queryset)
    plantios_data = [
        {"sought_area": float(p.area_colheita), "plantation_id": p.id_farmbox}
        for p in ordered_queryset
    ]

    # Dados do primeiro plantio (todos devem ter os mesmos dados de fazenda/safra nesse contexto)
    first = queryset[0]
    projeto_nome = first.talhao.fazenda.nome
    

    # Contexto para renderização
    context = dict(
        **self.admin_site.each_context(request),
        plantios=ordered_queryset,
        plantios_json=json.dumps(plantios_data),
        projeto_nome=projeto_nome.replace('Projeto', ''),
        total_area=total_area,
        action='gerar_formulario_plantio',
        YOUR_TOKEN=user_token,
    )

    return render(request, 'admin/gerar_formulario_plantio.html', context)

@admin.action(description="Abrir Aplicação no Farmbox")
def abrir_aplicacao_farmbox(self, request, queryset):
    return preparar_formulario_aplicacao(self, request, queryset, provider="farmbox")


@admin.action(description="Abrir Aplicação no FarmApplicacoes")
def abrir_aplicacao_farm_applicacoes(self, request, queryset):
    return preparar_formulario_aplicacao(self, request, queryset, provider="farmapplicacoes")


def preparar_formulario_aplicacao(self, request, queryset, provider):
    internal = provider == "farmapplicacoes"
    provider_label = "FarmApplicacoes" if internal else "Farmbox"
    # Otimização do queryset
    queryset = queryset.select_related(
        'safra',
        'ciclo',
        'talhao__fazenda__fazenda',  # acessa: p.talhao.fazenda.fazenda
        'variedade__cultura'         # acessa: p.variedade.cultura
    )
    
    ids_in_order = request.POST.getlist('_selected_action')
    id_to_obj = {str(obj.pk): obj for obj in queryset}
    ordered_queryset = [id_to_obj[pk] for pk in ids_in_order if pk in id_to_obj]
    
    if not ordered_queryset:
        self.message_user(request, "Selecione pelo menos um plantio.", level="error")
        return
    first = ordered_queryset[0]
    project = first.talhao.fazenda
    if any((p.talhao.fazenda_id, p.safra_id, p.ciclo_id) !=
           (first.talhao.fazenda_id, first.safra_id, first.ciclo_id)
           for p in ordered_queryset):
        self.message_user(request, "Selecione plantios do mesmo projeto, safra e ciclo.", level="error")
        return
    if not getattr(project, "farm_applicacoes_enabled" if internal else "farmbox_enabled"):
        self.message_user(request, f"{provider_label} não habilitado para este projeto.", level="error")
        return
    if not internal and (not project.id_farmbox or not first.safra.id_farmbox or
                         any(not p.id_farmbox for p in ordered_queryset)):
        self.message_user(request, "Existem cadastros sem ID Farmbox na seleção.", level="error")
        return

    # Token do usuário autenticado
    user_token = Token.objects.get(user=request.user)
    
    choices_tipo = dict(TIPO_CHOICES)
    whens_tipo = [When(tipo=key, then=Value(val)) for key, val in TIPO_CHOICES]

    defensivos_base = Defensivo.objects.filter(unidade_medida__isnull=False, ativo=True)
    if not internal:
        defensivos_base = defensivos_base.filter(id_farmbox__isnull=False)
    defensivos = (
        defensivos_base
        .annotate(
            id_farmbox_str=F("pk" if internal else "id_farmbox"),
            tipo_display=Case(*whens_tipo, output_field=CharField()),
            )
        .values("id_farmbox_str", "produto", "unidade_medida", 'formulacao', 'tipo_display')
    )
    # Área total e dados dos plantios
    total_area = sum(p.area_colheita for p in queryset)
    plantios_data = [
        {"sought_area": float(p.area_colheita), "plantation_id": p.pk if internal else p.id_farmbox}
        for p in ordered_queryset
    ]
    
    programa_query = (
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
            "defensivo_id",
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
        .filter(
            ativo=True,
        )
        .filter(operacao__programa__ativo=True)
    )
    
    agrupado = defaultdict(lambda: {"__meta__": {}, "__estagios__": defaultdict(list)})
    
    for r in programa_query:
        prog_id = r["operacao__programa"]
        estagio = r["operacao__estagio"] or "Sem estágio"
        prazo = r.get("operacao__prazo_dap")  # pode ser int/None

        if not agrupado[prog_id]["__meta__"]:
            agrupado[prog_id]["__meta__"] = {
                "id": prog_id,
                "nome": r["operacao__programa__nome"],
                "safra": r["operacao__programa__safra__safra"],
                "ciclo": r["operacao__programa__ciclo__ciclo"],
                "cultura": r["operacao__programa__cultura__cultura"],
            }

        # cria o bloco do estágio se não existir
        if estagio not in agrupado[prog_id]["__estagios__"]:
            agrupado[prog_id]["__estagios__"][estagio] = {"nome": estagio, "ord": prazo, "itens": []}
        else:
            # mantém o menor prazo (ou o primeiro) como critério de ordenação
            blk = agrupado[prog_id]["__estagios__"][estagio]
            if blk["ord"] is None or (prazo is not None and prazo < blk["ord"]):
                blk["ord"] = prazo

        agrupado[prog_id]["__estagios__"][estagio]["itens"].append({
            "produto": r["defensivo__produto"],
            "tipo": r["defensivo__tipo"],
            "id_farmbox": r["defensivo_id"] if internal else r["defensivo__id_farmbox"],
            "dose": float(r["dose"]) if r["dose"] is not None else None,
        })

    programas_data = []
    for prog_id, bloco in agrupado.items():
        estagios_list = list(bloco["__estagios__"].values())
        # ⬇️ ORDENA por ord (prazo_dap), nulos por último
        estagios_list.sort(key=lambda e: (e["ord"] is None, e["ord"]))
        programas_data.append({**bloco["__meta__"], "estagios": estagios_list})



    # Dados do primeiro plantio (todos devem ter os mesmos dados de fazenda/safra nesse contexto)
    projeto_nome = first.talhao.fazenda.nome    
    fazenda = first.talhao.fazenda.fazenda

    charge_id = (
        (fazenda.encarregado_farmbox_id if internal else fazenda.encarregado_farmbox.id_responsavel_farmbox)
        if fazenda.encarregado_farmbox_id
        else None
    )

    response_id = (
        (fazenda.responsavel_farmbox_id if internal else fazenda.responsavel_farmbox.id_responsavel_farmbox)
        if fazenda.responsavel_farmbox_id
        else None
    )

    farm_id_farmbox = project.pk if internal else project.id_farmbox
    harvest_id_farm = first.safra.pk if internal else first.safra.id_farmbox
    
    
    managers_base = Manager.objects.filter(is_active=True)
    if not internal:
        managers_base = managers_base.filter(id_responsavel_farmbox__isnull=False)
    managers = list(
        managers_base
        .order_by("name")
        .values("id", "name", "phone_e164", "id_responsavel_farmbox")
    )

    # Contexto para renderização
    context = dict(
        **self.admin_site.each_context(request),
        plantios=ordered_queryset,
        plantios_json=json.dumps(plantios_data),
        projeto_nome=projeto_nome,
        defensivos=defensivos,
        total_area=total_area,
        action='abrir_aplicacao_farm_applicacoes' if internal else 'abrir_aplicacao_farmbox',
        application_provider=provider,
        provider_label=provider_label,
        internal_application=internal,
        YOUR_TOKEN=user_token,
        CHARGE_ID=int(charge_id) if charge_id is not None else None,
        RESPONSE_ID=int(response_id) if response_id is not None else None,
        FARM_ID=int(farm_id_farmbox),
        HARVEST_ID=int(harvest_id_farm),
        programa_data_json=mark_safe(json.dumps(programas_data)),  # passa como JSON seguro
        managers_json=mark_safe(json.dumps(managers)),
    )

    return render(request, 'admin/abrir_aplicacao_farmbox.html', context)

@admin.action(description="📅 Visualizar cronograma do programa")
def acao_ver_cronograma_programa(self, request, queryset):
    if queryset.count() != 1:
        self.message_user(request, "Selecione apenas um item.", level='error')
        return

    obj = queryset.first()
    return redirect('admin:view_cronograma_programa', obj_id=obj.id)

class GerarKMLForm(AdminActionForm):  
    should_use_color = forms.BooleanField(
        required=False,
        label="Cor KML",
    )

class PlantioAutocompleteJsonView(AutocompleteJsonView):
    def serialize_result(self, obj, to_field_name):
        data = super().serialize_result(obj, to_field_name)

        cultura = ""
        variedade = ""

        if obj.variedade_id:
            variedade = obj.variedade.variedade or ""

            if obj.variedade.cultura_id:
                cultura = obj.variedade.cultura.cultura or ""

        cultura_ui = obj.cultura_ui

        data.update({
            "talhao": obj.talhao.id_talhao if obj.talhao_id else "",
            "projeto": obj.talhao.fazenda.nome if obj.talhao_id and obj.talhao.fazenda_id else "",
            "fazenda": (
                obj.talhao.fazenda.fazenda.nome
                if obj.talhao_id and obj.talhao.fazenda_id and obj.talhao.fazenda.fazenda_id
                else ""
            ),
            "safra": obj.safra.safra if obj.safra_id else "",
            "ciclo": str(obj.ciclo.ciclo) if obj.ciclo_id else "",
            "cultura": cultura,
            "variedade": variedade,
            "area_colheita": str(obj.area_colheita or ""),
            "area_planejamento_plantio": str(obj.area_planejamento_plantio or ""),
            "data_plantio": obj.data_plantio.strftime("%d/%m/%Y") if obj.data_plantio else "",
            "data_prevista_plantio": obj.data_prevista_plantio.strftime("%d/%m/%Y") if obj.data_prevista_plantio else "",
            "id_farmbox": obj.id_farmbox or "",

            "culture_class": cultura_ui["class"],
            "culture_color": cultura_ui["color"],
            "culture_border": cultura_ui["border"],
            "culture_icon": cultura_ui["icon"],

            "status": {
                "inicializado_plantio": obj.inicializado_plantio,
                "finalizado_plantio": obj.finalizado_plantio,
                "finalizado_colheita": obj.finalizado_colheita,
                "plantio_descontinuado": obj.plantio_descontinuado,
                "area_aferida": obj.area_aferida,
                "replantio": obj.replantio,
            },
        })

        return data
    
@admin.register(Plantio)
class PlantioAdmin(ExtraButtonsMixin, AdminConfirmMixin, admin.ModelAdmin):
    actions = [
        export_plantio,
        area_aferida,
        abrir_aplicacao_farmbox,
        abrir_aplicacao_farm_applicacoes,
        gerar_formulario_plantio,
        'update_data_prevista_plantio',
        'gerar_kml_aviacao',
        'zerar_plantio_para_replantio'
    ]
    show_full_result_count = False
    autocomplete_fields = ["talhao", "programa", "variedade"]
    action_form = GerarKMLForm

    TOTAL_C_2_CACHE_KEY = "admin_plantio_total_c_2"
    
    def autocomplete_view(self, request):
        return PlantioAutocompleteJsonView.as_view(model_admin=self)(request)

    def get_total_c_2(self, force_refresh=False):
        """
        Carrega as colheitas de forma lazy e com cache.
        Evita query no startup do Django admin.
        """
        if force_refresh:
            cache.delete(self.TOTAL_C_2_CACHE_KEY)

        data = cache.get(self.TOTAL_C_2_CACHE_KEY)
        if data is None:
            data = list(
                Colheita.objects.values_list(
                    "plantio__id",
                    "peso_scs_limpo_e_seco",
                    "data_colheita"
                )
            )
            cache.set(self.TOTAL_C_2_CACHE_KEY, data, 60)
        return data

    @property
    def total_c_2(self):
        """
        Mantém compatibilidade com todo o código legado
        que usa modeladmin.total_c_2.
        """
        return self.get_total_c_2()

    class Media:
        css = {
            "all": (
                "admin/css/plantio_changelist.css",
                "admin/css/plantio_autocomplete_rich.css",
            )
        }
        js = (
            "admin/js/colapsar-mapdetails.js",
            "admin/js/plantio_autocomplete_rich.js",
        )

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                'cronograma/<int:obj_id>/',
                self.admin_site.admin_view(self.view_cronograma_programa),
                name='view_cronograma_programa',
            ),
            path(
                'update-data-prevista/',
                self.admin_site.admin_view(self.update_data_prevista_view),
                name='update_data_prevista'
            ),
        ]
        return custom_urls + urls

    @admin.action(description="Zerar Para Replantio (com confirmação)")
    def zerar_plantio_para_replantio(self, request, queryset):
        """
        Passo 1: Mostrar confirmação
        Passo 2: Se confirmado, aplicar as mudanças e redirecionar de volta
        """
        if "confirm" not in request.POST:
            selected = request.POST.getlist(helpers.ACTION_CHECKBOX_NAME)

            base_ctx = self.admin_site.each_context(request)
            base_ctx["available_apps"] = self.admin_site.get_app_list(request)

            context = {
                **base_ctx,
                "title": "Confirmar: Zerar para Replantio",
                "queryset": queryset,
                "opts": self.model._meta,
                "action_checkbox_name": helpers.ACTION_CHECKBOX_NAME,
                "selected": selected,
                "select_across": request.POST.get("select_across") == "1",
                "action": "zerar_plantio_para_replantio",
                "index": request.POST.get("index", "0"),
            }
            return TemplateResponse(
                request,
                "admin/plantio/confirm_zerar_replantio.html",
                context,
            )

        try:
            select_across = request.POST.get("select_across") == "1"
            selected_ids = request.POST.getlist(helpers.ACTION_CHECKBOX_NAME)

            if select_across:
                qs = queryset
            else:
                qs = self.model.objects.filter(pk__in=selected_ids)

            pks = list(qs.values_list("pk", flat=True))
            if not pks:
                self.message_user(request, "Nada selecionado.", level=messages.WARNING)
                return HttpResponseRedirect(request.get_full_path())

            FIELDS_TO_RESET = dict(
                inicializado_plantio=False,
                finalizado_plantio=False,
                finalizado_colheita=False,
                area_parcial=None,
                data_plantio=None,
                data_emergencia=None,
                veiculos_carregados=0,
                area_aferida=False,
                plantio_descontinuado=False,
                cronograma_programa=None,
                replantio=True,
                farmbox_update=False,
                data_prevista_plantio=None,
            )

            with transaction.atomic():
                desativados = (
                    PlantioExtratoArea.objects
                    .filter(plantio_id__in=pks, ativo=True)
                    .update(ativo=False)
                )

                atualizados = (
                    Plantio.objects
                    .filter(pk__in=pks)
                    .update(
                        **FIELDS_TO_RESET,
                        area_colheita=F("area_planejamento_plantio")
                    )
                )

                cache.clear()

            self.message_user(
                request,
                f"Zerado(s) {atualizados} Plantio(s) e desativado(s) {desativados} extrato(s). Cache limpo.",
                level=messages.SUCCESS,
            )
            return HttpResponseRedirect(request.get_full_path())

        except Exception as e:
            self.message_user(request, f"Erro ao zerar para replantio: {e}", level=messages.ERROR)
            return HttpResponseRedirect(request.get_full_path())

    @admin.action(description="Gerar KML")
    def gerar_kml_aviacao(self, request, queryset):
        try:
            should_use_color = bool(
                request.POST.get("should_use_color")
            )

            total_selecionados = queryset.count()

            # Descarta registros sem geometria no banco.
            queryset_com_mapa = (
                queryset
                .exclude(map_geo_points__isnull=True)
                .exclude(map_geo_points=[])
                .exclude(map_geo_points={})
            )

            values_qs = queryset_com_mapa.values(
                "map_geo_points",
                "talhao__id_talhao",
                "id_farmbox",
                "variedade__cultura__map_color",
            )

            # Remove também valores vazios ou malformados
            # que não contenham uma estrutura geográfica.
            registros_validos = []

            for item in values_qs:
                pontos = item.get("map_geo_points")

                if not isinstance(pontos, (list, dict)):
                    continue

                if not pontos:
                    continue

                registros_validos.append(item)

            total_validos = len(registros_validos)
            total_ignorados = total_selecionados - total_validos

            if not registros_validos:
                self.message_user(
                    request,
                    "Nenhum dos plantios selecionados possui "
                    "pontos geográficos disponíveis para gerar o KML.",
                    level=messages.WARNING,
                )
                return None

            # Mantém sua função original de geração.
            kml_content = create_kml(
                registros_validos,
                should_use_color,
            )

            filename = (
                f"kml-{timezone.now().strftime('%Y%m%d-%H%M%S')}.kml"
            )

            resp = HttpResponse(
                kml_content,
                content_type="application/vnd.google-earth.kml+xml",
            )

            resp["Content-Disposition"] = (
                f'attachment; filename="{filename}"'
            )

            self.message_user(
                request,
                f"KML gerado: {total_validos} plantios incluídos; "
                f"{total_ignorados} ignorados por ausência "
                "de geometria utilizável.",
                level=messages.SUCCESS,
            )

            return resp

        except Exception as e:
            self.message_user(
                request,
                f"Erro ao gerar KML: {e}",
                level=messages.ERROR,
            )
            return None

    def update_data_prevista_plantio(self, request, queryset):
        selected = queryset.values_list('pk', flat=True)
        url = reverse('admin:update_data_prevista')
        current_url = request.get_full_path()
        query = urlencode({
            'ids': ','.join(str(pk) for pk in selected),
            'next': current_url
        })
        return redirect(f"{url}?{query}")
    update_data_prevista_plantio.short_description = "Atualizar Dados em Lote"

    def _enqueue_farmbox_call(self, id_farmbox, data_str, variedade_id, cultura_id):
        t = Thread(
            target=self._safe_update_farmbox_data,
            args=(id_farmbox, data_str, variedade_id, cultura_id),
            daemon=False,
        )
        t.start()

    def _safe_update_farmbox_data(self, id_farmbox, data_str, variedade_id, cultura_id):
        try:
            update_farmbox_data(id_farmbox, data_str, variedade_id, cultura_id)
        except Exception:
            logger.exception("Falha no update_farmbox_data (id_farmbox=%s)", id_farmbox)


    def update_data_prevista_view(self, request):
        print("Entrou na view custom de update")

        next_url = request.GET.get('next') or request.POST.get('next') or '..'
        ids = request.GET.get('ids', '')

        if request.method == 'POST':
            raw_ids = request.POST.getlist("row_plantio_ids")
            pks = []
            invalid_ids = []

            for raw in raw_ids:
                try:
                    clean = int(str(raw).replace(".", "").strip())
                    pks.append(clean)
                except Exception:
                    invalid_ids.append(raw)

            print("IDs limpos:", pks)
            print("IDs inválidos:", invalid_ids)
        else:
            raw_ids = [pk for pk in ids.split(',') if pk]

            pks = []
            for raw in raw_ids:
                try:
                    pks.append(int(str(raw).replace(".", "").strip()))
                except Exception:
                    pass

        queryset = self.model.objects.filter(pk__in=pks).select_related(
            'programa',
            'variedade',
            'variedade__cultura',
            'talhao',
            'talhao__fazenda',
        )

        total_area = queryset.aggregate(
            total_area_colheita=Sum('area_colheita')
        )['total_area_colheita']

        if request.method == 'POST':
            print("POST RECEBIDO")
            print("GET ids no POST:", request.GET.get('ids'))
            print("POST:", request.POST)

            form = UpdateDataPrevistaPlantioForm(request.POST)

            if not form.is_valid():
                print("FORM ERRORS:", form.errors)
                self.message_user(
                    request,
                    f"Form inválido: {form.errors}",
                    level=messages.ERROR
                )
            else:
                novo_programa = form.cleaned_data.get('programa')
                nova_variedade = form.cleaned_data.get('variedade')

                clear_prog = form.cleaned_data.get('_clear_programa')
                sent_prog = form.cleaned_data.get('_sent_programa')

                clear_var = form.cleaned_data.get('_clear_variedade')
                sent_var = form.cleaned_data.get('_sent_variedade')

                should_update_on_farm = form.cleaned_data.get('should_update_on_farm')

                row_plantio_ids = request.POST.getlist("row_plantio_ids")
                per_row_dates = {}
                invalid_rows = []

                for row_id_raw in row_plantio_ids:
                    row_id_key = str(row_id_raw).replace(".", "").strip()
                    raw_value = (request.POST.get(f"row_data_prevista_plantio_{row_id_raw}") or "").strip()

                    print("row bruto:", row_id_raw, "row limpo:", row_id_key, "raw_value:", raw_value)

                    if not raw_value:
                        per_row_dates[row_id_key] = None
                        continue

                    try:
                        per_row_dates[row_id_key] = py_datetime.datetime.strptime(raw_value, "%d/%m/%Y").date()
                    except ValueError:
                        invalid_rows.append(row_id_key)

                print("per_row_dates:", per_row_dates)

                if invalid_rows:
                    self.message_user(
                        request,
                        f"Existem datas inválidas nas linhas: {', '.join(invalid_rows)}.",
                        level=messages.ERROR
                    )
                else:
                    updated_count = 0

                    for instance in queryset:
                        old_programa = instance.programa
                        old_variedade = instance.variedade

                        final_date = per_row_dates.get(str(instance.pk), None)

                        changed = False

                        if instance.data_prevista_plantio != final_date:
                            print(
                                f"Plantio {instance.pk} alterando data de "
                                f"{instance.data_prevista_plantio} para {final_date}"
                            )
                            instance.data_prevista_plantio = final_date
                            changed = True

                        if clear_prog:
                            if instance.programa is not None or instance.cronograma_programa is not None:
                                instance.programa = None
                                instance.cronograma_programa = None
                                changed = True
                        elif sent_prog and novo_programa:
                            if old_programa != novo_programa:
                                print(
                                    'Programa alterado: ',
                                    'antes =', old_programa.id if old_programa else None,
                                    'depois =', novo_programa.id
                                )
                                instance.programa = novo_programa
                                instance.cronograma_programa = None
                                changed = True

                        if clear_var:
                            if instance.variedade is not None:
                                instance.variedade = None
                                changed = True
                        elif sent_var and nova_variedade:
                            if old_variedade != nova_variedade:
                                print(
                                    'Variedade alterada: ',
                                    'antes =', old_variedade.id if old_variedade else None,
                                    'depois =', nova_variedade.id
                                )
                                instance.variedade = nova_variedade
                                changed = True

                        if changed:
                            instance.save()
                            updated_count += 1

                            if should_update_on_farm:
                                transaction.on_commit(
                                    lambda i=instance: self._enqueue_farmbox_call(
                                        i.id_farmbox,
                                        str(i.data_prevista_plantio) if i.data_prevista_plantio else None,
                                        i.variedade.id_farmbox if i.variedade else None,
                                        i.variedade.cultura.id_farmbox if (i.variedade and i.variedade.cultura) else None,
                                    )
                                )

                    self.message_user(request, f'{updated_count} registros atualizados com sucesso.')
                    return redirect(next_url)
        else:
            form = UpdateDataPrevistaPlantioForm()

        context = dict(
            self.admin_site.each_context(request),
            form=form,
            queryset=queryset,
            total_area_selected=total_area,
            title='Atualizar Data Prevista de Plantio',
            next_url=next_url,
            ids=ids,
        )
        return render(request, 'admin/update_data_prevista.html', context)



    def view_cronograma_programa(self, request, obj_id):
        plantio = get_object_or_404(Plantio, id=obj_id)
        cronograma_raw = plantio.cronograma_programa or []
        cultura_nome = plantio.variedade.cultura.cultura
        variedade_nome = plantio.variedade.variedade
        referer = request.META.get("HTTP_REFERER", "/admin/")

        cronograma = []
        for etapa in cronograma_raw:
            etapa["data_prevista"] = etapa.pop("data prevista", None)
            for p in etapa.get("produtos", []):
                p["quantidade_aplicar"] = ""
                try:
                    dose = float(p.get("dose", 0))
                    p["quantidade_aplicar"] = round(float(plantio.area_colheita) * dose, 3)
                except Exception:
                    pass
            cronograma.append(etapa)

        cronograma.sort(key=lambda x: x.get("dap", -9999))

        context = dict(
            **self.admin_site.each_context(request),
            object=plantio,
            cultura_nome=cultura_nome,
            variedade_nome=variedade_nome,
            cronograma=cronograma,
            title=f"{plantio.talhao}",
            voltar_url=referer
        )
        return render(request, "admin/view_cronograma.html", context)

    @admin.action(description="Colher o Plantio")
    def finalize_plantio(self, request, queryset):
        queryset.update(finalizado_colheita=True)
        cargas = self.total_c_2

        for obj in queryset:
            print("colheita finalizada")

            filtered_list = [x[2] for x in cargas if obj.id == x[0]]
            sorted_list = sorted(filtered_list)
            closed_date = None
            if len(sorted_list) > 0:
                closed_date = sorted_list[0]
            else:
                today = str(py_datetime.datetime.now()).split(" ")[0].strip()
                closed_date = today

            total_filt_list = sum(
                [(x[1] * 60) for x in cargas if obj.id == x[0]]
            )
            prod_scs = None
            value = None
            if obj.finalizado_colheita:
                try:
                    prod = total_filt_list / obj.area_colheita
                    prod_scs = prod / 60
                    value = round(prod_scs, 2)
                    print(value)
                except ZeroDivisionError:
                    value = None

            print("Produtividade ", value)
            print("Data Colheita", closed_date)
            print("id_farmBox", obj.id_farmbox)
            try:
                response = close_plantation_and_productivity(
                    obj.id_farmbox, str(closed_date), str(value)
                )
                print(response)
                resp_obj = json.loads(response.text)
                resp_code = response.status_code
                if int(resp_code) < 300:
                    print('resp obj: , ', resp_obj)
                    str_resp = (
                        f'Alterado no FARMBOX - {resp_obj["farm_name"]} - {resp_obj["name"]} - '
                        f'{resp_obj["harvest_name"]}-{resp_obj["cycle"]} - Produtividade: '
                        f'{resp_obj["productivity"]} - Variedade: {resp_obj["variety_name"]} - '
                        f'Area: {resp_obj["area"]}'
                    )
                    messages.add_message(request, messages.INFO, str_resp)
                if int(resp_code) > 400 and int(resp_code) < 500:
                    print('resp obj: , ', resp_obj)
                    str_resp = f'Erro ao Alterar no FarmBox - {response.status_code} - {response.text}'
                    messages.add_message(request, messages.ERROR, str_resp)
            except Exception as e:
                print("Erro ao alterar os dados no FarmBox")
                messages.add_message(
                    request,
                    messages.ERROR,
                    f"Erro ao salvar os dados no Farmbox: {e}",
                )

    @button(
        change_form=True,
        html_attrs={
            "class": "btn btn-outline-info btn-sm",
        },
    )
    def atualizar_colheita(self, request):
        cache.delete(self.TOTAL_C_2_CACHE_KEY)
        self.message_user(request, "Dados da Colheita Atualizado")
        print("dados atualizados com sucesso!!")
        return HttpResponseRedirectToReferrer(request)

    def get_ordering(self, request):
        return ["data_plantio"]

    def get_queryset(self, request):
        qs = (
            super(PlantioAdmin, self)
            .get_queryset(request)
            .select_related(
                "talhao",
                "safra",
                "ciclo",
                "talhao__fazenda",
                "talhao__fazenda__fazenda",
                "variedade",
                "variedade__cultura",
                "programa",
            )
            .prefetch_related("programa__variedade")
        )

        qs = qs.annotate(
            sort_date=Coalesce("data_plantio", "data_prevista_plantio"),
            is_null_both=Case(
                When(
                    Q(data_plantio__isnull=True) & Q(data_prevista_plantio__isnull=True),
                    then=Value(1),
                ),
                default=Value(0),
                output_field=IntegerField(),
            ),
        ).order_by(
            "is_null_both",
            "sort_date",
            "talhao__id_talhao",
        )

        return qs

    
    def get_search_results(self, request, queryset, search_term):
        ciclos_colheita = CicloAtual.objects.filter(
            nome="Colheita"
        ).values_list("safra", "ciclo")

        ciclos_plantio = CicloAtual.objects.filter(
            nome="Plantio"
        ).values_list("safra", "ciclo")

        negate = False
        term = search_term

        if search_term and search_term.startswith("!"):
            negate = True
            term = search_term[1:].strip()

        if not negate:
            queryset, use_distinct = super().get_search_results(
                request, queryset, term
            )
        else:
            use_distinct = False

        print("request_Path", request.path)

        model_request = request.GET.get("model_name")
        print("model request:", model_request)

        if model_request == "plantioextratoarea":
            filtros_plantio = Q()

            for safra, ciclo in ciclos_plantio:
                filtros_plantio |= Q(
                    safra=safra,
                    ciclo=ciclo,
                )

            if not filtros_plantio:
                return queryset.none(), use_distinct

            queryset = queryset.filter(
                filtros_plantio,
                finalizado_colheita=False,
                plantio_descontinuado=False,
                programa__isnull=False,
            )

            if negate and term:
                q = Q()

                for field in self.search_fields:
                    q |= Q(**{f"{field}__icontains": term})

                queryset = queryset.exclude(q)

            return queryset, use_distinct

        if request.path == "/admin/autocomplete/" and ciclos_colheita.exists():
            filtros_colheita = Q()

            for safra, ciclo in ciclos_colheita:
                filtros_colheita |= Q(
                    safra=safra,
                    ciclo=ciclo,
                )

            queryset = queryset.filter(
                filtros_colheita,
                finalizado_plantio=True,
                finalizado_colheita=False,
                plantio_descontinuado=False,
            )

            if negate and term:
                q = Q()

                for field in self.search_fields:
                    q |= Q(**{f"{field}__icontains": term})

                queryset = queryset.exclude(q)

            return queryset, use_distinct

        if negate and term:
            q = Q()

            for field in self.search_fields:
                q |= Q(**{f"{field}__icontains": term})

            queryset = queryset.exclude(q)

        return queryset, use_distinct


    formfield_overrides = {
        models.JSONField: {
            "widget": JSONEditorWidget(width="200%", height="100vh", mode="tree")
        },
    }

    search_fields = [
        "safra__safra",
        "talhao__id_unico",
        "talhao__fazenda__nome",
        "talhao__fazenda__fazenda__nome",
        "variedade__variedade",
        "variedade__cultura__cultura",
        "finalizado_plantio",
        "finalizado_colheita",
        "area_colheita",
        "area_parcial",
        "data_plantio",
        "programa__nome",
        "id_farmbox",
    ]

    raw_id_fields = ["talhao"]

    list_filter = (
        "safra__safra",
        "ciclo__ciclo",
        "variedade__cultura",
        "ativo",
        ColheitaFilter,
        ColheitaFilterNoProgram,
        "inicializado_plantio",
        "finalizado_plantio",
        "finalizado_colheita",
        "plantio_descontinuado",
        "talhao__fazenda__fazenda",
        "programa__nome",
        "talhao__modulo",
        "variedade",
        "modificado",
        "area_aferida",
        "acompanhamento_medias"
    )

    list_display = (
        "talhao",
        "cronograma_link",
        "cultura_description",
        "variedade_description",
        "safra_description",
        "programa",
        "get_data",
        "area_colheita",
        "get_dap_description",
        "get_data_prev_plantio",
        "get_description_inicializado_plantio",
        "get_description_finalizado_plantio",
        "get_data_prev_col",
        "get_data_prev_col_real",
        "get_description_finalizado_colheita",
        "get_total_colheita_cargas_kg",
        "get_total_prod",
        "get_data_primeira_carga",
        "get_data_ultima_carga",
        "get_total_colheita_cargas",
        "get_dias_ciclo",
        "get_description_descontinuado_plantio",
        "area_aferida",
        "area_parcial",
        "acompanhamento_medias",
        "id_farmbox",
    )

    fieldsets = (
        (
            "Dados",
            {
                "fields": (
                    (
                        "get_data_plantio",
                        "get_dap_description",
                        "get_talhao__id_unico",
                        "id_farmbox",
                        "pk"
                    ),
                    (
                        "talhao",
                        "ativo",
                    ),
                    ("criados", "modificado"),
                )
            },
        ),
        (
            "Plantio",
            {
                "fields": (
                    ("area_aferida",),
                    ("area_planejamento_plantio"),
                    (
                        "area_colheita",
                        "area_parcial",
                    ),
                    ("safra", "ciclo"),
                    ("variedade", "programa"),
                    ("inicializado_plantio"),
                    ("finalizado_plantio", "finalizado_colheita"),
                    (
                        "data_plantio",
                        "data_emergencia",
                    ),
                    ("data_prevista_colheita", "data_prevista_plantio", 'data_prevista_colheita_real'),
                    ("plantio_descontinuado",),
                    ("farmbox_update", "farmbox_update_geometry"),
                    ("acompanhamento_medias",),
                    ("observacao",),
                )
            },
        ),
        ("Programa", {"fields": ("cronograma_programa",)}),
        ("Display Map", {"fields": ("map_centro_id", "map_geo_points")}),
        ("Cronograma Previsto", {"fields": ("get_cronograma_programa",)}),
    )

    readonly_fields = (
        "get_cronograma_programa",
        "criados",
        "modificado",
        "get_dap_description",
        "get_data_plantio",
        "get_talhao__id_unico",
        "id_farmbox",
        "pk"
    )

    @admin.display(description="🗓️")
    def cronograma_link(self, obj):
        url = reverse('admin:view_cronograma_programa', args=[obj.id])
        return format_html(
            '<a href="{}" title="Ver Cronograma">🗓️</a>',
            url
        )

    def save_model(self, request, obj, form, change):
        print(obj)
        print(self)
        print("form Plantio")
        print("Valor Atual: ")

        cargas = self.total_c_2

        if form.initial:
            if form.initial["data_plantio"] != obj.data_plantio:
                obj.cronograma_programa = None

            if (
                form.initial["finalizado_colheita"] == False
                and form.instance.finalizado_colheita == True
            ):
                print("Colheita Finalizada")

                filtered_list = [x[2] for x in cargas if obj.id == x[0]]
                sorted_list = sorted(filtered_list)
                closed_date = None
                if len(sorted_list) > 0:
                    closed_date = sorted_list[0]
                else:
                    today = str(py_datetime.datetime.now()).split(" ")[0].strip()
                    closed_date = today

                total_filt_list = sum(
                    [(x[1] * 60) for x in cargas if obj.id == x[0]]
                )
                prod_scs = None
                value = None
                if obj.finalizado_colheita:
                    try:
                        prod = total_filt_list / obj.area_colheita
                        prod_scs = prod / 60
                        value = round(prod_scs, 2)
                        print(value)
                    except ZeroDivisionError:
                        value = None

                print("Produtividade ", value)
                print("Data Colheita", closed_date)
                print("id_farmBox", obj.id_farmbox)
                try:
                    response = close_plantation_and_productivity(
                        obj.id_farmbox, str(closed_date), str(value)
                    )
                    print(response)
                    resp_obj = json.loads(response.text)
                    resp_code = response.status_code
                    if int(resp_code) < 300:
                        print('resp obj: , ', resp_obj)
                        str_resp = (
                            f'Alterado no FARMBOX - {resp_obj["farm_name"]} - {resp_obj["name"]} - '
                            f'{resp_obj["harvest_name"]}-{resp_obj["cycle"]} - Produtividade: '
                            f'{resp_obj["productivity"]} - Variedade: {resp_obj["variety_name"]} - '
                            f'Area: {resp_obj["area"]}'
                        )
                        messages.add_message(request, messages.INFO, str_resp)
                    if int(resp_code) > 400 and int(resp_code) < 500:
                        print('resp obj: , ', resp_obj)
                        str_resp = f'Erro ao Alterar no FarmBox - {response.status_code} - {response.text}'
                        messages.add_message(request, messages.ERROR, str_resp)
                except Exception as e:
                    print("Erro ao alterar os dados no FarmBox")
                    messages.add_message(
                        request,
                        messages.ERROR,
                        f"Erro ao salvar os dados no Farmbox: {e}",
                    )

            if form.initial['plantio_descontinuado'] == False and form.instance.plantio_descontinuado == True:
                print('valor foi alterado para descontinuado')
                PlantioExtratoArea.objects.filter(plantio=obj.pk).update(ativo=False)

        form.save()

    def get_readonly_fields(self, request, obj=None):
        if obj == None:
            return self.readonly_fields
        if obj and obj.programa is None:
            return self.readonly_fields
        if obj and obj.programa.ativo == True:
            return self.readonly_fields
        return self.readonly_fields + ("programa",)

    ordering = ("data_plantio",)

    def get_area_parcial(self, obj):
        if obj.finalizado_colheita:
            return " - "
        else:
            return obj.area_parcial
    get_area_parcial.short_description = "Area  Parcial"

    def get_data_primeira_carga(self, obj):
        cargas = self.total_c_2
        filtered_list = [x[2] for x in cargas if obj.id == x[0]]
        sorted_list = sorted(filtered_list)
        if len(sorted_list) > 0:
            return date_format(
                sorted_list[0], format="SHORT_DATE_FORMAT", use_l10n=True
            )
        else:
            return "-"
    get_data_primeira_carga.short_description = "1ª Carga"

    def get_data_ultima_carga(self, obj):
        cargas = self.total_c_2
        filtered_list = [x[2] for x in cargas if obj.id == x[0]]
        sorted_list = sorted(filtered_list)
        if len(sorted_list) > 0:
            return date_format(
                sorted_list[-1], format="SHORT_DATE_FORMAT", use_l10n=True
            )
        else:
            return "-"
    get_data_ultima_carga.short_description = "últ. Carga"

    def get_total_colheita_cargas(self, obj):
        cargas = self.total_c_2
        filtered_list = [x[1] for x in cargas if obj.id == x[0]]
        return len(filtered_list)
    get_total_colheita_cargas.short_description = "Cargas"

    def get_total_colheita_cargas_kg(self, obj):
        cargas = self.total_c_2
        filtered_list = [(x[1] * 60) for x in cargas if obj.id == x[0]]
        peso_total = sum(filtered_list) if sum(filtered_list) > 0 else " - "
        return peso_total
    get_total_colheita_cargas_kg.short_description = "Peso Carr."

    def get_total_prod(self, obj):
        cargas = self.total_c_2
        total_filt_list = sum([(x[1] * 60) for x in cargas if obj.id == x[0]])
        prod_scs = None
        if obj.finalizado_colheita:
            try:
                prod = total_filt_list / obj.area_colheita
                prod_scs = prod / 60
                return f"{localize(round(prod_scs,2))} Scs/ha"
            except ZeroDivisionError:
                value = float("Inf")
        if obj.area_parcial:
            try:
                prod = total_filt_list / obj.area_parcial
                prod_scs = prod / 60
            except ZeroDivisionError:
                value = float("Inf")
        if prod_scs:
            return f"{localize(round(prod_scs,2))} Scs/ha"
        if obj.area_parcial != None and obj.area_parcial > 0 and total_filt_list == 0:
            return 0
        else:
            return " - "
    get_total_prod.short_description = "Produtividade"

    def get_talhao__id_unico(self, obj):
        return obj.talhao.id_unico
    get_talhao__id_unico.short_description = "ID Talhao"

    def get_cronograma_programa(self, obj=None):
        result = ""
        if obj and obj.get_cronograma_programa:
            result = json.dumps(
                obj.get_cronograma_programa,
                indent=4,
                sort_keys=True,
                cls=DjangoJSONEncoder,
            )
            result_str = f"<pre>{result}</pre>"
            result = mark_safe(result_str)
        return result
    get_cronograma_programa.short_description = "Programações"

    def get_data_plantio(self, obj):
        if obj.data_plantio:
            return date_format(
                obj.data_plantio, format="SHORT_DATE_FORMAT", use_l10n=True
            )
        else:
            return " - "
    get_data_plantio.short_description = "Data Plantio "

    def get_dias_ciclo(self, obj):
        if obj.variedade:
            return obj.variedade.dias_ciclo
        else:
            return "Não Planejado"
    get_dias_ciclo.short_description = "Ciclo "

    def get_dap_description(self, obj):
        return obj.get_dap
    get_dap_description.short_description = "DAP "

    def get_description_descontinuado_plantio(self, obj):
        return obj.plantio_descontinuado
    get_description_descontinuado_plantio.boolean = True
    get_description_descontinuado_plantio.short_description = "Interrom? "

    def get_description_inicializado_plantio(self, obj):
        return obj.inicializado_plantio
    get_description_inicializado_plantio.boolean = True
    get_description_inicializado_plantio.short_description = "Start Plantio"

    def get_description_finalizado_plantio(self, obj):
        return obj.finalizado_plantio
    get_description_finalizado_plantio.boolean = True
    get_description_finalizado_plantio.short_description = "End Plantio"

    def get_description_finalizado_colheita(self, obj):
        return obj.finalizado_colheita
    get_description_finalizado_colheita.boolean = True
    get_description_finalizado_colheita.short_description = "Colheita"

    def get_data(self, obj):
        if obj.data_plantio:
            return date_format(
                obj.data_plantio, format="SHORT_DATE_FORMAT", use_l10n=True
            )
        else:
            return " - "
    get_data.short_description = "Data Plantio"

    def get_data_prev_col(self, obj):
        if obj.data_plantio and obj.variedade:
            prev_date_delta = timedelta(
                obj.variedade.dias_ciclo + obj.variedade.dias_germinacao
            )
            prev_date_final = obj.data_plantio + prev_date_delta
            return date_format(
                prev_date_final, format="SHORT_DATE_FORMAT", use_l10n=True
            )
        else:
            return " - "
    get_data_prev_col.short_description = "Data Prev. Col."

    def get_data_prev_col_real(self, obj):
        if obj.data_prevista_colheita_real:
            return date_format(
                obj.data_prevista_colheita_real, format="SHORT_DATE_FORMAT", use_l10n=True
            )
        else:
            return " - "
    get_data_prev_col_real.short_description = "Data Prev. Col. Real"

    def get_data_prev_plantio(self, obj):
        if obj.data_prevista_plantio and obj.variedade:
            return date_format(
                obj.data_prevista_plantio, format="SHORT_DATE_FORMAT", use_l10n=True
            )
        else:
            return " - "
    get_data_prev_plantio.short_description = "Data Prev. Plantio"

    def variedade_description(self, obj):
        if obj.variedade:
            variedade = (
                obj.variedade.nome_fantasia if obj.variedade.nome_fantasia else "-"
            )
        else:
            variedade = "Não Planejado"
        return variedade
    variedade_description.short_description = "Variedade"

    def cultura_description(self, obj):
        if obj.variedade is not None:
            cultura = (
                obj.variedade.cultura.cultura if obj.variedade.cultura.cultura else "-"
            )
            cultura_url = None
            if cultura == "Soja":
                cultura_url = "soy"
            if cultura == "Feijão":
                cultura_url = "beans2"
            if cultura == "Milho":
                cultura_url = "corn"
            if cultura == "Arroz":
                cultura_url = "rice"
            image_url = None
            if cultura_url is not None:
                image_url = f"/static/images/icons/{cultura_url}.png"
            if image_url is not None:
                return format_html(
                    f'<img style="width: 20px; height: 20px; text-align: center"  src="{image_url}">'
                )
        else:
            cultura = "Não Planejado"
        return cultura
    cultura_description.short_description = "Cultura"

    def safra_description(self, obj):
        return f"{obj.safra.safra} - {obj.ciclo.ciclo}"
    safra_description.short_description = "Safra"

    def check_var_on_programa_list(self, obj):
        if obj.programa and obj.variedade:
            ins_in_programa = obj.programa.variedade.filter(pk=obj.variedade.pk).exists()
            return ins_in_programa
    check_var_on_programa_list.boolean = True
    check_var_on_programa_list.short_description = "Variedade / Programa"
    

def export_cargas(modeladmin, request, queryset):
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="Cargas.csv"'
    response.write(codecs.BOM_UTF8)
    writer = csv.writer(response, delimiter=";")
    writer.writerow(
        [
            "Romaneio",
            "Data",
            "Ticket",
            "OP",
            "Origem",
            "Origem - Projeto",
            "Destino",
            "Parcela",
            "Safra",
            "Ciclo",
            "Variedade",
            "Cultura",
            "Placa",
            "Motorista",
            "Peso Tara",
            "Peso Bruto",
            "Peso",
            "Umidade",
            "Desc. Umidade",
            "Impureza",
            "Desc. Impureza",
            "Limpo e Seco",
            "Bandinha",
            "Desc. Bandinha",
            "Peso Liquido",
            "Peso Líquido Scs",
            "Nota Fiscal",
            "id FarmTruck"
        ]
    )
    cargas = queryset.values_list(
        "romaneio",
        "data_colheita",
        "ticket",
        "op",
        "plantio__talhao__fazenda__fazenda__nome",
        "plantio__talhao__fazenda__nome",
        "deposito__nome_fantasia",
        "plantio__talhao__id_talhao",
        "plantio__safra__safra",
        "plantio__ciclo__ciclo",
        "plantio__variedade__variedade",
        "plantio__variedade__cultura__cultura",
        "placa",
        "motorista",
        "peso_tara",
        "peso_bruto",
        "umidade",
        "desconto_umidade",
        "impureza",
        "desconto_impureza",
        "peso_scs_limpo_e_seco",
        "bandinha",
        "desconto_bandinha",
        "peso_liquido",
        "nota_fiscal",
        "id_farmtruck"
        
    )
    for carga in cargas:
        cargas_detail = list(carga)
        # cargas_detail[16] = str(carga[16]).replace(".", ",")
        # cargas_detail[17] = str(carga[17]).replace(".", ",")
        cargas_detail[16] = 0 if carga[16] == None else str(carga[16]).replace(".", ",")
        cargas_detail[17] = 0 if carga[17] == None else str(carga[17]).replace(".", ",")
        cargas_detail[18] = 0 if carga[18] == None else str(carga[18]).replace(".", ",")
        cargas_detail[19] = 0 if carga[19] == None else str(carga[19]).replace(".", ",")
        cargas_detail[20] = 0 if carga[20] == None else str(carga[20]).replace(".", ",")
        cargas_detail[21] = 0 if carga[21] == None else str(carga[21]).replace(".", ",")
        cargas_detail[22] = 0 if carga[22] == None else str(carga[22]).replace(".", ",")
        cargas_detail[23] = 0 if carga[23] == None else str(carga[23]).replace(".", ",")
        peso = cargas_detail[15] - cargas_detail[14]
        cargas_detail.insert(16, peso)
        cargas_detail.insert(
            25,
            str(round((float(cargas_detail[24].replace(",", ".")) / 60), 2)).replace(
                ".", ","
            ),
        )
        carga = tuple(cargas_detail)
        writer.writerow(carga)
    return response


export_cargas.short_description = "Export to csv"


class SomeModelForm(forms.Form):
    csv_file = forms.FileField(required=False, label="please select a file")
    

class UmidadeInformadaFilter(admin.SimpleListFilter):
    title = "Umidade"
    parameter_name = "umidade_status"

    def lookups(self, request, model_admin):
        return (
            ("sem", "Sem umidade"),
            ("com", "Com umidade"),
        )

    def queryset(self, request, queryset):
        if self.value() == "sem":
            return queryset.filter(
                Q(umidade__isnull=True) |
                Q(umidade=0)
            )

        if self.value() == "com":
            return (
                queryset
                .filter(umidade__isnull=False)
                .exclude(umidade=0)
            )

        return queryset


class ImpurezaInformadaFilter(admin.SimpleListFilter):
    title = "Impureza"
    parameter_name = "impureza_status"

    def lookups(self, request, model_admin):
        return (
            ("sem", "Sem impureza"),
            ("com", "Com impureza"),
        )

    def queryset(self, request, queryset):
        if self.value() == "sem":
            return queryset.filter(
                Q(impureza__isnull=True) |
                Q(impureza=0)
            )

        if self.value() == "com":
            return (
                queryset
                .filter(impureza__isnull=False)
                .exclude(impureza=0)
            )

        return queryset


@admin.register(Colheita)
class ColheitaAdmin(admin.ModelAdmin):
    autocomplete_fields = ["plantio"]
    change_list_template = "admin/change_list_colheita.html"
    actions = [export_cargas,'duplicar_registro']
    class Media:
        js = ('admin/js/colapsar-observacao.js',)

    def get_urls(self):
        urls = super().get_urls()
        # my_urls = [path(r"^upload_csv/$", self.upload_csv, name="upload_csv")]
        my_urls = [
            path("upload_csv/", self.upload_csv, name="upload_csv"),
            path('<pk>/duplicate/', self.admin_site.admin_view(self.duplicate_view), name='colheita_duplicate'),
            ]

        return my_urls + urls

    urls = property(get_urls)
    
    def duplicar_registro(self, request, queryset):
        # só permite duplicar 1 por vez, mas pode adaptar pra múltiplos
        obj = queryset.first()
        return redirect(f'./{obj.pk}/duplicate/')

    duplicar_registro.short_description = "Duplicar registro selecionado"

    def duplicate_view(self, request, pk):
        obj = self.get_object(request, pk)
        initial_pairs = []

        for field in obj._meta.fields:
            # campos que NÃO queremos copiar
            if field.name in ['id', 'pk', 'plantio']:
                continue
            if getattr(field, 'auto_now', False) or getattr(field, 'auto_now_add', False):
                continue

            # ForeignKey precisa usar o <field>_id
            if isinstance(field, models.ForeignKey):
                value = getattr(obj, f"{field.name}_id")
                if value:
                    initial_pairs.append(f"{field.name}={value}")
                continue
            
            # DateField
            if isinstance(field, models.DateField):
                value = getattr(obj, field.name)
                if value:
                    formatted = value.strftime('%d/%m/%Y')
                    initial_pairs.append(f"{field.name}={formatted}")
                continue  # << já tratou, pula pro próximo campo

            # Qualquer outro campo
            value = getattr(obj, field.name)
            if value is not None:
                initial_pairs.append(f"{field.name}={value}")

        initial_data = "&".join(initial_pairs)
        return redirect(f"../../add/?{initial_data}")

    def get_queryset(self, request):
        return (
            super(ColheitaAdmin, self)
            .get_queryset(request)
            .select_related(
                "plantio",
                "deposito",
                "plantio__talhao",
                "plantio__talhao__fazenda",
                "plantio__variedade",
                "plantio__variedade__cultura",
                "plantio__safra",
                "plantio__ciclo",
            )
        )


    fieldsets = (
        (
            "Dados",
            {
                "fields": (
                    ("ativo", "id_farmtruck"),
                    ("criados", "modificado"),
                )
            },
        ),
        (
            "Carga",
            {
                "fields": (
                    ("plantio", "deposito"),
                    ("data_colheita", "romaneio"),
                    ("placa", "motorista"),
                    ("ticket", "op", 'nota_fiscal'),
                    ("peso_tara", "peso_bruto"),
                    ("get_peso_liquido", 'peso_scs_liquido'),
                    ("peso_liquido", "peso_scs_limpo_e_seco"),
                )
            },
        ),
        (
            "Descontos",
            {
                "fields": (
                    ("umidade", "desconto_umidade"),
                    ("impureza", "desconto_impureza"),
                    # ("bandinha", "desconto_bandinha"),
                )
            },
        ),
        ("Observações", {
            "fields": (("observacao",)),
            "classes": ["collapse"],  # Força lista
            }),
    )

    list_display = (
        "romaneio",
        "get_data_colheita",
        "get_placa",
        # "get_nome_motorista",
        "get_plantio_cultura",
        "get_plantio_variedade",
        "get_projeto_origem",
        "get_projeto_parcela",
        "get_nome_fantasia",
        "ticket",
        "peso_bruto",
        "peso_tara",
        "get_peso_liquido",
        "get_umidade",
        "get_desconto_umidade",
        "get_impureza",
        "desconto_impureza",
        # "peso_scs_limpo_e_seco",
        # "bandinha",
        # "desconto_bandinha",
        "peso_liquido",
        "peso_scs_liquido",
        "nota_fiscal"
    )

    # raw_id_fields = ["plantio"]

    readonly_fields = (
        "peso_liquido",
        "peso_scs_limpo_e_seco",
        "peso_scs_liquido",
        "desconto_umidade",
        "desconto_impureza",
        "desconto_bandinha",
        "criados",
        "modificado",
        "id_farmtruck",
        "get_peso_liquido"
    )

    search_fields = [
        "romaneio",
        "placa",
        "ticket",
        "nota_fiscal",
        "motorista",
        "deposito__nome_fantasia",
        "plantio__talhao__id_unico",
        "plantio__talhao__fazenda__nome",
        "plantio__talhao__fazenda__fazenda__nome",
        "plantio__variedade__variedade",
        "plantio__variedade__cultura__cultura",
    ]

    list_filter = (
        UmidadeInformadaFilter,
        ImpurezaInformadaFilter,

        "plantio__safra__safra",
        "plantio__ciclo__ciclo",
        "deposito__nome",
        "plantio__talhao__fazenda__nome",
        "plantio__variedade__variedade",
    )

    ordering = ("-data_colheita", "-romaneio")

    def upload_csv(self, request):
        if request.method == "POST":
            start_time = time.time()
            user_id = Token.objects.get(user=request.user)
            form = SomeModelForm(request.POST, request.FILES)
            if form.is_valid():
                data_file = request.FILES["csv_file"]
                data_json = json.load(data_file)
                request_start = time.time()
                
                print('startTime: ', request_start)
                
                resp = save_from_protheus_logic(data_json, user_id)
                request_end = time.time()
                print(f"Tempo da requisição: {round(request_end - request_start, 2)} segundos")
                includes = resp["data"]["includes"]
                not_includes = resp["data"]["notincludes"]
                failed_loads = resp["failed_load"]
                success_loads = resp["success_load"]
                if includes > 0:
                    msg = f"{includes} Cargas incuídas com Sucesso"
                    messages.add_message(request, messages.SUCCESS, msg)
                    success_format = list(
                        map(
                            lambda x: f"{x['romaneio']} - Ticket: {x['ticket']} - {x['projeto']}: {x['parcela']}",
                            success_loads,
                        )
                    )
                    for success in success_format:
                        messages.add_message(
                            request, messages.SUCCESS, mark_safe(success)
                        )
                if not_includes > 0:
                    msg = f"{not_includes} Cargas não incluídas"
                    failed_format = list(
                        map(
                            lambda x: f"Romaneio: {x['romaneio']} - {x['projeto']}: {x['parcela']} - Ticket: {x['ticket']} <br/> {x['error']}",
                            failed_loads,
                        )
                    )
                    messages.add_message(request, messages.WARNING, msg)
                    for failed, item in zip(failed_format, failed_loads):
                        if item['error'] == "ID NAO ENCONTRADO":
                            print('estamos entrando aqui')
                            messages.add_message(request, messages.WARNING, mark_safe(failed))  # amarelo
                        else:
                            messages.add_message(request, messages.ERROR, mark_safe(failed))  # vermelho
            # Fim da contagem de tempo
            end_time = time.time()

            # Tempo total em segundos
            total_time = end_time - start_time
            print(f"Tempo total: {total_time:.2f} segundos")
            
        return HttpResponseRedirect(request.META.get('HTTP_REFERER', '/admin/'))

    # def changelist_view(self, *args, **kwargs):
    #     view = super().changelist_view(*args, **kwargs)
    #     print(self)
    #     # view.context_data["submit_csv_form"] = SomeModelForm
    #     return view

    def get_umidade(self, obj):
        if obj.umidade is None:
            return " - "

        if obj.umidade == 0:
            return format_html(
                '<span style="color: #dc2626; font-weight: 700;">{}</span>',
                obj.umidade,
            )

        return obj.umidade

    get_umidade.short_description = "Umidade"
    get_umidade.admin_order_field = "umidade"


    def get_impureza(self, obj):
        if obj.impureza is None:
            return " - "

        if obj.impureza == 0:
            return format_html(
                '<span style="color: #dc2626; font-weight: 700;">{}</span>',
                obj.impureza,
            )

        return obj.impureza

    get_impureza.short_description = "Impureza"
    get_impureza.admin_order_field = "impureza"
    
    def get_desconto_umidade(self, obj):
        if obj.umidade and obj.umidade > 0 :
            return obj.desconto_umidade
        else:
            return " - "
    get_desconto_umidade.short_description = "Desc. Umidade"
    
    def get_peso_liquido(self, obj):
        if obj.peso_bruto is not None and obj.peso_tara is not None:
            return obj.peso_bruto - obj.peso_tara
        else:
            return " - "

    get_peso_liquido.short_description = "Peso"

    def get_data_colheita(self, obj):
        if obj.data_colheita:
            return date_format(
                obj.data_colheita, format="SHORT_DATE_FORMAT", use_l10n=True
            )
        else:
            return " - "

    get_data_colheita.short_description = "Data"

    def get_nome_fantasia(self, obj):
        return obj.deposito.nome_fantasia

    get_nome_fantasia.short_description = "Depósito"

    def get_nome_motorista(self, obj):
        return obj.motorista.upper()

    get_nome_motorista.short_description = "Motorista"

    def get_placa(self, obj):
        return f"{obj.placa[0:3]}-{obj.placa[3:]}"

    get_placa.short_description = "Placa"

    def get_projeto_origem(self, obj):
        if "Projeto" in obj.plantio.talhao.fazenda.nome:
            return obj.plantio.talhao.fazenda.nome.split("Projeto")[-1]
        else:
            return obj.plantio.talhao.fazenda.nome

    get_projeto_origem.short_description = "Origem"

    def get_plantio_cultura(self, obj):
        if obj.plantio.variedade is not None:
            cultura = (
                obj.plantio.variedade.cultura.cultura
                if obj.plantio.variedade.cultura.cultura
                else "-"
            )
            cultura_url = None
            if cultura == "Soja":
                cultura_url = "soy"
            if cultura == "Feijão":
                cultura_url = "beans2"
            if cultura == "Arroz":
                cultura_url = "rice"
            if cultura == "Milho":
                cultura_url = "corn"
            image_url = None
            if cultura_url is not None:
                image_url = f"/static/images/icons/{cultura_url}.png"
            if image_url is not None:
                return format_html(
                    f'<img style="width: 20px; height: 20px; text-align: center"  src="{image_url}">'
                )
        else:
            cultura = "Não Planejado"
        return cultura

    get_plantio_cultura.short_description = "Cultura"

    def get_plantio_variedade(self, obj):
        return obj.plantio.variedade.variedade

    get_plantio_variedade.short_description = "Variedade"

    def get_projeto_parcela(self, obj):
        return obj.plantio.talhao.id_talhao

    get_projeto_parcela.short_description = "Parcela"

    # def talhao_description(self, obj):
    #     return obj.plantio.talhao.id_talhao
    #     talhao_description.short_description = "Talhao"

    # def deposito_abrev(self, obj):
    #     if "(" in obj.deposito.nome or ")" in obj.deposito.nome:
    #         return obj.deposito.nome.replace("(", "").replace(")", "")
    #     else:
    #         return obj.deposito.nome

    # deposito_abrev.short_description = "CPF/CNPJ"


@admin.register(Programa)
class ProgramaAdmin(admin.ModelAdmin):
    
    form = ProgramaAdminForm
    
                    
    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not change:
            # Só executa na criação
            duplicar = form.cleaned_data.get("duplicar")
            keep_price = form.cleaned_data.get("keep_price")
            print('keep price', keep_price)
            old_program = form.cleaned_data.get("programa_base")

            if duplicar and old_program:
                print("Programa base:", old_program)
                print("Novo programa (obj):", obj)
                # Aqui você chama sua função de duplicar passando os modelos
                try:
                    print('aqui vamos tentar Duplicar o Prgorama')
                    duplicate_existing_operations_program_and_applications(old_program, obj, Operacao, Aplicacao , keep_price)
                    self.message_user(request, "Programa duplicado com sucesso.", messages.SUCCESS)
                except Exception as e:
                    self.message_user(request, f"Erro ao duplicar programa: {e}", messages.ERROR)
                    
    def get_queryset(self, request):
        return (
            super(ProgramaAdmin, self)
            .get_queryset(request)
            .select_related("safra", "ciclo")
        )

    show_full_result_count = False
    readonly_fields = ["modificado"]
    filter_horizontal = ('variedade',)  # Field name

    def get_fieldsets(self, request, obj=None):
        fieldsets = list(super().get_fieldsets(request, obj))
        if obj:  # Está editando, não criando
            # Remove a seção que tem 'duplicar'
            fieldsets = [
                fs for fs in fieldsets if 'duplicar' not in str(fs)
            ]
        return fieldsets

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        if obj:
            # Nunca incluir campos que só existem na criação
            if 'duplicar' in readonly:
                readonly.remove('duplicar')
            if 'programa_base' in readonly:
                readonly.remove('programa_base')
        return readonly
    inlines = [EstagiosProgramaInline]
    list_display = (
        "nome",
        "safra_description",
        "versao",
        "start_date_description",
        "end_date_description",
        "ativo",
    )

    search_fields = [
        "nome",
    ]

    list_filter = ("safra__safra", "ciclo__ciclo", "ativo")

    ordering = ("safra", "ciclo")

    fieldsets = [
        (
            "Duplicando o Programa",
            {
                "fields": (
                    ("duplicar", "programa_base", 'keep_price'),  
                )
            },
        ),
        (
            "Dados",
            {
                "fields": (
                    ("ativo", "modificado"),
                    ("nome", "nome_fantasia"),
                    ("safra", "ciclo"),
                    ("cultura"),
                    ("programa_por_data", "programa_por_estagio"),
                    ("start_date", "end_date"),
                    ("variedade"),
                    ("versao"),
                )
            },
        )
    ]
    
    class Media:
        js = [
            "admin/js/vendor/jquery/jquery.js",
            "admin/js/vendor/select2/select2.full.js",
            "admin/js/core.js",
        ]
        css = {
            "all": [
                "admin/css/switch_toggle.css",
                "admin/css/vendor/select2/select2.css",
                "admin/css/widgets.css",
            ]
        }

    def safra_description(self, obj):
        return f"{obj.safra.safra} - {obj.ciclo.ciclo}"

    safra_description.short_description = "Safra"

    def start_date_description(self, obj):
        if obj.start_date:
            return date_format(
                obj.start_date, format="SHORT_DATE_FORMAT", use_l10n=True
            )
        else:
            return " - "

    start_date_description.short_description = "Start Plantio"

    def end_date_description(self, obj):
        if obj.end_date:
            return date_format(obj.end_date, format="SHORT_DATE_FORMAT", use_l10n=True)
        else:
            return " - "

    end_date_description.short_description = "End Plantio"

def format_brl(valor):
    if not valor:
        return ' - '
    """Formata um Decimal/float como R$ em estilo brasileiro."""
    valor = valor or Decimal("0.00")
    return f"{valor:,.2f}".replace(",", "v").replace(".", ",").replace("v", ".")

def export_programa(modeladmin, request, queryset):
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="Programas.csv"'
    response.write(codecs.BOM_UTF8)
    writer = csv.writer(response, delimiter=";")

    # Cabeçalhos da planilha
    writer.writerow(
        [
            "Programa",
            "Cultura",
            "Estagio",
            "Defensivo",
            "Tipo",
            "Dose",
            "Unidade Medida",
            "id Farmbox",
            "Dap",
            "Safra",
            "Ciclo",
            "Ativo",
            "Preço",
            "Moeda",
            "Valor Final",
            "Valor Aplicação",
            "Cotação Usada (se USD)",
        ]
    )

    operacoes = (
        queryset.values_list(
            "operacao__programa__nome",
            "operacao__programa__cultura__cultura",
            "operacao__estagio",
            "defensivo__produto",
            "defensivo__tipo",
            "dose",
            "defensivo__unidade_medida",
            "defensivo__id_farmbox",
            "operacao__prazo_dap",
            "operacao__programa__safra__safra",
            "operacao__programa__ciclo__ciclo",
            "ativo",
            "preco",
            "moeda",
            "valor_final",
            "valor_aplicacao",
        )
        .order_by("operacao__prazo_dap", "defensivo__tipo", "defensivo__produto")
        .filter(ativo=True, operacao__ativo=True)
    )

    for op in operacoes:
        op = list(op)

        # Extrair valores relevantes para cálculo
        preco = op[12] or Decimal("0")
        moeda = op[13]
        valor_final = op[14] or Decimal("0")

        # Dose como string com vírgula
        op[5] = "0" if op[5] is None else str(op[5]).replace(".", ",")

        # Formatar valores
        op[12] = format_brl(preco)
        op[14] = format_brl(valor_final)
        op[15] = format_brl(op[15])  # valor_aplicacao

        # Calcular cotação usada
        if moeda == "USD" and preco:
            try:
                cotacao = valor_final / preco
                cotacao_formatado = f"{cotacao:.4f}".replace(".", ",")
            except DivisionByZero:
                cotacao_formatado = ""
        else:
            cotacao_formatado = ""

        op.append(cotacao_formatado)

        writer.writerow(op)

    return response


export_programa.short_description = "Exportar para CSV"

def is_valid_uuid(val):
    try:
        UUID(str(val))
        return True
    except ValueError:
        return False



# =========================================================
# ✅ MAQUINA ADMIN (completo)
# =========================================================
@admin.register(Maquina)
class MaquinaAdmin(admin.ModelAdmin):
    save_on_top = True
    show_full_result_count = False
    list_per_page = 50
    date_hierarchy = "modificado"

    # performance
    list_select_related = ("fazenda",)

    # UX
    list_display = (
        "nome",
        "tipo",
        "referencia",
        "patrimonio",
        "chassi",
        "get_fazenda",
        "ativo",
        "modificado",
    )

    list_filter = (
        "tipo",
        "ativo",
        "fazenda",
        "modificado",
    )

    search_fields = (
        "nome",
        "tipo",
        "referencia",
        "patrimonio",
        "chassi",
        "fazenda__nome",
    )

    ordering = ("nome",)

    # se FazendaAdmin tiver search_fields, autocomplete fica ótimo
    autocomplete_fields = ("fazenda",)

    fieldsets = (
        ("Identificação", {
            "fields": ("nome", "tipo", "ativo"),
        }),
        ("Referências", {
            "fields": ("referencia", "patrimonio", "chassi"),
        }),
        ("Localização (opcional)", {
            "fields": ("fazenda",),
            "description": "Use para mapear onde a máquina normalmente fica. Pode deixar em branco.",
        }),
        ("Observações", {
            "fields": ("observacao",),
        }),
        ("Auditoria", {
            "fields": ("criados", "modificado"),
        }),
    )

    readonly_fields = ("criados", "modificado")

    actions = ("marcar_ativo", "marcar_inativo")

    @admin.action(description="Marcar selecionadas como ATIVAS")
    def marcar_ativo(self, request, queryset):
        n = queryset.update(ativo=True)
        self.message_user(
            request,
            f"{n} máquina(s) marcada(s) como ativa(s).",
            level=messages.SUCCESS,
        )

    @admin.action(description="Marcar selecionadas como INATIVAS")
    def marcar_inativo(self, request, queryset):
        n = queryset.update(ativo=False)
        self.message_user(
            request,
            f"{n} máquina(s) marcada(s) como inativa(s).",
            level=messages.WARNING,
        )

    def get_fazenda(self, obj):
        return obj.fazenda.nome if obj.fazenda else "—"
    get_fazenda.short_description = "Fazenda"
    
    
# =========================================================
# ✅ OPERACAO ADMIN (ajustada p/ máquina)
# =========================================================
@admin.register(Operacao)
class OperacaoAdmin(admin.ModelAdmin):

    class Media:
        css = {
            "all": ("admin/css/highlight_deleted_inlines.css",)
        }
        js = (
            "admin/js/highlight_deleted_inlines.js",
            "https://cdn.jsdelivr.net/npm/sweetalert2@11",
        )

    show_full_result_count = False
    save_on_top = True
    list_per_page = 50
    date_hierarchy = "modificado"

    inlines = [AplicacoesProgramaInline]

    # ✅ melhora performance do changelist (evita N+1)
    list_select_related = (
        "programa",
        "programa__cultura",
        "maquina",
        "maquina__fazenda",
    )

    # ✅ autocomplete pra programa e máquina (bom demais no admin)
    autocomplete_fields = ("programa", "maquina")

    # ✅ inclui máquina nas buscas
    search_fields = [
        "programa__nome",
        "programa__nome_fantasia",
        "programa__cultura__cultura",
        "estagio",
        "obs",
        "observacao",
        "maquina__nome",
        "maquina__tipo",
        "maquina__referencia",
        "maquina__patrimonio",
        "maquina__chassi",
        "maquina__fazenda__nome",
    ]

    list_display = (
        "estagio",
        "programa",
        "get_prazo_dap",
        "get_cultura_description",
        "get_maquina_display",
        "get_obs_description",
        "ativo",
    )

    list_filter = [
        ProgramaFilter,
        "programa__safra",
        "programa__ciclo",
        "maquina",
        "maquina__tipo",
        "modificado",
        "ativo",
    ]

    ordering = (
        "programa",
        "prazo_dap",
    )

    fieldsets = (
        ("Programa / Estágio", {
            "fields": ("programa", "estagio", "operacao_numero", "ativo"),
        }),
        ("Prazos", {
            "fields": ("prazo_dap", "prazo_emergencia", "base_dap", "base_emergencia"),
        }),
        ("Base operação anterior", {
            "fields": ("base_operacao_anterior", "dias_base_operacao_anterior"),
        }),
        ("Máquina (1 por estágio)", {
            "fields": ("maquina",),
            "description": "Opcional. Define qual máquina executa esta operação/estágio.",
        }),
        ("Visual / Observações", {
            "fields": ("map_color", "obs", "observacao"),
        }),
    )

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .filter(programa__ativo=True)
            .select_related("programa", "programa__cultura", "maquina", "maquina__fazenda")
        )

    # =========================
    # THREAD/TASK (mantido, só organizado)
    # =========================
    @staticmethod
    def processar_operacao_em_background(
        task_id,
        programa_id,
        current_op,
        produtos,
        changed_dap,
        newDap,
        nome_estagio_alterado,
        estagio_alterado,
    ):
        print("🔥 ENTROU NA TASK DE OPERAÇÃO/ESTÁGIO", task_id, flush=True)
        print("programa_id:", programa_id, flush=True)
        print("current_op:", current_op, flush=True)
        print("changed_dap:", changed_dap, "newDap:", newDap, flush=True)
        print("nome_estagio_alterado:", nome_estagio_alterado, "estagio_alterado:", estagio_alterado, flush=True)

        close_old_connections()
        task = None
        started_at = timezone.now()

        try:
            task = BackgroundTaskStatus.objects.get(task_id=task_id)
            task.status = "running"

            if hasattr(task, "started_at"):
                task.started_at = started_at

            task.save(
                update_fields=["status"] + (["started_at"] if hasattr(task, "started_at") else [])
            )

            query = Plantio.objects.filter(
                programa_id=programa_id,
                inicializado_plantio=True,
            )

            print("plantios encontrados para atualizar:", query.count(), flush=True)

            admin_form_alter_programa_and_save(
                query,
                current_op,
                produtos,
                changed_dap,
                newDap,
                nome_estagio_alterado,
                estagio_alterado,
            )

            task.status = "done"

            if hasattr(task, "result"):
                task.result = {
                    "ok": True,
                    "programa_id": programa_id,
                    "plantios_processados": query.count(),
                    "current_op": current_op,
                    "changed_dap": changed_dap,
                    "newDap": newDap,
                    "nome_estagio_alterado": nome_estagio_alterado,
                    "estagio_alterado": estagio_alterado,
                }

        except Exception as e:
            print("❌ ERRO NA TASK DE OPERAÇÃO/ESTÁGIO:", str(e), flush=True)

            if task:
                task.status = "failed"

                if hasattr(task, "result"):
                    task.result = {
                        "ok": False,
                        "error": str(e),
                        "programa_id": programa_id,
                    }

        finally:
            if task:
                update_fields = ["status"]

                if hasattr(task, "result"):
                    update_fields.append("result")

                if hasattr(task, "ended_at"):
                    task.ended_at = timezone.now()
                    update_fields.append("ended_at")

                task.save(update_fields=update_fields)

            close_old_connections()
            
            
    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        if request.session.get("executou_task") and "task_id" in request.session:
            task_id = request.session.pop("task_id", None)
            extra_context["task_id"] = task_id
            request.session.pop("executou_task", None)
            request.session.modified = True
        return super().changelist_view(request, extra_context=extra_context)

    # ⚠️ mantém seu padrão: salvar “pai” via save_formset
    def save_model(self, request, obj, form, change):
        # não salva aqui, salva no save_formset
        pass

    def save_formset(self, request, form, formset, change):
        programa_nome = form.instance.programa.nome

        # evita rodar duas tasks ao mesmo tempo pro mesmo programa
        exists_running = BackgroundTaskStatus.objects.filter(
            task_name=programa_nome,
            status__in=["pending", "running"],
        ).exists()
        if exists_running:
            raise ValidationError(
                f"Já existe uma tarefa em andamento para o programa '{programa_nome}'. "
                f"Aguarde a finalização antes de salvar novamente."
            )

        # salva pai + filhos
        form.instance.save()
        formset.save()

        # detecta mudança de DAP
        changed_dap = False
        if form.initial:
            changed_dap = form.initial.get("prazo_dap") != form.instance.prazo_dap
        newDap = form.instance.prazo_dap

        # detecta mudança do nome do estágio
        nome_estagio_alterado = False
        estagio_alterado = ""
        current_op = form.instance.estagio

        if form.initial and "estagio" in form.initial:
            estagio_original = (form.initial.get("estagio") or "").strip()
            estagio_novo = (form.instance.estagio or "").strip()
            if estagio_original and estagio_novo and estagio_original != estagio_novo:
                nome_estagio_alterado = True
                current_op = estagio_original
                estagio_alterado = estagio_novo

        # quando ativo, dispara task de recalcular indices/agenda
        if form.instance.ativo is True:
            query = Aplicacao.objects.select_related("operacao").filter(
                ativo=True,
                operacao=form.instance,
            )
            produtos = [
                {
                    "dose": str(dose_produto.dose),
                    "tipo": dose_produto.defensivo.tipo,
                    "produto": dose_produto.defensivo.produto,
                    "id_farmbox": dose_produto.defensivo.id_farmbox,
                    "formulacao": dose_produto.defensivo.unidade_medida,
                    "quantidade aplicar": "",
                }
                for dose_produto in query
            ]

            current_program = form.instance.programa

            programa_id = current_program.pk

            task_id = str(uuid.uuid4())

            BackgroundTaskStatus.objects.create(
                task_id=task_id,
                task_name=programa_nome,
                status="pending",
            )

            def iniciar_task_operacao():
                Thread(
                    target=self.processar_operacao_em_background,
                    args=(
                        task_id,
                        programa_id,
                        current_op,
                        produtos,
                        changed_dap,
                        newDap,
                        nome_estagio_alterado,
                        estagio_alterado,
                    ),
                    daemon=False,
                ).start()

            transaction.on_commit(iniciar_task_operacao)

            request.session["task_id"] = str(task_id)
            request.session["executou_task"] = True
            request.session.modified = True

        # quando desativa, remove índices
        if form.instance.ativo is False:
            current_op = form.instance.estagio
            current_program = form.instance.programa
            current_query = Plantio.objects.filter(
                programa=current_program,
                inicializado_plantio=True,
            )
            admin_form_remove_index(current_query, current_op)

    # =========================
    # helpers display
    # =========================
    def get_cultura_description(self, obj):
        return obj.programa.cultura.cultura if obj.programa and obj.programa.cultura else "—"
    get_cultura_description.short_description = "Cultura"

    def get_prazo_dap(self, obj):
        return obj.prazo_dap
    get_prazo_dap.short_description = "DAP"

    def get_obs_description(self, obj):
        if obj.observacao or obj.obs:
            base = obj.obs or obj.observacao or ""
            base = str(base)
            return f"{base[:20]}..."
        return " - "
    get_obs_description.short_description = "Obs"

    def get_maquina_display(self, obj):
        if not getattr(obj, "maquina", None):
            return "—"
        if getattr(obj.maquina, "fazenda", None):
            return f"{obj.maquina.nome} ({obj.maquina.fazenda.nome})"
        return obj.maquina.nome
    get_maquina_display.short_description = "Máquina"
@admin.register(AgrofitProduto)
class AgrofitProdutoAdmin(admin.ModelAdmin):
    list_display = ("registro_mapa", "nome_comercial", "ativo", "sincronizado_em")
    list_filter = ("ativo",)
    search_fields = ("registro_mapa", "busca_normalizada")
    readonly_fields = ("registro_mapa", "marcas_comerciais", "busca_normalizada",
                       "dados_completos", "ativo", "sincronizado_em")

    @admin.display(description="Marcas comerciais")
    def nome_comercial(self, obj):
        return " / ".join(obj.marcas_comerciais)

    def get_search_results(self, request, queryset, search_term):
        from .services.agrofit import _normalize
        return super().get_search_results(request, queryset, _normalize(search_term))

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Defensivo)
class DefensivoAdmin(admin.ModelAdmin):
    list_display = ("produto", "tipo", 'id_farmbox', 'unidade_medida')
    # ordering = ["operacao__estagio", "produto"]
    ordering = ["produto"]
    search_fields = ["produto", "tipo", 'id_farmbox']
    list_filter = ("tipo",)
    show_full_result_count = False
    exclude = ('observacao',)  # <-- aqui você informa o campo a excluir


    class Media:
        js = ("admin/js/defensivo_agrofit.js",)
        css = {"all": ("admin/css/defensivo_agrofit.css",)}

    def get_urls(self):
        return [
            path("agrofit/search/", self.admin_site.admin_view(self.agrofit_search),
                 name="diamante_defensivo_agrofit_search"),
        ] + super().get_urls()

    def get_form(self, request, obj=None, change=False, **kwargs):
        form = super().get_form(request, obj, change=change, **kwargs)
        if "produto" in form.base_fields and (
            self.has_add_permission(request) if obj is None else self.has_change_permission(request, obj)
        ):
            form.base_fields["produto"].widget.attrs["data-agrofit-url"] = reverse(
                "admin:diamante_defensivo_agrofit_search", current_app=self.admin_site.name
            )
        return form

    def agrofit_search(self, request):
        from .services.agrofit import AgrofitError, search_products
        if request.method != "GET":
            return JsonResponse({"error": "Método não permitido."}, status=405)
        if not (self.has_add_permission(request) or self.has_change_permission(request)):
            return JsonResponse({"error": "Sem permissão para consultar o Agrofit."}, status=403)
        term = request.GET.get("term", "").strip()
        if len(term) > 100:
            return JsonResponse({"error": "Termo de pesquisa muito longo."}, status=400)
        try:
            if request.GET.get("warmup") == "1":
                return JsonResponse({"ready": AgrofitProduto.objects.filter(ativo=True).exists()})
            results = search_products(term)
        except AgrofitError as exc:
            return JsonResponse({"error": str(exc)}, status=exc.status)
        return JsonResponse({"results": results})


class TipoDefensivoFilter(SimpleListFilter):
    title = "Tipo Defensivo"
    parameter_name = "tipo_defensivo"

    def lookups(self, request, model_admin):
        return (
            ("insumos", "Somente insumos (≠ Operação)"),
            ("operacao", "Somente Operação"),
        )

    def queryset(self, request, queryset):
        if self.value() == "insumos":
            return queryset.exclude(defensivo__tipo="operacao")

        if self.value() == "operacao":
            return queryset.filter(defensivo__tipo="Operação")

        return queryset

def _normalizar_nome_produto(nome):
    return " ".join((nome or "").strip().upper().split())

@admin.register(Aplicacao)
class AplicacaoAdmin(admin.ModelAdmin):
    
  
    @staticmethod
    def processar_substituicao_cronograma_em_background(
        task_id,
        alteracoes,
    ):
        print("🔥 ENTROU NA TASK DE SUBSTITUIÇÃO DO CRONOGRAMA", task_id, flush=True)
        print("Total de alterações recebidas:", len(alteracoes or []), flush=True)
        close_old_connections()
        task = None

        try:
            task = BackgroundTaskStatus.objects.get(task_id=task_id)
            task.status = "running"

            if hasattr(task, "started_at"):
                task.started_at = timezone.now()

            task.save(
                update_fields=["status"] + (["started_at"] if hasattr(task, "started_at") else [])
            )

            admin_instance = AplicacaoAdmin(Aplicacao, admin.site)

            total_plantios_atualizados = 0

            for item in alteracoes:
                produto_origem = Defensivo.objects.filter(pk=item["produto_origem_id"]).first()
                produto_destino = Defensivo.objects.filter(pk=item["produto_destino_id"]).first()

                if not produto_destino:
                    continue

                total_plantios_atualizados += admin_instance._sincronizar_produto_no_cronograma_nao_aplicado(
                    aplicacao_id=item["aplicacao_id"],
                    produto_origem=produto_origem,
                    produto_destino=produto_destino,
                    nova_dose=item.get("nova_dose"),
                    alterar_dose=item.get("alterar_dose", False),
                    zerar_custo=item.get("zerar_custo", False),

                    produto_origem_nome=item.get("produto_origem_nome"),
                    produto_origem_id_farmbox=item.get("produto_origem_id_farmbox"),
                    produto_destino_nome=item.get("produto_destino_nome"),
                    produto_destino_tipo=item.get("produto_destino_tipo"),
                    produto_destino_id_farmbox=item.get("produto_destino_id_farmbox"),
                    produto_destino_formulacao=item.get("produto_destino_formulacao"),
                )

            task.status = "done"

            if hasattr(task, "result"):
                task.result = {
                    "ok": True,
                    "plantios_cronograma_atualizados": total_plantios_atualizados,
                    "alteracoes_processadas": len(alteracoes),
                }

        except Exception as e:
            if task:
                task.status = "failed"
                if hasattr(task, "result"):
                    task.result = {"error": str(e)}

        finally:
            if task:
                update_fields = ["status"]

                if hasattr(task, "result"):
                    update_fields.append("result")

                if hasattr(task, "ended_at"):
                    task.ended_at = timezone.now()
                    update_fields.append("ended_at")

                task.save(update_fields=update_fields)

            close_old_connections()
    def _cronograma_item_ja_aplicado(self, item):
        """
        Detecta se uma etapa/produto do cronograma já foi aplicado.
        Funciona tanto para boolean True quanto para strings comuns vindas do JSON.
        """
        if not isinstance(item, dict):
            return False

        possible_keys = [
            "aplicado",
            "aplicada",
            "finalizado",
            "finalizada",
            "aplicacao_realizada",
            "aplicação realizada",
            "open_on_farm",
            "opened_on_farm",
            "enviado_farmbox",
            "enviado farmbox",
        ]

        for key in possible_keys:
            value = item.get(key)

            if value is True:
                return True

            if isinstance(value, str) and value.strip().lower() in ["true", "sim", "yes", "1"]:
                return True

            if isinstance(value, int) and value == 1:
                return True

        return False
    

    def _normalizar_id_farmbox(self, value):
        if value in [None, ""]:
            return None
        return str(value).strip()


    def _sincronizar_produto_no_cronograma_nao_aplicado(
        self,
        aplicacao_id,
        produto_origem,
        produto_destino,
        nova_dose=None,
        alterar_dose=False,
        zerar_custo=False,
        produto_origem_nome=None,
        produto_origem_id_farmbox=None,
        produto_destino_nome=None,
        produto_destino_tipo=None,
        produto_destino_id_farmbox=None,
        produto_destino_formulacao=None,
    ):
        """
        Atualiza o cronograma_programa salvo no Plantio,
        mas SOMENTE:
        - no programa da aplicação alterada;
        - na etapa/estágio da operação alterada;
        - no produto origem alterado;
        - se a etapa/produto ainda não foi aplicado/enviado.
        """
        app = (
            Aplicacao.objects
            .filter(pk=aplicacao_id)
            .select_related(
                "operacao",
                "operacao__programa",
                "defensivo",
            )
            .first()
        )

        if not app or not app.operacao or not app.operacao.programa_id:
            return 0

        programa_id = app.operacao.programa_id
        estagio_id = app.operacao_id
        estagio_nome = str(app.operacao.estagio or "").strip()

        if not estagio_id and not estagio_nome:
            return 0

        origem_id_farmbox = self._normalizar_id_farmbox(
            produto_origem_id_farmbox
            or (produto_origem.id_farmbox if produto_origem else None)
        )

        origem_nome = _normalizar_nome_produto(
            produto_origem_nome
            or (produto_origem.produto if produto_origem else "")
        )

        plantios = (
            Plantio.objects
            .filter(
                programa_id=programa_id,
                programa__ativo=True,
                cronograma_programa__isnull=False,
            )
            .filter(
                Q(inicializado_plantio=True) | Q(finalizado_plantio=True)
            )
            .select_related("programa")
        )

        plantios_atualizados = 0

        for plantio in plantios:
            cronograma = plantio.cronograma_programa or []

            if not isinstance(cronograma, list):
                continue

            mudou_cronograma = False

            for etapa in cronograma:
                if not isinstance(etapa, dict):
                    continue

                # Se a etapa inteira já foi aplicada/enviada, não altera nada nela.
                if self._cronograma_item_ja_aplicado(etapa):
                    continue

                nome_etapa = str(
                    etapa.get("estagio")
                    or etapa.get("Estagio")
                    or ""
                ).strip()

                etapa_id = etapa.get("estagio_id")

                mesma_etapa = False

                try:
                    mesma_etapa = int(etapa_id) == int(estagio_id)
                except (TypeError, ValueError):
                    mesma_etapa = bool(nome_etapa and nome_etapa == estagio_nome)

                if not mesma_etapa:
                    continue

                produtos = etapa.get("produtos") or []

                if not isinstance(produtos, list):
                    continue

                for produto_json in produtos:
                    if not isinstance(produto_json, dict):
                        continue

                    # Segurança extra caso no futuro o produto individual ganhe flag de aplicado.
                    if self._cronograma_item_ja_aplicado(produto_json):
                        continue

                    produto_json_id = self._normalizar_id_farmbox(
                        produto_json.get("id_farmbox")
                    )

                    produto_json_nome = _normalizar_nome_produto(
                        produto_json.get("produto")
                    )

                    mesmo_produto = False

                    if origem_id_farmbox and produto_json_id:
                        mesmo_produto = origem_id_farmbox == produto_json_id
                    elif origem_nome and produto_json_nome:
                        mesmo_produto = origem_nome == produto_json_nome

                    if not mesmo_produto:
                        continue

                    produto_json["produto"] = produto_destino_nome or produto_destino.produto
                    produto_json["tipo"] = produto_destino_tipo or produto_destino.tipo
                    produto_json["id_farmbox"] = (
                        produto_destino_id_farmbox
                        if produto_destino_id_farmbox not in [None, ""]
                        else produto_destino.id_farmbox
                    )
                    produto_json["formulacao"] = produto_destino_formulacao or produto_destino.unidade_medida

                    if alterar_dose:
                        dose_final = nova_dose
                        produto_json["dose"] = str(dose_final) if dose_final is not None else None

                        try:
                            area = Decimal(str(plantio.area_colheita or 0))
                            dose = Decimal(str(dose_final or 0))
                            quantidade = round(area * dose, 3)
                            produto_json["quantidade aplicar"] = str(quantidade)
                        except Exception:
                            produto_json["quantidade aplicar"] = ""

                    if zerar_custo:
                        produto_json["preco"] = 0
                        produto_json["valor_final"] = 0
                        produto_json["valor_aplicacao"] = 0

                    mudou_cronograma = True

            if mudou_cronograma:
                plantio.cronograma_programa = cronograma
                plantio.save(update_fields=["cronograma_programa", "modificado"])
                plantios_atualizados += 1

        return plantios_atualizados


    actions = [export_programa, "substituir_produto_em_lote", "editar_precos_em_lote"]

    show_full_result_count = False
    autocomplete_fields = ["defensivo", "operacao"]

    list_display = (
        "defensivo",
        "operacao_link",
        "get_programa",
        "get_safra",
        "get_ciclo",
        "get_estagio",
        "dose",
        "preco",
        "moeda",
        "valor_final",
        "valor_aplicacao",
        "ativo",
    )

    search_fields = [
        "defensivo__produto",
        "operacao__estagio",
        "operacao__programa__nome",
        "operacao__programa__nome_fantasia",
    ]

    list_filter = [
        "ativo",
        "operacao__programa__safra",
        "operacao__programa__ciclo",
        "operacao__programa__cultura",
        ProgramaAplicacaoFilter,
        PrecoPreenchidoFilter,
        DefensivoIdFarmboxFilter,
        TipoDefensivoFilter,
    ]

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related(
                "defensivo",
                "operacao",
                "operacao__programa",
                "operacao__programa__safra",
                "operacao__programa__ciclo",
                "operacao__programa__cultura",
            )
        )
    
    def lookup_allowed(self, lookup, value, request):
        allowed_lookups = {
            "operacao__programa__ciclo__ciclo",
            "operacao__programa__safra__safra",
            "operacao__programa__ciclo",
            "operacao__programa__safra",
            "operacao__programa__ciclo_id",
            "operacao__programa__safra_id",
        }

        if lookup in allowed_lookups:
            return True

        return super().lookup_allowed(lookup, value, request)


    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                "editar-precos-em-lote/",
                self.admin_site.admin_view(self.editar_precos_em_lote_view),
                name="diamante_aplicacao_editar_precos_em_lote",
            ),
        ]
        return custom_urls + urls

    def operacao_link(self, obj):
        if not obj.operacao_id:
            return "-"

        url = reverse(
            f"admin:{obj.operacao._meta.app_label}_{obj.operacao._meta.model_name}_change",
            args=[obj.operacao_id],
        )
        return format_html('<a href="{}">{}</a>', url, obj.operacao)

    operacao_link.short_description = "Operação"
    operacao_link.admin_order_field = "operacao"

    def get_programa(self, obj):
        return obj.operacao.programa.nome if obj.operacao and obj.operacao.programa else "-"
    get_programa.short_description = "Programa"

    def get_safra(self, obj):
        prog = getattr(obj.operacao, "programa", None)
        return prog.safra.safra if prog and prog.safra else "-"
    get_safra.short_description = "Safra"

    def get_ciclo(self, obj):
        prog = getattr(obj.operacao, "programa", None)
        return prog.ciclo.ciclo if prog and prog.ciclo else "-"
    get_ciclo.short_description = "Ciclo"

    def get_estagio(self, obj):
        return obj.operacao.estagio if obj.operacao else "-"
    get_estagio.short_description = "Estágio"

    def _get_action_queryset(self, request, queryset):
        selected_ids = request.POST.getlist(helpers.ACTION_CHECKBOX_NAME)
        select_across = request.POST.get("select_across") == "1"

        if select_across:
            return queryset

        valid_ids = []
        for _id in selected_ids:
            try:
                valid_ids.append(int(_id))
            except (ValueError, TypeError):
                continue

        return self.model.objects.filter(pk__in=valid_ids)

    def _get_produto_origem_da_selecao(self, qs):
        itens_origem = list(
            qs.values("defensivo_id", "defensivo__produto")
            .order_by("defensivo_id")
            .distinct()
        )

        if not itens_origem:
            return None, [], "empty"

        nomes_normalizados = {
            _normalizar_nome_produto(item["defensivo__produto"])
            for item in itens_origem
            if item.get("defensivo__produto")
        }

        if len(itens_origem) == 1:
            produto_origem_id = itens_origem[0]["defensivo_id"]
            produto_origem = Defensivo.objects.filter(pk=produto_origem_id).first()
            return produto_origem, itens_origem, None

        if len(nomes_normalizados) == 1:
            produto_origem_id = itens_origem[0]["defensivo_id"]
            produto_origem = Defensivo.objects.filter(pk=produto_origem_id).first()
            return produto_origem, itens_origem, None

        return None, itens_origem, "multiple"

    @admin.action(description="Substituir produto em lote")
    def substituir_produto_em_lote(self, request, queryset):
        qs = (
            self._get_action_queryset(request, queryset)
            .select_related("defensivo", "operacao", "operacao__programa")
            .order_by("id")
        )

        produto_origem, itens_origem, erro_origem = self._get_produto_origem_da_selecao(qs)

        if erro_origem == "empty" or not produto_origem:
            self.message_user(
                request,
                "Nenhuma aplicação válida foi selecionada.",
                level=messages.WARNING,
            )
            return HttpResponseRedirect(request.get_full_path())

        if erro_origem == "multiple":
            nomes_exibicao = sorted({
                (item.get("defensivo__produto") or "").strip()
                for item in itens_origem
                if item.get("defensivo__produto")
            })

            self.message_user(
                request,
                "Foram encontrados múltiplos produtos diferentes na seleção: "
                + " | ".join(nomes_exibicao),
                level=messages.ERROR,
            )
            return HttpResponseRedirect(request.get_full_path())

        total_registros = qs.count()

        if "apply" in request.POST:
            form = BulkReplaceAplicacaoForm(
                request.POST,
                produto_origem=produto_origem,
            )

            if form.is_valid():
                produto_destino = form.cleaned_data["produto_destino"]
                alterar_dose = form.cleaned_data["alterar_dose"]
                nova_dose = form.cleaned_data["nova_dose"]
                # zerar_custo = form.cleaned_data["zerar_custo"]
                zerar_custo = True

                atualizados = 0
                conflitos = 0
                ignorados = 0
                alteracoes_cronograma = []

                with transaction.atomic():
                    for app in qs:
                        dose_final = nova_dose if alterar_dose else app.dose

                        conflito = Aplicacao.objects.filter(
                            operacao=app.operacao,
                            defensivo=produto_destino,
                            ativo=app.ativo,
                            dose=dose_final,
                        ).exclude(pk=app.pk).exists()

                        if conflito:
                            conflitos += 1
                            continue

                        mudou_algo = False

                        produto_origem_app = app.defensivo

                        if app.defensivo_id != produto_destino.id:
                            app.defensivo = produto_destino
                            mudou_algo = True

                        if alterar_dose and app.dose != dose_final:
                            app.dose = dose_final
                            mudou_algo = True

                        if zerar_custo and (app.preco or 0) != 0:
                            app.preco = 0
                            mudou_algo = True

                        if not mudou_algo:
                            ignorados += 1
                            continue

                        app.save()
                        atualizados += 1
                        
                        alteracoes_cronograma.append({
                            "aplicacao_id": app.pk,

                            "produto_origem_id": produto_origem_app.pk if produto_origem_app else None,
                            "produto_origem_nome": produto_origem_app.produto if produto_origem_app else "",
                            "produto_origem_id_farmbox": produto_origem_app.id_farmbox if produto_origem_app else None,

                            "produto_destino_id": produto_destino.pk,
                            "produto_destino_nome": produto_destino.produto,
                            "produto_destino_tipo": produto_destino.tipo,
                            "produto_destino_id_farmbox": produto_destino.id_farmbox,
                            "produto_destino_formulacao": produto_destino.unidade_medida,

                            "nova_dose": str(dose_final) if dose_final is not None else None,
                            "alterar_dose": alterar_dose,
                            "zerar_custo": zerar_custo,
                        })
                    
                if alteracoes_cronograma:
                    task_id = str(uuid.uuid4())

                    BackgroundTaskStatus.objects.create(
                        task_id=task_id,
                        task_name="Substituição em lote - cronograma programa",
                        status="pending",
                    )

                    def iniciar_task_cronograma():
                        Thread(
                            target=self.processar_substituicao_cronograma_em_background,
                            args=(task_id, alteracoes_cronograma),
                            daemon=False,
                        ).start()

                    transaction.on_commit(iniciar_task_cronograma)

                    request.session["task_id"] = str(task_id)
                    request.session["executou_task"] = True
                    request.session.modified = True


                # tasks_disparadas = 0
                # tasks_ignoradas = 0

                # for programa_id in programas_afetados:
                #     programa = Programa.objects.filter(pk=programa_id).first()
                #     if not programa:
                #         continue

                #     task_name = programa.nome

                #     exists_running = BackgroundTaskStatus.objects.filter(
                #         task_name=task_name,
                #         status__in=["pending", "running"],
                #     ).exists()

                #     if exists_running:
                #         tasks_ignoradas += 1
                #         continue

                #     task_id = str(uuid.uuid4())
                #     BackgroundTaskStatus.objects.create(
                #         task_id=task_id,
                #         task_name=task_name,
                #         status="pending",
                #     )

                #     Thread(
                #         target=processar_programa_em_background,
                #         args=(task_id, programa_id),
                #         daemon=True,
                #     ).start()

                #     tasks_disparadas += 1
                #     request.session["task_id"] = str(task_id)
                #     request.session["executou_task"] = True
                #     request.session.modified = True

                if atualizados and alteracoes_cronograma:
                    self.message_user(
                        request,
                        f"{atualizados} aplicação(ões) atualizada(s). A atualização dos cronogramas foi enviada para processamento em background.",
                        level=messages.SUCCESS,
                    )
                elif atualizados:
                    self.message_user(
                        request,
                        f"{atualizados} aplicação(ões) atualizada(s) com sucesso.",
                        level=messages.SUCCESS,
                    )

                if conflitos:
                    self.message_user(
                        request,
                        f"{conflitos} aplicação(ões) não foram alteradas por conflito de unicidade.",
                        level=messages.WARNING,
                    )

                if ignorados:
                    self.message_user(
                        request,
                        f"{ignorados} aplicação(ões) já estavam no estado final e foram ignoradas.",
                        level=messages.INFO,
                    )

                # if tasks_disparadas:
                #     self.message_user(
                #         request,
                #         f"{tasks_disparadas} tarefa(s) de reprocessamento de programa disparada(s).",
                #         level=messages.SUCCESS,
                #     )

                # if tasks_ignoradas:
                #     self.message_user(
                #         request,
                #         f"{tasks_ignoradas} programa(s) já tinham tarefa em andamento e foram ignorados.",
                #         level=messages.WARNING,
                #     )
                

                return HttpResponseRedirect(request.get_full_path())

        else:
            form = BulkReplaceAplicacaoForm(produto_origem=produto_origem)

        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "Substituir produto em lote",
            "form": form,
            "queryset": qs[:20],
            "total_registros": total_registros,
            "produto_origem": produto_origem,
            "action_checkbox_name": helpers.ACTION_CHECKBOX_NAME,
            "selected": request.POST.getlist(helpers.ACTION_CHECKBOX_NAME),
            "select_across": request.POST.get("select_across") == "1",
            "action": "substituir_produto_em_lote",
        }

        return render(
            request,
            "admin/diamante/aplicacao/substituir_produto_em_lote.html",
            context,
        )
        
        

    @admin.action(description="Editar preços em lote")
    def editar_precos_em_lote(self, request, queryset):
        qs = (
            self._get_action_queryset(request, queryset)
            .select_related(
                "defensivo",
                "operacao",
                "operacao__programa",
                "operacao__programa__safra",
                "operacao__programa__ciclo",
            )
            .order_by("defensivo__produto", "operacao__programa__nome", "operacao__estagio", "id")
        )

        ids = list(qs.values_list("id", flat=True))

        if not ids:
            self.message_user(
                request,
                "Nenhuma aplicação válida foi selecionada.",
                level=messages.WARNING,
            )
            return HttpResponseRedirect(request.get_full_path())

        base_url = reverse("admin:diamante_aplicacao_editar_precos_em_lote")
        query_string = urlencode({
            "ids": ",".join(map(str, ids)),
            "next": request.get_full_path(),
        })

        return redirect(f"{base_url}?{query_string}")


    def editar_precos_em_lote_view(self, request):
        post_ids_raw = request.POST.get("ids")
        get_ids_raw = request.GET.get("ids", "")

        ids_raw = post_ids_raw or get_ids_raw
        next_url = (
            request.POST.get("next")
            or request.GET.get("next")
            or reverse("admin:diamante_aplicacao_changelist")
        )

        ids = []
        for item in (ids_raw or "").split(","):
            item = (item or "").strip()

            if not item:
                continue

            # Corrige IDs formatados acidentalmente como "6.409" em vez de "6409".
            normalized_item = item.replace(".", "")

            try:
                ids.append(int(normalized_item))
            except (ValueError, TypeError):
                continue

        qs = (
            self.model.objects.filter(pk__in=ids)
            .select_related(
                "defensivo",
                "operacao",
                "operacao__programa",
                "operacao__programa__safra",
                "operacao__programa__ciclo",
            )
            .order_by(
                "defensivo__produto",
                "operacao__programa__nome",
                "operacao__estagio",
                "id",
            )
        )

        total_registros = qs.count()

        if not total_registros:
            self.message_user(
                request,
                "Nenhuma aplicação válida foi encontrada para edição.",
                level=messages.WARNING,
            )
            return redirect(next_url)

        if request.method == "POST":
            atualizados = 0
            ignorados = 0
            erros = 0
            programas_afetados = set()

            with transaction.atomic():
                for app in qs:
                    prefix = f"row_{app.pk}_"

                    preco_raw = request.POST.get(f"{prefix}preco")
                    moeda_nova = request.POST.get(f"{prefix}moeda")

                    try:
                        if preco_raw is None:
                            ignorados += 1
                            continue

                        preco_raw = str(preco_raw).strip()

                        if preco_raw == "":
                            preco_novo = None
                        else:
                            preco_novo = Decimal(preco_raw.replace(",", "."))

                    except (InvalidOperation, ValueError, TypeError):
                        erros += 1
                        continue

                    preco_antigo = app.preco
                    moeda_antiga = app.moeda

                    mudou_algo = False

                    if preco_antigo != preco_novo:
                        app.preco = preco_novo
                        mudou_algo = True

                    if moeda_nova and moeda_antiga != moeda_nova:
                        app.moeda = moeda_nova
                        mudou_algo = True

                    if not mudou_algo:
                        ignorados += 1
                        continue

                    app.save()
                    atualizados += 1

                    if app.operacao_id and app.operacao and app.operacao.programa_id:
                        programas_afetados.add(app.operacao.programa_id)

            if atualizados:
                self.message_user(
                    request,
                    f"{atualizados} aplicação(ões) atualizada(s) com sucesso.",
                    level=messages.SUCCESS,
                )

            if ignorados:
                self.message_user(
                    request,
                    f"{ignorados} aplicação(ões) não tinham alteração e foram ignoradas.",
                    level=messages.INFO,
                )

            if erros:
                self.message_user(
                    request,
                    f"{erros} aplicação(ões) tiveram erro de preenchimento no preço.",
                    level=messages.WARNING,
                )

            return redirect(next_url)

        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "Editar preços em lote",
            "queryset": qs,
            "total_registros": total_registros,
            "moeda_choices": self.model._meta.get_field("moeda").choices,
            "ids": ",".join(map(str, ids)),
            "next": next_url,
            "changelist_url": next_url,
        }

        return render(
            request,
            "admin/diamante/aplicacao/editar_precos_em_lote.html",
            context,
        )

@admin.register(AplicacaoPlantio)
class AplicacaoPlantioAdmin(admin.ModelAdmin):
    def get_queryset(self, request):
        return (
            super(AplicacaoPlantioAdmin, self)
            .get_queryset(request)
            .select_related("plantio", "estagio", "defensivo", "estagio__programa")
        )

    list_display = (
        "estagio",
        "plantio",
        "defensivo",
        "dose",
        "data_prevista",
        "aplicado",
    )

    search_fields = (
        "estagio",
        "plantio",
        "defensivo",
        "dose",
        "data_prevista",
    )

    raw_id_fields = ["plantio"]


@admin.register(CicloAtual)
class SafraCicloAtual(admin.ModelAdmin):
    list_display = ("nome", "safra", "ciclo")


@admin.register(PlannerPlantio)
class PlannerPlantioAdmin(admin.ModelAdmin):
    def get_queryset(self, request):
        return (
            super(PlannerPlantioAdmin, self)
            .get_queryset(request)
            .select_related(
                "projeto",
                "cultura",
                "ciclo",
                "cultura",
                "projeto__fazenda",
                "safra",
            )
        )

    list_display = (
        "projeto",
        "start_date_description",
        "cultura",
        "variedade",
        "safra_description",
        "area",
    )

    def safra_description(self, obj):
        return f"{obj.safra.safra} - {obj.ciclo.ciclo}"

    safra_description.short_description = "Safra"

    def start_date_description(self, obj):
        if obj.start_date:
            return date_format(
                obj.start_date, format="SHORT_DATE_FORMAT", use_l10n=True
            )
        else:
            return " - "

    start_date_description.short_description = "Start Plantio"


class RegistroVisitasAdminInline(admin.TabularInline):
    model = RegistroVisitas
    extra = 0
    fields = ["ativo", "image", "image_title", "obs"]

    def get_queryset(self, request):
        print("getttt")
        return (
            super(RegistroVisitasAdminInline, self)
            .get_queryset(request)
            .select_related("visita__fazenda", "visita")
            .prefetch_related("visita__projeto", "visita__projeto__fazenda")
        )


@admin.register(Visitas)
class VisitasAdmin(admin.ModelAdmin):
    show_full_result_count = False
    autocomplete_fields = ["fazenda", "projeto"]
    inlines = [RegistroVisitasAdminInline]

    def get_queryset(self, request):
        print(self, request, "tryng overide here")
        return (
            super(VisitasAdmin, self)
            .get_queryset(request)
            .select_related("fazenda")
            .prefetch_related("projeto")
        )

    fieldsets = (
        (
            "Dados",
            {
                "fields": (
                    ("ativo",),
                    ("criados", "modificado"),
                )
            },
        ),
        (
            "Visita",
            {
                "fields": (
                    ("data",),
                    ("fazenda",),
                    ("projeto",),
                    ("resp_visita",),
                    ("resp_fazenda"),
                    ("observacoes_gerais"),
                )
            },
        ),
    )
    readonly_fields = (
        "criados",
        "modificado",
    )

    list_display = (
        "get_fazenda_name",
        "data",
        "resp_visita",
        "resp_fazenda",
        "observacoes_gerais",
    )
    filter_horizontal = ("projeto",)

    def get_fazenda_name(self, obj):
        return obj.fazenda.nome

    get_fazenda_name.short_description = "Fazenda"

    # ordering = ["produto"]
    # search_fields = ["produto", "tipo"]
    # list_filter = ("tipo",)
    # show_full_result_count = False
    # def save_model(self, request, obj, form, change):
    #     print(self)
    #     print(self.form)
    #     pass  # don't actually save the parent instance

    # def save_formset(self, request, form, formset, change):
    #     print("arquivos")
    #     print(self)
    #     dbx = dropbox.Dropbox(
    #         app_key=settings.DROPBOX_APP_KEY,
    #         app_secret=settings.DROPBOX_APP_SECRET,
    #         oauth2_refresh_token=settings.DROPBOX_OAUTH2_REFRESH_TOKEN,
    #         timeout=100,
    #     )
    #     images = request.FILES
    #     for i in images.items():
    #         file_name = FileSystemStorage(location="/tmp").save(i[1].name, i[1])
    #         file_url = os.path.join("/", file_name)
    #         file_link_metadata = dbx.sharing_create_shared_link_with_settings(file_url)
    #         downloadable_url = file_link_metadata.url.replace("dl=0", "dl=1")
    #         print(downloadable_url)


@admin.register(RegistroVisitas)
class RegistroVisitasAdmin(admin.ModelAdmin):
    show_full_result_count = False

    def get_queryset(self, request):
        print(self, request, "tryng overide")
        return (
            super(RegistroVisitasAdmin, self)
            .get_queryset(request)
            .select_related("visita", "visita__fazenda")
        )

    list_display = ("get_fazenda_name", "get_date_of", "image_title", "image_tag")
    # ordering = ["produto"]
    # search_fields = ["produto", "tipo"]
    # list_filter = ("tipo",)
    # show_full_result_count = False
    readonly_fields = ("image_tag",)

    def get_date_of(self, obj):
        return obj.visita.data

    get_date_of.short_description = "Data"

    def get_fazenda_name(self, obj):
        return obj.visita.fazenda.nome

    get_fazenda_name.short_description = "Fazenda"

    def image_tag(self, obj):
        return format_html(
            '<img src="{}" style="max-width:50px; max-height:50px"/>'.format(
                obj.image.url
            )
        )

    image_tag.short_description = "Foto"
    image_tag.allow_tags = True



@admin.register(AppFarmboxIntegration)
class AppFarmBoxIntegrationAdmin(admin.ModelAdmin):
    
    list_display = ("get_data", "app_nuumero", "app_fazenda", "provider")
    search_fields=("app_nuumero","criados",'app_fazenda')
    list_filter = (
        "provider",
        ("criados", DateFieldListFilter),  # Filters by the 'criados' date field
    )

    def get_data(self, obj):
        if obj.criados:
            return date_format(
                obj.criados, format="SHORT_DATETIME_FORMAT", use_l10n=True
            )
        else:
            return " - "

    get_data.short_description = "Data Abertura"
    
    formfield_overrides = {
        models.JSONField: {
            "widget": JSONEditorWidget(width="200%", height="50vh", mode="tree")
        },
    }

@admin.register(StProtheusIntegration)
class StProtheusIntegrationAdmin(admin.ModelAdmin):

    list_display = (
        "st_numero",
        "get_request_origin",
        "get_data",
        "st_fazenda",
        "get_ap_numbers",
        "get_pre_st_image_link",
        "status_fluxo",
        "integracao_ativa",
        "get_analista_disparou_em",
        "get_base_enviou_em",
        "get_primeira_etapa_status",
        "get_segunda_etapa_status",
    )
    search_fields = (
        "st_numero",
        "st_fazenda",
        "st_gerada",
        "nf_numero",
        "observacao",
    )
    list_filter = (
        "status_fluxo",
        "integracao_ativa",
        "ativo",
        ("criados", DateFieldListFilter),
        ("analista_disparou_em", DateFieldListFilter),
        ("base_enviou_em", DateFieldListFilter),
        ("concluido_em", DateFieldListFilter),
    )
    readonly_fields = (
        "get_pre_st_image_link",
        "criados",
        "modificado",
        "get_primeira_etapa_status",
        "get_segunda_etapa_status",
        "get_tempo_primeira_etapa",
        "get_tempo_segunda_etapa",
        "get_prazo_primeira_etapa_limite",
        "get_prazo_segunda_etapa_limite",
    )

    formfield_overrides = {
        models.JSONField: {
            "widget": JSONEditorWidget(width="200%", height="75vh", mode="tree")
        },
    }

    fieldsets = (
        (
            "Dados",
            {
                "fields": (
                    "criados",
                    "modificado",
                    "integracao_ativa",
                    "ativo",
                    "status_fluxo",
                    "st_numero",
                    "st_fazenda",
                    "get_pre_st_image_link",
                    "app",
                    "observacao",
                )
            },
        ),
        (
            "Primeira etapa",
            {
                "fields": (
                    "analista_disparou_em",
                    "prazo_primeira_etapa_horas",
                    "get_prazo_primeira_etapa_limite",
                    "get_tempo_primeira_etapa",
                    "get_primeira_etapa_status",
                    "alerta_primeira_etapa_enviado_em",
                    "analista_payload",
                )
            },
        ),
        (
            "Segunda etapa",
            {
                "fields": (
                    "base_enviou_em",
                    "prazo_segunda_etapa_horas",
                    "get_prazo_segunda_etapa_limite",
                    "get_tempo_segunda_etapa",
                    "get_segunda_etapa_status",
                    "alerta_segunda_etapa_enviado_em",
                    "st_gerada",
                    "nf_numero",
                    "base_payload",
                    "concluido_em",
                )
            },
        ),
    )

    @admin.display(description="Origem da solicitação")
    def get_request_origin(self, obj):
        return "Interna" if isinstance(obj.app, dict) and obj.app.get("request_mode") == "internal" else "Protheus"

    @admin.display(description="APs")
    def get_ap_numbers(self, obj):
        aps = obj.app.get("Ap") if isinstance(obj.app, dict) else None
        if not isinstance(aps, list):
            return None

        numbers = []
        for ap in aps:
            if isinstance(ap, str):
                code = ap.split("|", 1)[0].rsplit(" - ", 1)[-1].strip()
                match = re.fullmatch(r"AP\s*([0-9]+)", code, re.IGNORECASE)
                if match:
                    numbers.append(match[1])
        return ", ".join(dict.fromkeys(numbers)) or None

    @admin.display(description="Imagem da Pré-ST")
    def get_pre_st_image_link(self, obj):
        url = obj.pre_st_image_url
        if url.lower().startswith(("https://", "http://")):
            return format_html(
                '<a href="{}" target="_blank" rel="noopener noreferrer">Abrir imagem</a>',
                url,
            )
        return None

    def get_search_results(self, request, queryset, search_term):
        results, may_have_duplicates = super().get_search_results(request, queryset, search_term)
        ap_number = re.fullmatch(r"(?:AP\s*)?([0-9]+)", search_term.strip(), re.IGNORECASE)
        if ap_number:
            # Cada entrada contém "Fazenda - AP123 | data" ou apenas "AP123".
            pattern = rf'(" *| - *)AP *{ap_number[1]} *([|]|")'
            results = results | queryset.filter(app__Ap__iregex=pattern)
        return results, may_have_duplicates

    def get_data(self, obj):
        if obj.criados:
            return date_format(obj.criados, format="DATETIME_FORMAT", use_l10n=True)
        return "-"

    get_data.short_description = "Data Abertura"

    def get_analista_disparou_em(self, obj):
        if obj.analista_disparou_em:
            return date_format(obj.analista_disparou_em, format="DATETIME_FORMAT", use_l10n=True)
        return "-"
    get_analista_disparou_em.short_description = "Analista disparou"

    def get_base_enviou_em(self, obj):
        if obj.base_enviou_em:
            return date_format(obj.base_enviou_em, format="DATETIME_FORMAT", use_l10n=True)
        return "-"
    get_base_enviou_em.short_description = "Base enviou"

    def get_prazo_primeira_etapa_limite(self, obj):
        if obj.prazo_primeira_etapa_limite:
            return date_format(obj.prazo_primeira_etapa_limite, format="DATETIME_FORMAT", use_l10n=True)
        return "-"
    get_prazo_primeira_etapa_limite.short_description = "Limite 1ª etapa"

    def get_prazo_segunda_etapa_limite(self, obj):
        if obj.prazo_segunda_etapa_limite:
            return date_format(obj.prazo_segunda_etapa_limite, format="DATETIME_FORMAT", use_l10n=True)
        return "-"
    get_prazo_segunda_etapa_limite.short_description = "Limite 2ª etapa"

    def get_tempo_primeira_etapa(self, obj):
        return obj.tempo_ate_primeira_etapa or "-"
    get_tempo_primeira_etapa.short_description = "Tempo até 1ª etapa"

    def get_tempo_segunda_etapa(self, obj):
        return obj.tempo_ate_segunda_etapa or "-"
    get_tempo_segunda_etapa.short_description = "Tempo até 2ª etapa"

    def get_primeira_etapa_status(self, obj):
        if not obj.integracao_ativa:
            return "Integração inativa"
        if obj.analista_disparou_em:
            return "Recebida com atraso" if obj.primeira_etapa_em_atraso else "Recebida no prazo"
        return "Pendente com atraso" if obj.primeira_etapa_em_atraso else "Pendente no prazo"
    get_primeira_etapa_status.short_description = "Status 1ª etapa"
    

    def get_segunda_etapa_status(self, obj):
        if not obj.integracao_ativa:
            return "Integração inativa"
        if not obj.analista_disparou_em:
            return "Aguardando 1ª etapa"
        if obj.base_enviou_em:
            return "Recebida com atraso" if obj.segunda_etapa_em_atraso else "Recebida no prazo"
        return "Pendente com atraso" if obj.segunda_etapa_em_atraso else "Pendente no prazo"
    get_segunda_etapa_status.short_description = "Status 2ª etapa"
    
    

@admin.action(description="Exportar Plantio para Excel")
def export_plantio_extrato(modeladmin, request, queryset):
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="ExtratoPlantio.csv"'
    response.write(codecs.BOM_UTF8)
    writer = csv.writer(response, delimiter=";")
    writer.writerow([
        "data",
        "Parcela",
        'Projeto',
        'Safra',
        'Ciclo',
        'Cultura',
        'Variedade',
        'Area',
        'Ativo'
    ])
    
    plantios = queryset.select_related('plantio', 'plantio__safra', 'plantio__ciclo').values_list(
        'data_plantio',
        'plantio__talhao__id_talhao',
        'plantio__talhao__fazenda__nome',
        'plantio__safra__safra',
        "plantio__ciclo__ciclo",
        'plantio__variedade__cultura__cultura',
        "plantio__variedade__variedade",
        "area_plantada",
        'ativo'
    )
    
    for plantio in plantios:
        plantio_detail = list(plantio)
        plantio_detail[-2] = str(plantio_detail[-2]).replace('.', ',')
        plantio = tuple(plantio_detail)
        writer.writerow(plantio)
    return response
import json


@admin.register(PlantioExtratoArea)
class PlantioExtratoAreaAdmin(admin.ModelAdmin):
    form = PlantioExtratoAreaForm
    change_list_template = "admin/plantioextratoarea_change_list.html"
    actions = [export_plantio_extrato]

    list_display = (
        "talhao_description",
        "get_data",
        "safra_description",
        "cultura_description",
        "variedade_description",
        "area_plantada",
        # "kml_badge",
        "kml_area_ha_pretty",
        "related_link",
        "get_finalizado_plantio",
        "ativo",
        "row_actions",
    )

    autocomplete_fields = ["plantio"]
    raw_id_fields = ["plantio"]

    readonly_fields = (
        "criados",
        "modificado",
        "kml_file_link",
        "points_pretty",
        "map_preview",
        "kml_area_ha_pretty",
        "kml_perimeter_pretty",
    )

    ordering = ["-data_plantio"]

    list_filter = [
        "aguardando_chuva",
        "ativo",
        "finalizado_plantio",
        "kml_is_closed",
        "plantio__safra__safra",
        "plantio__ciclo__ciclo",
        "plantio__variedade__cultura",
    ]

    search_fields = [
        "plantio__variedade__variedade",
        "plantio__variedade__cultura__cultura",
        "plantio__talhao__fazenda__nome",
        "plantio__talhao__fazenda__fazenda__nome",
        "plantio__talhao__id_unico",
        "kml_name",
        "data_plantio",
    ]

    fieldsets = (
        (
            "Dados",
            {
                "fields": (
                    "ativo",
                    ("criados", "modificado"),
                )
            },
        ),
        (
            "Plantio",
            {
                "fields": (
                    "plantio",
                    "data_plantio",
                    "area_plantada",
                    # "aguardando_chuva",
                    "finalizado_plantio",
                )
            }
        ),
        (
            "KML / Geometria",
            {
                "classes": ("collapse", "kml-fieldset"),
                "fields": (
                    "kml_upload",
                    ("kml_file_link", "kml_name"),
                    "map_preview",
                    ("kml_area_ha_pretty", "kml_perimeter_pretty"),
                    "points_pretty",
                )
            }
        ),
    )

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related(
                "plantio__talhao",
                "plantio__safra",
                "plantio__ciclo",
                "plantio__talhao__fazenda",
                "plantio__variedade",
                "plantio__variedade__cultura",
            )
        )

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                "<int:obj_id>/preview-kml/",
                self.admin_site.admin_view(self.preview_kml_view),
                name="diamante_plantioextratoarea_preview_kml",
            ),
            path(
                "<int:obj_id>/export-kml/",
                self.admin_site.admin_view(self.export_kml_view),
                name="diamante_plantioextratoarea_export_kml",
            ),
        ]
        return custom_urls + urls

    def save_model(self, request, obj, form, change):
        if obj.pk and change:
            previous = self.model.objects.get(pk=obj.pk)

            if previous.ativo and not obj.ativo:
                total_area = self.model.objects.filter(
                    plantio=obj.plantio,
                    ativo=True
                ).exclude(pk=obj.pk).aggregate(
                    total_area_plantada=Sum("area_plantada")
                )["total_area_plantada"] or 0

                if total_area > obj.plantio.area_planejamento_plantio:
                    self.message_user(
                        request,
                        f"⚠️ A área total já apontada ({total_area:.2f}) excede a área planejada ({obj.plantio.area_planejamento_plantio:.2f}).",
                        level=messages.WARNING
                    )

                obj.plantio.area_colheita = min(total_area, obj.plantio.area_planejamento_plantio)
                obj.plantio.save()

        super().save_model(request, obj, form, change)

    def preview_kml_view(self, request, obj_id):
        obj = self.get_object(request, obj_id)
        if not obj:
            return JsonResponse({"error": "Registro não encontrado"}, status=404)

        return JsonResponse(
            {
                "id": obj.id,
                "name": obj.kml_name or f"Plantio {obj.id}",
                "farm_name": getattr(getattr(obj.plantio.talhao, "fazenda", None), "nome", "-"),
                "user_name": str(obj.plantio),
                "mode": "Polygon" if obj.kml_is_closed else "LineString",
                "is_closed": obj.kml_is_closed,
                "is_active": obj.ativo,
                "area_m2": float(obj.kml_area_m2) if obj.kml_area_m2 is not None else None,
                "perimeter_m": float(obj.kml_perimeter_m) if obj.kml_perimeter_m is not None else None,
                "observation": (
                    f"Talhão: {obj.plantio.talhao} • "
                    f"Safra/Ciclo: {obj.plantio.safra.safra}-{obj.plantio.ciclo.ciclo}"
                ),
                "points": obj.kml_points or [],
                "edit_url": reverse(
                    f"admin:{obj._meta.app_label}_{obj._meta.model_name}_change",
                    args=[obj.pk]
                ),
                "kml_url": reverse(
                    "admin:diamante_plantioextratoarea_export_kml",
                    args=[obj.pk]
                ),
            },
            encoder=DjangoJSONEncoder,
        )

    def export_kml_view(self, request, obj_id):
        obj = self.get_object(request, obj_id)
        if not obj:
            return HttpResponse("Registro não encontrado", status=404)

        points = obj.kml_points or []
        if not points:
            return HttpResponse("Registro sem pontos KML", status=400)

        coordinates = []
        for p in points:
            lng = p.get("lng") or p.get("longitude") or p.get("lon")
            lat = p.get("lat") or p.get("latitude")
            if lat is None or lng is None:
                continue
            coordinates.append(f"{lng},{lat},0")

        if obj.kml_is_closed and coordinates and coordinates[0] != coordinates[-1]:
            coordinates.append(coordinates[0])

        geometry = (
            "<Polygon><outerBoundaryIs><LinearRing><coordinates>"
            + " ".join(coordinates)
            + "</coordinates></LinearRing></outerBoundaryIs></Polygon>"
            if obj.kml_is_closed
            else "<LineString><coordinates>"
            + " ".join(coordinates)
            + "</coordinates></LineString>"
        )

        name = obj.kml_name or f"plantio_extrato_{obj.pk}"

        kml = f'''<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <name>{name}</name>
    <Placemark>
      <name>{name}</name>
      <description>Plantio: {obj.plantio}</description>
      {geometry}
    </Placemark>
  </Document>
</kml>'''

        response = HttpResponse(kml, content_type="application/vnd.google-earth.kml+xml")
        response["Content-Disposition"] = f'attachment; filename="{name}.kml"'
        return response

    def kml_badge(self, obj):
        if obj.kml_points:
            return format_html(
                '<span style="background:#16a34a15;color:#16a34a;padding:4px 10px;border-radius:999px;font-weight:700;">Com KML</span>'
            )
        return format_html(
            '<span style="background:#e5e7eb;color:#475569;padding:4px 10px;border-radius:999px;font-weight:700;">Sem KML</span>'
        )
    kml_badge.short_description = "KML"

    def kml_points_count(self, obj):
        return len(obj.kml_points or [])
    kml_points_count.short_description = "Pontos"

    def kml_area_ha_pretty(self, obj):
        if not obj.kml_area_m2:
            return "-"
        return f"{float(obj.kml_area_m2) / 10000:.2f} ha"
    kml_area_ha_pretty.short_description = "Área KML"

    def kml_perimeter_pretty(self, obj):
        if not obj.kml_perimeter_m:
            return "-"
        return f"{float(obj.kml_perimeter_m):.2f} m"
    kml_perimeter_pretty.short_description = "Perímetro KML"

    def points_pretty(self, obj):
        return json.dumps(obj.kml_points or [], indent=2, ensure_ascii=False)
    points_pretty.short_description = "Pontos formatados"
    
    def kml_file_link(self, obj):
        if obj.kml_file:
            return format_html('<a href="{}" target="_blank">Baixar arquivo salvo</a>', obj.kml_file.url)
        return "-"
    kml_file_link.short_description = "Arquivo KML salvo"

    def row_actions(self, obj):
        if not obj.pk or not obj.kml_points:
            return "-"

        preview_url = reverse("admin:diamante_plantioextratoarea_preview_kml", args=[obj.pk])
        kml_url = reverse("admin:diamante_plantioextratoarea_export_kml", args=[obj.pk])
        # edit_url = reverse(f"admin:{obj._meta.app_label}_{obj._meta.model_name}_change", args=[obj.pk])

        return format_html(
            '''
            <div class="fp-row-actions">
                <button type="button" class="button fp-preview-btn" data-preview-url="{}">Preview</button>
                <a class="button fp-kml-btn" href="{}">Exportar KML</a>
            </div>
            ''',
            preview_url,
            kml_url,
        )
    row_actions.short_description = "Ações"

    def map_preview(self, obj):
        if not obj.pk:
            return "Salve o objeto para visualizar o mapa."
        if not obj.kml_points:
            return "Nenhum KML importado para este registro."

        preview_url = reverse("admin:diamante_plantioextratoarea_preview_kml", args=[obj.pk])
        return format_html(
            '''
            <div class="fp-form-preview-wrap">
                <div class="fp-form-preview-header" style="margin-bottom:10px;">
                    <strong>Preview do KML</strong>
                </div>
                <div id="fp-form-map"
                     class="fp-form-map"
                     style="height:420px;border-radius:20px;overflow:hidden;border:1px solid #e2e8f0;"
                     data-preview-url="{}"></div>
            </div>
            ''',
            preview_url,
        )
    map_preview.short_description = "Mapa"

    def get_finalizado_plantio(self, obj):
        return bool(obj.finalizado_plantio)
    get_finalizado_plantio.boolean = True
    get_finalizado_plantio.short_description = "Plantio Fin."

    def talhao_description(self, obj):
        return obj.plantio.talhao
    talhao_description.short_description = "Talhão"

    def related_link(self, obj):
        if obj.plantio:
            url = reverse("admin:diamante_plantio_change", args=[obj.plantio.id])
            return format_html('<a href="{}">{}</a>', url, obj.plantio)
        return "-"
    related_link.short_description = "Plantio"

    def get_data(self, obj):
        if obj.data_plantio:
            return date_format(obj.data_plantio, "d/m/Y")
        return "-"
    get_data.short_description = "Data Plantio"

    def safra_description(self, obj):
        return f"{obj.plantio.safra.safra} - {obj.plantio.ciclo.ciclo}"
    safra_description.short_description = "Safra"

    def cultura_description(self, obj):
        if obj.plantio.variedade is not None:
            cultura = obj.plantio.variedade.cultura.cultura if obj.plantio.variedade.cultura.cultura else "-"
            cultura_url = None
            if cultura == "Soja":
                cultura_url = "soy"
            elif cultura == "Feijão":
                cultura_url = "beans2"
            elif cultura == "Milho":
                cultura_url = "corn"
            elif cultura == "Arroz":
                cultura_url = "rice"

            if cultura_url:
                image_url = f"/static/images/icons/{cultura_url}.png"
                return format_html(
                    '<img style="width:20px;height:20px;text-align:center" src="{}" />',
                    image_url
                )
            return cultura

        return "Não Planejado"
    cultura_description.short_description = "Cultura"

    def variedade_description(self, obj):
        if obj.plantio.variedade:
            return obj.plantio.variedade.nome_fantasia or "-"
        return "Não Planejado"
    variedade_description.short_description = "Variedade"

    class Media:
        css = {
            "all": (
                "admin/css/custom.css",
                "admin/css/plantio_autocomplete_rich.css",
                )
        }
        js = (
            "admin/js/plantio_extrato_area_preview.js",
            "admin/js/plantio_autocomplete_rich.js",
            )

@admin.register(ColheitaPlantioExtratoArea)
class ColheitaPlantioExtratoAreaAdmin(admin.ModelAdmin):
    list_display = ("talhao_description", "safra_description", "cultura_description", "variedade_description", "get_data", "area_colhida")
    autocomplete_fields = ["plantio"]
    raw_id_fields = ["plantio"]
    ordering = ["-data_colheita"]
    list_filter = ["plantio__safra", "plantio__ciclo"]
    search_fields = [
        "plantio__variedade__variedade", 
        "plantio__variedade__cultura__cultura",
        "plantio__talhao__fazenda__nome",
        "plantio__talhao__fazenda__fazenda__nome",
        "plantio__talhao__id_unico"
        ]
    
    def get_queryset(self, request):
        return (
            super(ColheitaPlantioExtratoAreaAdmin, self)
            .get_queryset(request)
            .select_related(
                "plantio__talhao",
                "plantio__safra",
                "plantio__ciclo",
                "plantio__talhao__fazenda",
                "plantio__variedade",
                "plantio__variedade__cultura",
            )
        )
    
    def get_data(self, obj):
        if obj.data_colheita:
            return date_format(
                obj.data_colheita, format="SHORT_DATE_FORMAT", use_l10n=True
            )
        else:
            return " - "

    get_data.short_description = "Data Colheita"
    
    
    def safra_description(self, obj):
        return f"{obj.plantio.safra.safra} - {obj.plantio.ciclo.ciclo}"

    safra_description.short_description = "Safra"
    
    
    def talhao_description(self, obj):
        return obj.plantio.talhao
    talhao_description.short_description = 'Talhão'
    
    def cultura_description(self, obj):
        if obj.plantio.variedade is not None:
            cultura = (
                obj.plantio.variedade.cultura.cultura if obj.plantio.variedade.cultura.cultura else "-"
            )
            cultura_url = None
            if cultura == "Soja":
                cultura_url = "soy"
            if cultura == "Feijão":
                cultura_url = "beans2"
            if cultura == "Milho":
                cultura_url = "corn"
            if cultura == "Arroz":
                cultura_url = "rice"
            image_url = None
            if cultura_url is not None:
                image_url = f"/static/images/icons/{cultura_url}.png"
            if image_url is not None:
                return format_html(
                    f'<img style="width: 20px; height: 20px; text-align: center"  src="{image_url}">'
                )
        else:
            cultura = "Não Planejado"
        return cultura
    cultura_description.short_description = "Cultura"
    
    def variedade_description(self, obj):
        if obj.plantio.variedade:
            variedade = (
                obj.plantio.variedade.nome_fantasia if obj.plantio.variedade.nome_fantasia else "-"
            )
        else:
            variedade = "Não Planejado"
        return variedade

    variedade_description.short_description = "Variedade"
    
    
@admin.register(HeaderPlanejamentoAgricola)
class HeaderPlanejamentoAgricolaAdmin(admin.ModelAdmin):
    # Exibição na listagem
    list_display = (
        "codigo_planejamento", 
        "projeto", 
        "safra", 
        "ciclo", 
        "criados",  # Assumindo que vem da classe Base
    )
    
    # Filtros laterais (essencial para dados agrícolas)
    list_filter = ("safra", "ciclo", "projeto", "criados")
    
    # Campo de busca (busca por código ou nome do projeto relacionado)
    
    
    # Ordenação padrão
    ordering = ("-criados",)
    
    
    
    
    # Organização dentro do formulário de edição
    fieldsets = (
        ("Informações Identificadoras", {
            "fields": ("codigo_planejamento", "projeto")
        }),
        ("Sazonalidade", {
            "fields": ("safra", "ciclo")
        }),
        ("Metadados", {
            "fields": ("criados", "modificado"), # Assumindo campos da classe Base
            "classes": ("collapse",), # Deixa recolhido por padrão
        }),
    )

    readonly_fields = ("criados", "modificado")
    
@admin.register(BuyProducts)
class BuyProductsAdmin(admin.ModelAdmin):
    filter_horizontal = ('projeto',) 
    autocomplete_fields = ["defensivo"]
    list_display = ("defensivo", "get_fazenda_name", 'quantidade_comprada','sit_pago', 'get_data_pgto', 'fornecedor', 'nota_fiscal')
    search_fields = ["defensivo__produto", 'fazenda__nome', 'quantidade_comprada','sit_pago', 'data_pagamento', 'fornecedor', 'nota_fiscal']
    list_filter = ["fazenda",'sit_pago']
    
    
    def get_fazenda_name(self, obj):
        return obj.fazenda.nome

    get_fazenda_name.short_description = "Fazenda"
    
    
    def get_data_pgto(self, obj):
        if obj.data_pagamento:
            return date_format(
                obj.data_pagamento, format="SHORT_DATE_FORMAT", use_l10n=True
            )
        else:
            return " - "
    get_data_pgto.short_description = "Data Pgto"
    
    def changelist_view(self, request, extra_context=None):
        queryset = BuyProducts.objects.all()

        # Aggregate by defensivo and then by fazenda
        aggregated_data = {}

        # Group by defensivo
        defensivo_totals = queryset.values('defensivo__produto').annotate(
            total_defensivo=Sum('quantidade_comprada')
        )

        for defensivo in defensivo_totals:
            defensivo_name = defensivo['defensivo__produto']
            total_defensivo = defensivo['total_defensivo']

            # For each defensivo, get the subtotals by fazenda
            fazenda_totals = queryset.filter(defensivo__produto=defensivo_name).values('fazenda__nome').annotate(
                total_fazenda=Sum('quantidade_comprada')
            )

            aggregated_data[defensivo_name] = {
                'total_defensivo': total_defensivo,
                'fazendas': fazenda_totals
            }

        extra_context = extra_context or {}
        extra_context['aggregated_data'] = aggregated_data

        return super().changelist_view(request, extra_context=extra_context)
    
    readonly_fields = ("criados","modificado")
    fieldsets = (
        (
            "Dados",
            {
                "fields": (
                    ("ativo"),
                    ("criados", "modificado"),
                )
            },
        ),
        (
            "Produto",
            {
                "fields": (
                    ("defensivo", "quantidade_comprada"),
                    ("fazenda"),
                    # ("projeto"),
                    ("sit_pago", 'data_pagamento'),
                    ('fornecedor','nota_fiscal'),
                    ('nr_pedido'),
                )
            },
        ),
        (
            "Arquivo",
            {
                "fields": (
                    ("nf_file"),
                )
            },
        ),
        ("Observações", {"fields": (("observacao",))}),
    )

def format_number_nf(number_str):
    if not number_str:
        return ' - '
    # Reverse the string to process it from the end
    reversed_str = str(number_str)[::-1]
    
    # Group digits in chunks of 3 and join them with a dot
    grouped = ".".join(reversed_str[i:i+3] for i in range(0, len(reversed_str), 3))
    
    # Reverse the result back to the original order
    formatted_number = grouped[::-1]
    
    return formatted_number
@admin.register(SentSeeds)
class SentSeedsAdmin(admin.ModelAdmin):
    readonly_fields = ("peso_total","criados", "modificado")
    autocomplete_fields = ["variedade",'origem']
    raw_id_fields = ["variedade"]
    list_display = [
        "get_data_envio", "origem", 'get_destino_name',"safra_description", 'cultura_description' , 'variedade', "get_quantidade_bags","get_peso_bag",  'get_peso_enviado', 'get_nf'
    ]
    search_fields = [
        "data_envio", "origem__nome", 'destino__nome', 'variedade__variedade', 'peso_total', 'nota_fiscal'
    ]
    list_filter = ['safra', 'ciclo', 'destino', 'variedade']
    ordering = ['-data_envio']  # Descending order by date
    
    fieldsets = (
        (
            "Dados",
            {
                "fields": (
                    ("ativo"),
                    ("criados", "modificado"),
                )
            },
        ),
        (
            "Envio Da semente",
            {
                "fields": (
                    ("data_envio", "variedade"),
                    ("quantidade_bags", 'peso_bag'),
                    ("peso_total"),
                    ("nota_fiscal"),
                    ("origem", 'destino'),
                    ('safra', 'ciclo'),
                    # ("observacao",)
                    
                )
            },
        ),
        # ("Observações", {"fields": (("observacao",))}),
    )

    def get_changeform_initial_data(self, request):
        initial = super().get_changeform_initial_data(request)

        # Replace 1 and 2 with the actual IDs you want to set as defaults
        initial['safra'] = 4
        initial['ciclo'] = 3

        return initial
    
    def get_peso_bag(self, obj):
        return obj.peso_bag
    get_peso_bag.short_description = "Peso Bag"
    
    def get_nf(self, obj):
        return format_number_nf(obj.nota_fiscal)
    get_nf.short_description = "Nº NF"
    
    def get_peso_enviado(self, obj):
        return obj.peso_total
    get_peso_enviado.short_description = "Peso Enviado / Kg"
    
    def get_quantidade_bags(self, obj):
        return obj.quantidade_bags
    get_quantidade_bags.short_description = "Bags"
    
    def get_destino_name(self, obj):
        return obj.destino.nome.replace('Fazenda ', '')
    get_destino_name.short_description = "Destino"
    
    def get_queryset(self, request):
        return (
            super(SentSeedsAdmin, self)
            .get_queryset(request)
            .select_related(
                "safra",
                "ciclo",
                "origem",
                "destino",
                "variedade",
                "variedade__cultura",
            )
        )
    
    def get_data_envio(self, obj):
        if obj.data_envio:
            return date_format(
                obj.data_envio, format="SHORT_DATE_FORMAT", use_l10n=True
            )
        else:
            return " - "
    get_data_envio.short_description = "Data Envio"
    
    def safra_description(self, obj):
        return f"{obj.safra.safra} - {obj.ciclo.ciclo}"

    safra_description.short_description = "Safra"
    
    def cultura_description(self, obj):
        if obj.variedade is not None:
            cultura = (
                obj.variedade.cultura.cultura if obj.variedade.cultura.cultura else "-"
            )
            cultura_url = None
            if cultura == "Soja":
                cultura_url = "soy"
            if cultura == "Feijão":
                cultura_url = "beans2"
            if cultura == "Milho":
                cultura_url = "corn"
            if cultura == "Arroz":
                cultura_url = "rice"
            image_url = None
            if cultura_url is not None:
                image_url = f"/static/images/icons/{cultura_url}.png"
            if image_url is not None:
                return format_html(
                    f'<img style="width: 20px; height: 20px; text-align: center"  src="{image_url}">'
                )
        else:
            cultura = "Não Planejado"
        return cultura
    cultura_description.short_description = "Cultura"

@admin.register(SeedStock)
class SeedStockAdmin(admin.ModelAdmin):
    list_display = ["get_data_envio", 'fazenda', "cultura_description", 'variedade', 'estoque_atual']
    
    def get_queryset(self, request):
        return (
            super(SeedStockAdmin, self)
            .get_queryset(request)
            .select_related(
                "fazenda",
                "variedade",
                "variedade__cultura",
            )
        )
    def get_data_envio(self, obj):
        if obj.data_apontamento:
            return date_format(
                obj.data_apontamento, format="SHORT_DATE_FORMAT", use_l10n=True
            )
        else:
            return " - "
    get_data_envio.short_description = "Data Envio"
    
    def cultura_description(self, obj):
        if obj.variedade is not None:
            cultura = (
                obj.variedade.cultura.cultura if obj.variedade.cultura.cultura else "-"
            )
            cultura_url = None
            if cultura == "Soja":
                cultura_url = "soy"
            if cultura == "Feijão":
                cultura_url = "beans2"
            if cultura == "Milho":
                cultura_url = "corn"
            if cultura == "Arroz":
                cultura_url = "rice"
            image_url = None
            if cultura_url is not None:
                image_url = f"/static/images/icons/{cultura_url}.png"
            if image_url is not None:
                return format_html(
                    f'<img style="width: 20px; height: 20px; text-align: center"  src="{image_url}">'
                )
        else:
            cultura = "Não Planejado"
        return cultura
    cultura_description.short_description = "Cultura"
    

@admin.register(SeedConfig)
class SeedConfigAdmin(admin.ModelAdmin):
    list_display = ["get_data_envio", 'fazenda', "variedade", 'variedade', 'regulagem']
    
    def get_queryset(self, request):
        return (
            super(SeedConfigAdmin, self)
            .get_queryset(request)
            .select_related(
                "fazenda",
                "variedade",
                "variedade__cultura",
            )
        )
    def get_data_envio(self, obj):
        if obj.data_apontamento:
            return date_format(
                obj.data_apontamento, format="SHORT_DATE_FORMAT", use_l10n=True
            )
        else:
            return " - "
    get_data_envio.short_description = "Data Envio"
    
    def cultura_description(self, obj):
        if obj.variedade is not None:
            cultura = (
                obj.variedade.cultura.cultura if obj.variedade.cultura.cultura else "-"
            )
            cultura_url = None
            if cultura == "Soja":
                cultura_url = "soy"
            if cultura == "Feijão":
                cultura_url = "beans2"
            if cultura == "Milho":
                cultura_url = "corn"
            if cultura == "Arroz":
                cultura_url = "rice"
            image_url = None
            if cultura_url is not None:
                image_url = f"/static/images/icons/{cultura_url}.png"
            if image_url is not None:
                return format_html(
                    f'<img style="width: 20px; height: 20px; text-align: center"  src="{image_url}">'
                )
        else:
            cultura = "Não Planejado"
        return cultura
    cultura_description.short_description = "Cultura"
    
@admin.register(BackgroundTaskStatus)
class BackgroundTaskStatusAdmin(admin.ModelAdmin):
    list_display = [
        'short_task_id',
        'formated_created',
        'task_name',
        'status_badge',
        'formatted_started_at',
        'formatted_ended_at',
        'task_duration',
    ]

    list_filter = [
        'status',
        'task_name',
        'criados',
        'started_at',
        'ended_at',
    ]

    search_fields = [
        'task_id',
        'task_name',
        'status',
    ]

    ordering = ['-criados']

    readonly_fields = [
        'task_id',
        'task_name',
        'status',
        'started_at',
        'ended_at',
        'result',
        'formated_created',
        'formatted_started_at',
        'formatted_ended_at',
        'task_duration',
    ]

    fieldsets = (
        ('Identificação', {
            'fields': (
                'task_id',
                'task_name',
                'status',
            )
        }),
        ('Datas', {
            'fields': (
                'formated_created',
                'formatted_started_at',
                'formatted_ended_at',
                'task_duration',
            )
        }),
        ('Resultado', {
            'fields': (
                'result',
            )
        }),
    )

    list_per_page = 50
    date_hierarchy = 'criados'

    def short_task_id(self, obj):
        if not obj.task_id:
            return '-'

        task_id = str(obj.task_id)

        if len(task_id) <= 18:
            return task_id

        return f'{task_id[:8]}...{task_id[-6:]}'

    short_task_id.short_description = 'Task ID'
    short_task_id.admin_order_field = 'task_id'

    def status_badge(self, obj):
        status = obj.status or '-'

        colors = {
            'pending': {
                'bg': '#FEF3C7',
                'color': '#92400E',
                'label': 'Pendente',
            },
            'running': {
                'bg': '#DBEAFE',
                'color': '#1E40AF',
                'label': 'Rodando',
            },
            'done': {
                'bg': '#DCFCE7',
                'color': '#166534',
                'label': 'Finalizado',
            },
            'failed': {
                'bg': '#FEE2E2',
                'color': '#991B1B',
                'label': 'Falhou',
            },
        }

        config = colors.get(status, {
            'bg': '#E5E7EB',
            'color': '#374151',
            'label': status,
        })

        return format_html(
            """
            <span style="
                display: inline-flex;
                align-items: center;
                padding: 3px 10px;
                border-radius: 999px;
                background: {};
                color: {};
                font-size: 12px;
                font-weight: 700;
                line-height: 1.4;
                white-space: nowrap;
            ">
                {}
            </span>
            """,
            config['bg'],
            config['color'],
            config['label'],
        )

    status_badge.short_description = 'Status'
    status_badge.admin_order_field = 'status'

    def formatted_started_at(self, obj):
        if obj.started_at:
            return obj.started_at.strftime('%d/%m/%Y %H:%M:%S')
        return "-"

    formatted_started_at.short_description = "Início"
    formatted_started_at.admin_order_field = 'started_at'

    def formatted_ended_at(self, obj):
        if obj.ended_at:
            return obj.ended_at.strftime('%d/%m/%Y %H:%M:%S')
        return "-"

    formatted_ended_at.short_description = "Fim"
    formatted_ended_at.admin_order_field = 'ended_at'

    def task_duration(self, obj):
        if obj.started_at and obj.ended_at:
            duration = obj.ended_at - obj.started_at
            return str(timedelta(seconds=int(duration.total_seconds())))

        if obj.started_at and not obj.ended_at and obj.status == 'running':
            return "Em execução"

        return "-"

    task_duration.short_description = "Duração"

    def formated_created(self, obj):
        if obj.criados:
            return obj.criados.strftime('%d/%m/%Y %H:%M:%S')
        return "-"

    formated_created.short_description = "Data"
    formated_created.admin_order_field = 'criados'    
    

@admin.register(EmailAberturaST)
class EmailAberturaSTAdmin(admin.ModelAdmin):
    list_display = ["email", "get_projetos", "get_tipos", "ativo"]
    filter_horizontal = ["projetos", "atividade"]
    list_filter = ["ativo", "projetos", "atividade"]
    search_fields = ["email", "projetos__nome", "atividade__tipo"]

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.prefetch_related("projetos", "atividade")

    def get_projetos(self, obj):
        projetos = []

        for projeto in obj.projetos.all():
            nome = (projeto.nome or "").replace("Projeto ", "").strip()
            partes = nome.split()
            projetos.append(partes[0] if partes else "-")

        return ", ".join(projetos) if projetos else "-"

    get_projetos.short_description = "Projetos"

    def get_tipos(self, obj):
        tipos = sorted({
            atividade.tipo
            for atividade in obj.atividade.all()
            if atividade.tipo
        })

        return ", ".join(tipos) if tipos else "-"

    get_tipos.short_description = "Atividades"    
    
@admin.register(TiposAtividadeEmails)
class TiposAtividadesEmailsAdmin(admin.ModelAdmin):
    list_display = ['tipo']
    
# list_display = ("criados", "projeto", "email", 'ativo')





@admin.register(AlertRule)
class AlertRuleAdmin(admin.ModelAdmin):
    # ---- colunas da lista ----
    list_display = (
        "nome",
        "descricao",
        "get_cultura",
        "get_variedade",
        "target_day",
        "lead_days",
        "get_janela_dias",
        "get_intervalo_datas_br",
        "plantios_na_janela",
        "get_freq",
        "get_weekday_label",
        "send_email",
        "send_whatsapp",
        "ativo",
        "get_criados_br",
        "get_modificado_br",
    )
    list_display_links = ("nome",)
    list_per_page = 50
    ordering = ("-ativo", "nome")

    # ---- filtros/busca ----
    list_filter = (
        "ativo",
        "freq",
        "weekday",
        "send_email",
        "send_whatsapp",
        "cultura",
        "variedade",
    )
    search_fields = (
        "nome",
        "descricao",
        "variedade__variedade",
        "variedade__cultura__cultura",
    )
    autocomplete_fields = ("cultura", "variedade")

    # ---- somente leitura e layout ----
    readonly_fields = ("criados", "modificado")
    fieldsets = (
        ("Identificação", {
            "fields": (
                ("ativo",),
                ("nome", "descricao"),
                ("observacao",),
            )
        }),
        ("Filtro (escopo da regra)", {
            "fields": (
                ("cultura", "variedade"),
            )
        }),
        ("Janela (dias após o plantio)", {
            "fields": (
                ("target_day", "lead_days"),
            )
        }),
        ("Recorrência e canais", {
            "fields": (
                ("freq", "weekday"),
                ("send_email", "send_whatsapp"),
            )
        }),
        ("Sistema", {
            "fields": (
                ("criados", "modificado"),
            )
        }),
    )

    # ---- otimização da queryset ----
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        # Evita N+1 em cultura/variedade e não traz campos grandes desnecessários
        return (
            qs.select_related("cultura", "variedade", "variedade__cultura")
              .defer("observacao")
        )

    # ---- helpers de exibição ----
    def get_cultura(self, obj):
        return obj.cultura.cultura if obj.cultura_id else "—"
    get_cultura.short_description = "Cultura"

    def get_variedade(self, obj):
        return obj.variedade.variedade if obj.variedade_id else "—"
    get_variedade.short_description = "Variedade"

    def get_janela_dias(self, obj):
        start, end = obj.window_days
        return f"{start}–{end} dias"
    get_janela_dias.short_description = "Janela (dias)"

    def get_intervalo_datas_br(self, obj):
        today = timezone.localdate()
        dmin, dmax = obj.window_date_range_for_today(today)
        dmin_br = date_format(dmin, format="SHORT_DATE_FORMAT", use_l10n=True)
        dmax_br = date_format(dmax, format="SHORT_DATE_FORMAT", use_l10n=True)
        return f"{dmin_br} – {dmax_br}"
    get_intervalo_datas_br.short_description = "Intervalo (datas plantio)"

    def plantios_na_janela(self, obj):
        """
        Mostra contagem dos plantios que caem na janela HOJE.
        (Se tiver muitas regras/plantios, considere cachear ou anotar via batch)
        """
        today = timezone.localdate()
        return obj.filtered_plantios_in_window(today=today).count()
    plantios_na_janela.short_description = "Plantios na janela"

    def get_freq(self, obj):
        # exibe o label da choice
        return dict(obj.FREQ_CHOICES).get(obj.freq, obj.freq)
    get_freq.short_description = "Frequência"

    def get_weekday_label(self, obj):
        mapa = {
            0: "Seg",
            1: "Ter",
            2: "Qua",
            3: "Qui",
            4: "Sex",
            5: "Sáb",
            6: "Dom",
        }
        return mapa.get(obj.weekday, obj.weekday)
    get_weekday_label.short_description = "Dia (semana)"

    def get_criados_br(self, obj):
        return date_format(obj.criados, format="SHORT_DATETIME_FORMAT", use_l10n=True)
    get_criados_br.short_description = "Criado em"

    def get_modificado_br(self, obj):
        return date_format(obj.modificado, format="SHORT_DATETIME_FORMAT", use_l10n=True)
    get_modificado_br.short_description = "Atualizado em"

from django.contrib import admin
from django.http import JsonResponse, HttpResponse
from django.urls import path, reverse
from django.utils.html import format_html
from django.core.serializers.json import DjangoJSONEncoder
import json

from .models import FarmPolygon


@admin.register(FarmPolygon)
class FarmPolygonAdmin(admin.ModelAdmin):
    change_list_template = "admin/teste_farmpolygon.html"
    actions = ["export_selected_kml"]

    @admin.action(description="Exportar selecionados em um único KML", permissions=["view"])
    def export_selected_kml(self, request, queryset):
        from .services.farm_polygon_kml import export_farm_polygons_kml

        from .forms_kml_export import FarmPolygonExportForm

        form = FarmPolygonExportForm(request.POST if request.POST.get("export_kml_confirm") else None)
        if not request.POST.get("export_kml_confirm") or not form.is_valid():
            return TemplateResponse(request, "admin/diamante/farmpolygon/export_kml.html", {
                **self.admin_site.each_context(request),
                "title": "Exportar polígonos em KML",
                "opts": self.model._meta,
                "form": form,
                "selected_ids": request.POST.getlist(helpers.ACTION_CHECKBOX_NAME),
                "select_across": request.POST.get("select_across", "0"),
                "selection_count": queryset.count(),
            })
        try:
            content = export_farm_polygons_kml(queryset.iterator(), **form.cleaned_data)
        except ValueError as error:
            self.message_user(
                request, f"Exportação cancelada. {error} Nenhum item foi exportado.",
                level=messages.ERROR,
            )
            return None
        response = HttpResponse(content, content_type="application/vnd.google-earth.kml+xml")
        response["Content-Disposition"] = 'attachment; filename="poligonos_selecionados.kml"'
        return response

    list_display = (
        "name",
        "farm_name",
        "user_name",
        "mode_badge",
        "status_badges",
        "area_ha",
        "perimeter_pretty",
        "points_count",
        "updated_at",
        "row_actions",
    )

    list_filter = (
        "mode",
        "is_closed",
        "is_active",
        "created_at",
        "updated_at",
    )

    search_fields = (
        "name",
        "farm_name",
        "user_name",
        "submitted_email",
        "observation",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
        "points_pretty",
        "map_preview",
    )

    fieldsets = (
        ("Dados principais", {
            "fields": (
                "name",
                "farm_name",
                "user_name",
                "submitted_email",
                "mode",
                "is_closed",
                "is_active",
            )
        }),
        ("Geometria", {
            "fields": (
                "map_preview",
                "points",
                "points_pretty",
                "area_m2",
                "perimeter_m",
            )
        }),
        ("Extras", {
            "fields": (
                "observation",
            )
        }),
        ("Datas", {
            "fields": (
                "created_at",
                "updated_at",
            )
        }),
    )

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                "<int:polygon_id>/preview/",
                self.admin_site.admin_view(self.preview_polygon_view),
                name="diamante_farmpolygon_preview",
            ),
            path(
                "<int:polygon_id>/export-kml/",
                self.admin_site.admin_view(self.export_kml_view),
                name="diamante_farmpolygon_export_kml",
            ),
        ]
        return custom_urls + urls

    def preview_polygon_view(self, request, polygon_id):
        obj = self.get_object(request, polygon_id)
        if not obj:
            return JsonResponse({"error": "Polígono não encontrado"}, status=404)

        return JsonResponse(
            {
                "id": obj.id,
                "name": obj.name,
                "farm_name": obj.farm_name,
                "user_name": obj.user_name,
                "submitted_email": obj.submitted_email,
                "mode": obj.get_mode_display() if hasattr(obj, "get_mode_display") else obj.mode,
                "is_closed": obj.is_closed,
                "is_active": obj.is_active,
                "area_m2": float(obj.area_m2) if obj.area_m2 is not None else None,
                "perimeter_m": float(obj.perimeter_m) if obj.perimeter_m is not None else None,
                "observation": obj.observation or "",
                "points": obj.points or [],
                "edit_url": reverse(
                    f"admin:{obj._meta.app_label}_{obj._meta.model_name}_change",
                    args=[obj.pk]
                ),
                "kml_url": reverse("admin:diamante_farmpolygon_export_kml", args=[obj.pk]),
            },
            encoder=DjangoJSONEncoder,
        )

    def export_kml_view(self, request, polygon_id):
        obj = self.get_object(request, polygon_id)
        if not obj:
            return HttpResponse("Polígono não encontrado", status=404)

        points = obj.points or []
        if not points:
            return HttpResponse("Polígono sem pontos", status=400)

        coordinates = []
        for p in points:
            lng = p.get("lng") or p.get("longitude") or p.get("lon")
            lat = p.get("lat") or p.get("latitude")
            if lat is None or lng is None:
                continue
            coordinates.append(f"{lng},{lat},0")

        if obj.is_closed and coordinates and coordinates[0] != coordinates[-1]:
            coordinates.append(coordinates[0])

        geometry = (
            "<Polygon><outerBoundaryIs><LinearRing><coordinates>"
            + " ".join(coordinates)
            + "</coordinates></LinearRing></outerBoundaryIs></Polygon>"
            if obj.is_closed
            else "<LineString><coordinates>"
            + " ".join(coordinates)
            + "</coordinates></LineString>"
        )

        kml = f'''<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <name>{obj.name}</name>
    <Placemark>
      <name>{obj.name}</name>
      <description>Fazenda: {obj.farm_name}</description>
      {geometry}
    </Placemark>
  </Document>
</kml>'''

        response = HttpResponse(kml, content_type="application/vnd.google-earth.kml+xml")
        response["Content-Disposition"] = f'attachment; filename="{obj.name}.kml"'
        return response

    def mini_map(self, obj):
        return format_html(
            '<div class="fp-mini-map" data-points=\'{}\' data-closed="{}"></div>',
            json.dumps(obj.points or [], ensure_ascii=False),
            "true" if obj.is_closed else "false",
        )
    mini_map.short_description = "Mapa"

    def points_count(self, obj):
        return len(obj.points or [])
    points_count.short_description = "Pontos"

    def area_ha(self, obj):
        if not obj.area_m2:
            return "-"
        return f"{float(obj.area_m2) / 10000:.2f} ha"
    area_ha.short_description = "Área"

    def perimeter_pretty(self, obj):
        if not obj.perimeter_m:
            return "-"
        return f"{float(obj.perimeter_m):.2f} m"
    perimeter_pretty.short_description = "Perímetro"

    def points_pretty(self, obj):
        return json.dumps(obj.points or [], indent=2, ensure_ascii=False)
    points_pretty.short_description = "Points formatado"

    def mode_badge(self, obj):
        color = "#2563eb" if obj.mode == FarmPolygon.MODE_MANUAL else "#7c3aed"
        label = obj.get_mode_display() if hasattr(obj, "get_mode_display") else obj.mode
        return format_html(
            '<span class="fp-badge" style="background:{}15;color:{};">{}</span>',
            color,
            color,
            label,
        )
    mode_badge.short_description = "Modo"

    def status_badges(self, obj):
        closed = (
            '<span class="fp-badge" style="background:#16a34a15;color:#16a34a;">Fechado</span>'
            if obj.is_closed else
            '<span class="fp-badge" style="background:#f59e0b15;color:#b45309;">Aberto</span>'
        )
        active = (
            '<span class="fp-badge" style="background:#16a34a15;color:#16a34a;">Ativo</span>'
            if obj.is_active else
            '<span class="fp-badge" style="background:#ef444415;color:#b91c1c;">Inativo</span>'
        )
        return format_html('{} {}', format_html(closed), format_html(active))
    status_badges.short_description = "Status"

    def row_actions(self, obj):
        preview_url = reverse("admin:diamante_farmpolygon_preview", args=[obj.pk])
        kml_url = reverse("admin:diamante_farmpolygon_export_kml", args=[obj.pk])
        edit_url = reverse(f"admin:{obj._meta.app_label}_{obj._meta.model_name}_change", args=[obj.pk])

        return format_html(
            '''
            <div class="fp-row-actions">
                <button type="button" class="button fp-preview-btn" data-preview-url="{}">Preview</button>
                <a class="button fp-kml-btn" href="{}">KML</a>
                <a class="button fp-edit-btn" href="{}">Editar</a>
            </div>
            ''',
            preview_url,
            kml_url,
            edit_url,
        )
    row_actions.short_description = "Ações"

    def map_preview(self, obj):
        if not obj.pk:
            return "Salve o objeto para visualizar o mapa."
        preview_url = reverse("admin:diamante_farmpolygon_preview", args=[obj.pk])
        return format_html(
            '''
            <div class="fp-form-preview-wrap">
                <div class="fp-form-preview-header">
                    <strong>Preview do polígono</strong>
                </div>
                <div id="fp-form-map"
                     class="fp-form-map"
                     data-preview-url="{}"></div>
            </div>
            ''',
            preview_url,
        )
    map_preview.short_description = "Mapa"
    
@admin.register(FarmboxPlantioSyncState)
class FarmboxPlantioSyncStateAdmin(admin.ModelAdmin):
    list_display = (
        "safra",
        "last_sync_at",
        "last_total_received",
        "ativo",
    )
    search_fields = ("safra__safra",)
    list_filter = ("ativo", "safra")
    readonly_fields = (
        "last_sync_at",
        "last_updated_since_ms",
        "last_total_received",
        "last_result",
    )


from diamante.models import FarmWarehouse, FarmStockBalance, FarmStockMovement, FarmStockPending

from diamante.models import FarmWarehouseProject
from django.forms.models import BaseInlineFormSet
from django.core.exceptions import ValidationError as WarehouseValidationError


class WarehouseProjectFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        for form in self.forms:
            data = form.cleaned_data
            if not data:
                continue
            projeto = data.get("projeto")
            if projeto and projeto.fazenda_id != self.instance.fazenda_id:
                raise WarehouseValidationError("Vincule somente projetos da mesma fazenda.")
            if data.get("is_default") and not self.instance.active:
                raise WarehouseValidationError("Almoxarifado inativo não pode ser padrão.")


class WarehouseProjectInline(admin.StackedInline):
    model = FarmWarehouseProject
    formset = WarehouseProjectFormSet
    verbose_name = "Vínculo com projeto"
    verbose_name_plural = "Projetos vinculados"
    fields = ("projeto", "is_default", "active")
    extra = 0
    can_delete = False

    def get_formset(self, request, obj=None, **kwargs):
        formset = super().get_formset(request, obj, **kwargs)
        fields = formset.form.base_fields
        fields["projeto"].label = "Projeto"
        fields["is_default"].label = "Almoxarifado padrão do projeto"
        fields["active"].label = "Vínculo ativo"
        if obj and obj.fazenda_id:
            fields["projeto"].queryset = fields["projeto"].queryset.filter(fazenda_id=obj.fazenda_id)
        return formset


@admin.register(FarmWarehouse)
class FarmWarehouseAdmin(admin.ModelAdmin):
    list_display = ("name", "fazenda", "active", "filial", "armazem", "stock_enabled_at")
    readonly_fields = ("stock_enabled_at",)
    list_filter = ("active", "fazenda")
    search_fields = ("name", "fazenda__nome", "filial", "armazem")
    inlines = [WarehouseProjectInline]

    def get_readonly_fields(self, request, obj=None):
        return (*self.readonly_fields, "fazenda") if obj else self.readonly_fields

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(FarmWarehouseProject)
class FarmWarehouseProjectAdmin(admin.ModelAdmin):
    list_display = ("projeto", "warehouse", "is_default", "active", "created_at")
    list_filter = ("active", "is_default", "warehouse__fazenda")
    search_fields = ("projeto__nome", "warehouse__name", "warehouse__filial", "warehouse__armazem")
    list_select_related = ("projeto", "warehouse", "warehouse__fazenda")
    readonly_fields = ("created_at",)

    def get_readonly_fields(self, request, obj=None):
        # Do not repoint a historical link; deactivate it and create another.
        return (*self.readonly_fields, "warehouse", "projeto") if obj else self.readonly_fields

    def has_delete_permission(self, request, obj=None):
        return False


class FarmStockReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(FarmStockBalance)
class FarmStockBalanceAdmin(FarmStockReadOnlyAdmin):
    list_display = ("warehouse", "product", "unit", "quantity", "updated_at")
    list_filter = ("warehouse", "unit")
    search_fields = ("product__produto", "warehouse__name")


@admin.register(FarmStockMovement)
class FarmStockMovementAdmin(FarmStockReadOnlyAdmin):
    list_display = ("warehouse", "product", "kind", "quantity", "balance_after", "application_code", "created_at")
    list_filter = ("warehouse", "kind")
    search_fields = ("product__produto", "application_code", "operation_id")


@admin.register(FarmStockPending)
class FarmStockPendingAdmin(FarmStockReadOnlyAdmin):
    list_display = ("operation_id", "warehouse", "application_code", "state", "created_at")
    list_filter = ("warehouse", "state")


from diamante.models import ProtheusIntegrationEvent, FarmStockReceipt, FarmStockReceiptItem


FISCAL_RECONCILIATION_LABELS = {
    'reconciled': ('Conciliado', '#237344'),
    'cancelled': ('Cancelada', '#b32626'),
    'not_imported': ('Não importado', '#64748b'),
    'unassigned': ('Sem destino', '#a15c00'),
    'pending': ('Aguardando conferência', '#a15c00'),
    'partial': ('Parcial', '#a15c00'),
    'review': ('Divergência / revisão', '#b32626'),
    'not_applicable': ('Não se aplica', '#64748b'),
}


class ProtheusReconciliationFilter(admin.SimpleListFilter):
    title = 'Conciliação no almoxarifado'
    parameter_name = 'stock_reconciliation'

    def lookups(self, request, model_admin):
        return (('yes', 'Conciliado'), ('no', 'Não conciliado'),
                ('not_imported', 'Não importado'), ('unassigned', 'Sem destino'),
                ('pending', 'Aguardando conferência'), ('partial', 'Parcial'),
                ('review', 'Divergência / revisão'), ('cancelled', 'Cancelada'), ('not_applicable', 'Não se aplica'))

    def queryset(self, request, queryset):
        value = self.value()
        if value == 'yes':
            return queryset.filter(stock_reconciliation_state='reconciled')
        if value == 'no':
            return queryset.filter(event_type='nf_received').exclude(stock_reconciliation_state__in=('reconciled', 'cancelled'))
        if value in FISCAL_RECONCILIATION_LABELS:
            return queryset.filter(stock_reconciliation_state=value)
        return queryset


class ProtheusDestinationFilter(admin.SimpleListFilter):
    title = "Destino"
    parameter_name = "destination"

    def lookups(self, request, model_admin):
        return (("ouro_branco", "Ouro Branco — 0206 / 06"),)

    def queryset(self, request, queryset):
        if self.value() == "ouro_branco":
            return queryset.filter(payload__itens__contains=[
                {"filial_destino": "0206", "armazem_destino": "06"}
            ])
        return queryset


@admin.register(ProtheusIntegrationEvent)
class ProtheusIntegrationEventAdmin(FarmStockReadOnlyAdmin):
    change_list_template = 'admin/diamante/protheusintegrationevent/change_list.html'
    actions = ('export_fiscal_excel', 'cancel_receipt_action')

    def has_cancel_receipt_permission(self, request):
        return request.user.is_superuser

    @admin.action(description='Cancelar recebimento fiscal sem conferência', permissions=['cancel_receipt'])
    def cancel_receipt_action(self, request, queryset):
        event_ids = list(queryset.values_list('pk', flat=True)[:2])
        if len(event_ids) != 1:
            self.message_user(request, 'Selecione exatamente um evento fiscal para cancelar.', level=messages.ERROR)
            return None
        return redirect(reverse('admin:diamante_protheusintegrationevent_cancel_receipt', args=[event_ids[0]]))

    @admin.action(description='Exportar selecionados para Excel (.xlsx)', permissions=['view'])
    def export_fiscal_excel(self, request, queryset):
        from .farm_applicacoes.fiscal_export import export_events
        response = HttpResponse(export_events(queryset), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = 'attachment; filename="eventos_fiscais.xlsx"'
        return response


    def get_urls(self):
        from .farm_applicacoes.nfe_admin import xml_import_view
        from .farm_applicacoes.receipt_cancel_admin import cancel_receipt_view
        return [path('<int:event_id>/cancel-receipt/', self.admin_site.admin_view(
            lambda request, event_id: cancel_receipt_view(self, request, event_id)),
            name='diamante_protheusintegrationevent_cancel_receipt'),
            path('import-xml/', self.admin_site.admin_view(lambda request: xml_import_view(self, request)),
            name='diamante_protheusintegrationevent_import_xml')] + super().get_urls()

    ordering = ("-received_at", "-pk")
    list_display = ("received_at_formatted", "event_type", "document", "origin_branch", "destinations", "item_count", "integration_errors", "status", "stock_destination", "stock_reconciliation")
    list_filter = (ProtheusReconciliationFilter, ProtheusDestinationFilter, "event_type", "status", "received_at", "origin_branch")
    search_fields = ("document", "origin_branch", "body_sha256", "payload__icontains")
    date_hierarchy = "received_at"
    readonly_fields = ("event_type", "received_at", "completed_at", "document", "origin_branch",
                       "content_type", "body_sha256", "raw_body", "payload_tree", "enriched_tree", "result_tree", "status", "stock_reconciliation", "stock_destination", "stock_receipt_details")
    fieldsets = (
        ("Identificação", {"fields": ("event_type", "received_at", "completed_at", "document", "origin_branch", "status")}),
        ("Conciliação no almoxarifado", {"fields": ("stock_reconciliation", "stock_destination", "stock_receipt_details")}),
        ("Payload recebido — antes das verificações", {"fields": ("payload_tree",)}),
        ("Payload enriquecido — inclui sucessos e falhas", {"fields": ("enriched_tree",)}),
        ("Resultado do processamento", {"fields": ("result_tree",)}),
        ("Corpo bruto original", {"fields": ("content_type", "body_sha256", "raw_body"), "classes": ("collapse",)}),
    )
    list_per_page = 50

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        receipts = FarmStockReceipt.objects.filter(event_id=OuterRef("pk"))
        active_receipts = receipts.exclude(status="cancelled")
        items = FarmStockReceiptItem.objects.filter(receipt__event_id=OuterRef("pk")).exclude(receipt__status="cancelled")
        # A completed fiscal callback or a suggested product alone never proves physical receipt.
        # Check every line of every destination, including the actual ledger entry.
        invalid_received = items.filter(receipt__status="received").filter(
            Q(confirmed_at__isnull=True) | Q(product_id__isnull=True) |
            Q(expected_quantity__isnull=True) | Q(received_quantity__isnull=True) |
            Q(expected_quantity__lte=0) | Q(movement_id__isnull=True) |
            Q(movement__reversal__isnull=False) |
            ~Q(received_quantity=F("expected_quantity")) |
            ~Q(movement__quantity=F("received_quantity")) |
            ~Q(movement__product_id=F("product_id")) |
            ~Q(movement__warehouse_id=F("receipt__warehouse_id")) |
            ~Q(movement__unit=F("unit")) | ~Q(movement__kind="entry")
        )
        qs = qs.annotate(stock_has_receipts=Exists(receipts),
            stock_has_active=Exists(active_receipts),
            stock_has_review=Exists(receipts.filter(status="review")),
            stock_has_unassigned=Exists(active_receipts.filter(Q(warehouse_id__isnull=True) | Q(status="unassigned"))),
            stock_has_partial=Exists(receipts.filter(status="partial")),
            stock_has_pending=Exists(receipts.filter(status="pending")),
            stock_has_open=Exists(active_receipts.exclude(status="received")),
            stock_has_empty=Exists(active_receipts.filter(items__isnull=True)),
            stock_has_invalid=Exists(invalid_received),
            stock_has_confirmed=Exists(items.filter(confirmed_at__isnull=False)))
        return qs.annotate(stock_reconciliation_state=Case(
            When(~Q(event_type="nf_received"), then=Value("not_applicable")),
            When(stock_has_receipts=False, then=Value("not_imported")),
            When(stock_has_active=False, then=Value("cancelled")),
            When(Q(stock_has_review=True) | Q(stock_has_empty=True) | Q(stock_has_invalid=True), then=Value("review")),
            When(stock_has_unassigned=True, then=Value("unassigned")),
            When(Q(stock_has_partial=True) | Q(stock_has_open=True, stock_has_confirmed=True), then=Value("partial")),
            When(stock_has_pending=True, then=Value("pending")),
            When(stock_has_open=True, then=Value("review")),
            default=Value("reconciled"), output_field=CharField(),
        )).prefetch_related(models.Prefetch("stock_receipts",
            queryset=FarmStockReceipt.objects.select_related("warehouse__fazenda").order_by("pk")))

    @admin.display(description="Conciliação", ordering="stock_reconciliation_state")
    def stock_reconciliation(self, obj):
        label, color = FISCAL_RECONCILIATION_LABELS.get(
            obj.stock_reconciliation_state, FISCAL_RECONCILIATION_LABELS["review"])
        return format_html('<strong style="color:{}">{}</strong>', color, label)

    @admin.display(description="Almoxarifado efetivo")
    def stock_destination(self, obj):
        labels = {f"{r.warehouse.fazenda.nome} / {r.warehouse.name}" if r.warehouse_id
                  else "Sem destino" for r in obj.stock_receipts.all()}
        return "; ".join(sorted(labels)) or "—"

    @admin.display(description="Itens conferidos / entradas")
    def stock_receipt_details(self, obj):
        # Detail view only: one query for the complete list of fiscal lines.
        items = list(FarmStockReceiptItem.objects.filter(receipt__event=obj))
        if not items:
            return "—"
        confirmed = sum(i.confirmed_at is not None for i in items)
        mapped = sum(i.product_id is not None for i in items)
        posted = sum(i.movement_id is not None for i in items)
        return f"{confirmed}/{len(items)} conferidos · {mapped}/{len(items)} vinculados a produtos · {posted}/{len(items)} com entrada registrada"

    @admin.display(description="Recebido em", ordering="received_at", empty_value="—")
    def received_at_formatted(self, obj):
        value = obj.received_at
        if value is None:
            return None
        if timezone.is_aware(value):
            value = timezone.localtime(value)
        return value.strftime("%d/%m/%Y -%H:%M")

    @property
    def media(self):
        return super().media + JSONEditorWidget().media

    def _json_tree(self, name, value):
        import json
        # Render through the existing widget, but never interpolate untrusted HTML
        # delimiters from fiscal payloads into its inline initialization script.
        encoded = json.dumps(value, ensure_ascii=True).replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
        widget = JSONEditorWidget(width="100%", height="50vh", mode="view")
        return widget.render(name, encoded, attrs={"id": "id_" + name})

    @admin.display(description="JSON recebido")
    def payload_tree(self, obj):
        return self._json_tree("received_payload", obj.payload)

    @admin.display(description="JSON enriquecido")
    def enriched_tree(self, obj):
        return self._json_tree("enriched_payload", obj.enriched_payload)

    @admin.display(description="JSON do resultado")
    def result_tree(self, obj):
        return self._json_tree("processing_result", obj.result)

    def _items(self, obj):
        items = obj.payload.get("itens") if isinstance(obj.payload, dict) else None
        return items if isinstance(items, list) else []

    @admin.display(description="Filial / armazém destino")
    def destinations(self, obj):
        pairs = {str(item.get("filial_destino") or "—") + " / " + str(item.get("armazem_destino") or "—")
                 for item in self._items(obj) if isinstance(item, dict)}
        return ", ".join(sorted(pairs)) or "—"

    @staticmethod
    def _destination_key(filial, armazem):
        filial = str(filial or "").strip()
        armazem = str(armazem or "").strip()
        if not filial or not armazem:
            return None
        return (
            filial.zfill(4) if filial.isascii() and filial.isdigit() else filial,
            armazem.zfill(2) if armazem.isascii() and armazem.isdigit() else armazem,
        )

    def _destination_catalog(self):
        # These are current mappings, not a historical snapshot of the NF.
        # A destination can serve several projects, so never pick just one.
        catalog = defaultdict(lambda: defaultdict(lambda: {"projects": set(), "warehouses": set()}))

        for filial, armazem, fazenda, projeto in Projeto.objects.exclude(
            protheus_filial=""
        ).exclude(protheus_armazem="").values_list(
            "protheus_filial", "protheus_armazem", "fazenda__nome", "nome"
        ):
            key = self._destination_key(filial, armazem)
            if key:
                catalog[key][fazenda]["projects"].add(projeto)

        for filial, armazem, fazenda, name, active, projeto, link_active in (
            FarmWarehouse.objects.exclude(filial="").exclude(armazem="").values_list(
                "filial", "armazem", "fazenda__nome", "name", "active",
                "project_links__projeto__nome", "project_links__active",
            )
        ):
            key = self._destination_key(filial, armazem)
            if not key:
                continue
            entry = catalog[key][fazenda]
            entry["warehouses"].add(name if active else f"{name} (inativo)")
            if active and link_active and projeto:
                entry["projects"].add(projeto)
        return catalog

    def get_list_display(self, request):
        # The closure is local to this changelist; do not cache DB mappings on
        # the shared ModelAdmin instance or execute queries for every event.
        catalog = None

        @admin.display(description="Fazenda / projetos")
        def destination_names(obj):
            nonlocal catalog
            if catalog is None:
                catalog = self._destination_catalog()
            return self._destination_names(obj, catalog)

        columns = list(super().get_list_display(request))
        columns.insert(columns.index("destinations") + 1, destination_names)
        return tuple(columns)

    def _destination_names(self, obj, catalog):
        items = [item for item in self._items(obj) if isinstance(item, dict)]
        keys = {self._destination_key(item.get("filial_destino"), item.get("armazem_destino"))
                for item in items}
        if not keys or keys == {None}:
            return "—"

        projects_by_farm = defaultdict(set)
        unmapped = False
        for key in sorted(keys - {None}):
            groups = catalog.get(key)
            if not groups:
                unmapped = True
                continue
            for fazenda, entry in groups.items():
                projects_by_farm[fazenda].update(entry["projects"])

        labels = [
            f"{fazenda} ({len(projects)} {'projeto' if len(projects) == 1 else 'projetos'})"
            for fazenda, projects in sorted(projects_by_farm.items())
        ]
        if unmapped:
            labels.append("Sem mapeamento")
        if None in keys:
            labels.append("Destino incompleto")
        return "; ".join(labels)

    @admin.display(description="Itens")
    def item_count(self, obj):
        return len(self._items(obj))

    @admin.display(description="Erros Protheus")
    def integration_errors(self, obj):
        return obj.result.get("erro_count", "—") if isinstance(obj.result, dict) else "—"
