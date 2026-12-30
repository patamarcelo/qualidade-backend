from django.db import models
from django.utils import timezone

from datetime import timedelta
import datetime

from django.db import connection
import json

from .utils import format_date_json
from .farm_applicacoes.project_deletion import delete_project_sequence
import decimal

connection.queries
from django.core.validators import RegexValidator, MinLengthValidator
from django.core.exceptions import ValidationError


from django.db.models import Count, Sum

import uuid
from os.path import join
import os

import dropbox
from django.conf import settings
from decimal import Decimal, ROUND_HALF_UP

# Create your models here.


CULTURA_UI_PRESETS = {
    "Arroz": {
        "class": "culture-rice",
        "color": "rgba(251,191,112,1)",
        "border": "#D97706",
        "icon": "rice.png",
    },
    "Soja": {
        "class": "culture-soy",
        "color": "#35B637",
        "border": "#15803D",
        "icon": "soy.png",
    },
    "Feijão": {
        "class": "culture-beans",
        "color": "#8B4513",
        "border": "#5F2D12",
        "icon": "beans.png",
    },
    "Algodão": {
        "class": "culture-cotton",
        "color": "#F8FAFC",
        "border": "#CBD5E1",
        "icon": "cotton.png",
    },
}


def get_cultura_ui_preset(cultura_nome=None, variedade_nome=None):
    cultura_nome = cultura_nome or ""
    variedade_nome = variedade_nome or ""

    if variedade_nome == "Mungo Preto":
        return {
            "class": "culture-beans-dark",
            "color": "rgba(170,88,57,1)",
            "border": "#7C2D12",
            "icon": "beans2.png",
        }

    if variedade_nome == "Mungo Verde":
        return {
            "class": "culture-beans-green",
            "color": "#82202B",
            "border": "#5F111B",
            "icon": "beans.png",
        }

    if variedade_nome == "Caupi":
        return {
            "class": "culture-caupi",
            "color": "#3F4B7D",
            "border": "#1E293B",
            "icon": "beans.png",
        }

    return CULTURA_UI_PRESETS.get(
        cultura_nome,
        {
            "class": "culture-default",
            "color": "#F1F5F9",
            "border": "#CBD5E1",
            "icon": "x.png",
        },
    )
    
    
class Base(models.Model):
    criados = models.DateTimeField("Criação", auto_now_add=True)
    modificado = models.DateTimeField("Atualização", auto_now=True)
    ativo = models.BooleanField("Ativo", default=True)
    observacao = models.TextField("Observação", blank=True, null=True)

    class Meta:
        abstract = True


# -------------  ------------- ESTRUTURA -------------  -------------#

class CotacaoDolar(models.Model):
    data  = models.DateTimeField(auto_now_add=True)
    valor = models.DecimalField(max_digits=10, decimal_places=4)

    class Meta:
        ordering = ["-data"]

    def __str__(self):
        return f"Cotação em {self.data.strftime('%Y-%m-%d %H:%M')} - R$ {self.valor}"

class Deposito(Base):
    nome = models.CharField("Nome", max_length=100, help_text="Depósito", unique=True)
    id_d = models.PositiveIntegerField("ID_D", unique=True)
    nome_fantasia = models.CharField(
        "Nome Fantasia",
        max_length=100,
        help_text="Depósito / Fantasia",
        unique=True,
        blank=True,
        null=True,
    )

    class Meta:
        ordering = ["nome"]
        verbose_name = "Depósito"
        verbose_name_plural = "Depósitos"

    def __str__(self):
        return self.nome


class Fazenda(Base):
    nome = models.CharField("Nome", max_length=100, help_text="Fazenda", unique=True)
    id_d = models.PositiveIntegerField("ID_D", unique=True)
    id_responsavel_farmbox = models.IntegerField("ID Responsavel FarmBox",  blank=True, null=True)
    id_encarregado_farmbox = models.IntegerField("ID Encarregado FarmBox",  blank=True, null=True)
    
    
    # Novos relacionamentos com os Managers do OpsCheckin
    responsavel_farmbox = models.ForeignKey(
        "opscheckin.Manager",
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name="fazendas_como_responsavel",
        verbose_name="Responsável Farmbox",
        help_text="Manager responsável pelas aplicações no Farmbox.",
    )

    encarregado_farmbox = models.ForeignKey(
        "opscheckin.Manager",
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name="fazendas_como_encarregado",
        verbose_name="Encarregado Farmbox",
        help_text="Manager encarregado das aplicações no Farmbox.",
    )


    capacidade_plantio_ha_dia = models.PositiveIntegerField(
        "Quantidade ha Plantio / dia",
        default=50,
        help_text="Capacidade Projetada Plantio ha/dia",
    )

    class Meta:
        ordering = ["nome"]
        verbose_name = "Fazenda"
        verbose_name_plural = "Fazendas"

    def __str__(self):
        return self.nome


class Projeto(Base):
    farmbox_enabled = models.BooleanField("Aplicações gerenciadas pelo Farmbox", default=True)
    farm_applicacoes_enabled = models.BooleanField("Aplicações gerenciadas pelo FarmApplicacoes", default=False)
    nome = models.CharField("Nome", max_length=100, help_text="Projeto", unique=True)
    id_d = models.IntegerField("ID_D", unique=True)
    id_farmbox = models.IntegerField("ID FarmBox", unique=True, blank=True, null=True)
    storage_id_farmbox = models.IntegerField("Storage ID FarmBox", unique=True, blank=True, null=True)
    protheus_enabled = models.BooleanField("Habilitar abertura de Pré-ST", default=False)
    protheus_filial = models.CharField("Filial Protheus (Pré-ST)", max_length=4, blank=True, default="")
    protheus_armazem = models.CharField("Armazém Protheus (Pré-ST)", max_length=2, blank=True, default="")
    fazenda = models.ForeignKey(Fazenda, on_delete=models.PROTECT)
    quantidade_area_produtiva = models.DecimalField(
        "Area Produtiva",
        help_text="Informar Area Produtiva",
        blank=True,
        null=True,
        max_digits=10,
        decimal_places=2,
    )
    quantidade_area_carr = models.DecimalField(
        "Area Carr",
        help_text="",
        blank=True,
        null=True,
        max_digits=10,
        decimal_places=2,
    )
    quantidade_area_total = models.DecimalField(
        "Area Total",
        help_text="Quantidade Area Total",
        blank=True,
        null=True,
        max_digits=10,
        decimal_places=2,
    )

    capacidade_plantio_ha_dia = models.PositiveIntegerField(
        "Quantidade ha Plantio / dia",
        default=50,
        help_text="Capacidade Projetada Plantio ha/dia",
    )

    map_centro_id = models.JSONField(null=True, blank=True)
    map_zoom = models.DecimalField(
        "Zoom do Mapa",
        help_text="Zoom do Mapa",
        blank=True,
        null=True,
        max_digits=4,
        decimal_places=2,
    )

    class Meta:
        ordering = ["nome"]
        verbose_name = "Projeto"
        verbose_name_plural = "Projetos"

    def __str__(self):
        return f"{self.nome} / {self.fazenda}"


class Talhao(Base):
    id_talhao = models.CharField("ID Talhao", max_length=100, help_text="Talhao")
    id_unico = models.CharField(
        "ID_Unico", help_text="ID_Fazenda + Talhao", unique=True, max_length=10
    )
    fazenda = models.ForeignKey(Projeto, on_delete=models.PROTECT)
    area_total = models.DecimalField("Area Total", max_digits=6, decimal_places=2)
    modulo = models.CharField(
        "Módulo", max_length=20, help_text="Módulo do Talhão", blank=True, null=True
    )

    map_centro_id = models.JSONField(null=True, blank=True)
    map_geo_points = models.JSONField(null=True, blank=True)
    talhao_origem = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True,
        related_name="subtalhoes",
    )
    draw_default = models.BooleanField(
        "Exibir no mapa base da fazenda",
        default=False,
        help_text="Marque para incluir este talhão no desenho base da fazenda.",
    )

    class Meta:
        order_with_respect_to = "fazenda"
        verbose_name = "Talhao"
        verbose_name_plural = "Talhoes"

    def __str__(self):
        nome_proj = (
            self.fazenda.nome.replace("Projeto", "")
            if "Projeto" in self.fazenda.nome
            else self.fazenda.nome
        )
        return f"{nome_proj} - {self.id_talhao}"


# -------------  ------------- PRODUTO -------------  -------------#

UNIDADE_CHOICES = (("l_ha", "LT"), ("kg_ha", "KG"), ("un_ha", "Hectare"))
FORMULACAO_CHOICES = (("liquido", "Líquido"), ("solido", "Sólido"), ('unidade','Unidade'))

TIPO_CHOICES = (
    ("acaricida", "Acaricida"),
    ("adjuvante", "Adjuvante"),
    ("biologico", "Biológico"),
    ("cobertura", "Cobertura"),
    ("fertilizante", "Fertilizante"),
    ("fungicida", "Fungicida"),
    ("herbicida", "Herbicida"),
    ("inseticida", "Inseticida"),
    ("lubrificante", "Lubrificante"),
    ("nutricao", "Nutrição"),
    ("oleo_mineral_vegetal", "Óleo Mineral/Vegetal"),
    ("operacao", 'Operação'),
    ("protetor", "Protetor"),
    ("regulador", "Regulador"),
    ("semente", "Semente"),
)


class Defensivo(Base):
    produto = models.CharField("Descrição Defensivo", max_length=140, unique=True)
    unidade_medida = models.CharField(
        "Unidade de Medida", max_length=20, choices=UNIDADE_CHOICES
    )
    formulacao = models.CharField(
        "Formulação", max_length=40, choices=FORMULACAO_CHOICES
    )
    tipo = models.CharField("Tipo", max_length=40, choices=TIPO_CHOICES)
    
    id_farmbox = models.IntegerField("ID FarmBox", blank=True, null=True)

    class Meta:
        ordering = ["produto"]
        verbose_name = "Defensivo"
        verbose_name_plural = "Defensivos"

    def __str__(self):
        return self.produto


class AgrofitProduto(models.Model):
    registro_mapa = models.CharField("Registro MAPA", max_length=40, unique=True)
    marcas_comerciais = models.JSONField("Marcas comerciais", default=list)
    busca_normalizada = models.TextField("Busca normalizada", blank=True)
    dados_completos = models.JSONField("Resposta integral Agrofit", default=dict)
    ativo = models.BooleanField("Presente no catálogo", default=True, db_index=True)
    sincronizado_em = models.DateTimeField("Última sincronização")

    class Meta:
        verbose_name = "Produto Agrofit"
        verbose_name_plural = "Catálogo Agrofit"
        ordering = ["registro_mapa"]

    def __str__(self):
        return " / ".join(self.marcas_comerciais) or self.registro_mapa


class Cultura(Base):
    cultura = models.CharField(
        "Cultura", max_length=100, help_text="Cultura", unique=True
    )
    id_d = models.PositiveIntegerField("ID_D", unique=True)
    id_farmbox = models.IntegerField("ID FarmBox", unique=True, blank=True, null=True)
    id_protheus_planejamento = models.CharField(
        "ID Cultura", max_length=20, null=True, blank=True, help_text=" ID Cultura Planejamento Agrícola Protheus"
    )
    tipo_producao = models.CharField(
        "Tipo Produção", max_length=20, null=True, blank=True
    )

    map_color = models.CharField(
        "Cor no Mapa", max_length=150, null=True, blank=True, unique=True
    )
    map_color_line = models.CharField(
        "Cor do Contorno no Mapa", max_length=150, null=True, blank=True, unique=True
    )

    class Meta:
        ordering = ["cultura"]
        verbose_name = "Cultura"
        verbose_name_plural = "Culturas"
        indexes = [models.Index(fields=["cultura"])]

    def __str__(self):
        return self.cultura


class Variedade(Base):
    variedade = models.CharField("Variedade", max_length=100, unique=True)
    id_farmbox = models.IntegerField("ID FarmBox", unique=True, blank=True, null=True)
    nome_fantasia = models.CharField(
        "Nome Fant.", max_length=100, blank=True, null=True
    )
    id_protheus_planejamento_second_option = models.CharField(
        "ID Cultura/Variedade", max_length=20, null=True, blank=True, help_text=" ID Cultura/Variedade Planejamento Agrícola Protheus"
    )
    
    id_cultura_dif_protheus_planejamento = models.CharField(
        "ID Cultura", max_length=20, null=True, blank=True, help_text=" ID Cultura Planejamento Agrícola Protheus / mesma cultura diferentes codigos ( feijao)"
    )
    
    cultura = models.ForeignKey(Cultura, on_delete=models.PROTECT)
    dias_ciclo = models.PositiveIntegerField("Quantidade Dias do Ciclo", default=0)
    dias_germinacao = models.PositiveIntegerField(
        "Quantidade Dias da Germinação", default=5
    )

    map_oppacity = models.CharField(
        "Opacidade no Mapa", max_length=150, null=True, blank=True
    )

    class Meta:
        ordering = ["variedade"]
        verbose_name = "Variedade"
        verbose_name_plural = "Variedades"
        indexes = [models.Index(fields=["variedade"])]

    def __str__(self):
        return self.variedade


#  ------------- ------------- PRODUCAO -------------  -------------#
class Safra(Base):
    safra = models.CharField("Safra", max_length=100, help_text="Safra", unique=True)
    id_farmbox = models.IntegerField("ID FarmBox", unique=True, blank=True, null=True)
    class Meta:
        # ordering = ["safra"]
        verbose_name = "Safra"
        verbose_name_plural = "Safras"
        indexes = [models.Index(fields=["safra"])]

    def __str__(self):
        return self.safra


class Ciclo(Base):
    ciclo = models.PositiveBigIntegerField("ciclo", help_text="Ciclo", unique=True)

    class Meta:
        # ordering = ["ciclo"]
        verbose_name = "Ciclo"
        verbose_name_plural = "Ciclos"
        indexes = [models.Index(fields=["ciclo"])]

    def __str__(self):
        return str(self.ciclo)

class Maquina(Base):
    nome       = models.CharField("Nome", max_length=120)
    tipo       = models.CharField("Tipo", max_length=120, blank=True, default="")  # trator, pulverizador, drone...
    referencia = models.CharField("Referencia", max_length=100, blank=True, default="")
    patrimonio = models.CharField("Patrimônio", max_length=40, blank=True, default="")
    chassi     = models.CharField("Chassi", max_length=150, blank=True, default="")

    # ✅ onde ela está (opcional)
    fazenda = models.ForeignKey(
        Fazenda,
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name="maquinas",
        help_text="Fazenda onde esta máquina normalmente fica (opcional).",
    )

    class Meta:
        ordering = ["nome"]
        verbose_name = "Máquina"
        verbose_name_plural = "Máquinas"

    def __str__(self):
        if self.fazenda:
            return f"{self.nome} ({self.fazenda.nome})"
        return self.nome

class Programa(Base):
    nome = models.CharField(
        "Nome Programa",
        max_length=120,
        help_text="Nome do Programa",
        blank=True,
        null=True,
    )
    nome_fantasia = models.CharField(
        "Nome Fantasia Programa",
        max_length=40,
        help_text="Nome Fantasia do Programa",
        blank=True,
        null=True,
    )
    safra = models.ForeignKey(Safra, on_delete=models.PROTECT, blank=True, null=True)
    ciclo = models.ForeignKey(Ciclo, on_delete=models.PROTECT, blank=True, null=True)
    cultura = models.ForeignKey(
        Cultura, on_delete=models.PROTECT, blank=True, null=True
    )
    variedade = models.ManyToManyField(Variedade, blank=True, default=None, related_name="variedade_programa")
    programa_por_data = models.BooleanField(
        "Regra por data",
        default=True,
        help_text="Define se o programa é calculado por data",
    )
    programa_por_estagio = models.BooleanField(
        "Regra por estágio",
        default=False,
        help_text="Define se o programa é calculado por Estágio",
    )

    start_date = models.DateField(
        help_text="dd/mm/aaaa - Data Prevista Inínicio Programa / Plantio",
        blank=True,
        null=True,
    )

    end_date = models.DateField(
        help_text="dd/mm/aaaa - Data Prevista Término Programa / Plantio",
        blank=True,
        null=True,
    )

    versao = models.IntegerField("Versão Atual", blank=True, null=True, default=1)

    class Meta:
        # ordering = ["variedade"]
        verbose_name = "Programa"
        verbose_name_plural = "Programas"
        indexes = [models.Index(fields=["nome"])]

    def __str__(self):
        return f"{self.nome}"


class Operacao(Base):
    estagio = models.CharField(
        "Estagio", max_length=120, help_text="Nome do Estágio", blank=True, null=True
    )
    operacao_numero = models.IntegerField("Número da Operação", blank=True, null=True)
    programa = models.ForeignKey(
        Programa,
        on_delete=models.PROTECT,
        related_name="programa_related_operacao",
        blank=True,
        null=True,
    )
    prazo_dap = models.IntegerField("DAP - Dias Após Plantio", blank=True, null=True)
    prazo_emergencia = models.IntegerField("Dias da Emergencia", blank=True, null=True)

    base_dap = models.BooleanField(
        "Prazo Base da Operação por DAP",
        default=False,
        help_text="Informar se a Operação é pelo prazo do Plantio",
    )

    base_emergencia = models.BooleanField(
        "Prazo Base da Operação por Emergencia",
        default=False,
        help_text="Informar se a Operação é pelo prazo de Emergencia",
    )

    estagio_iniciado = models.BooleanField(
        "Estagio Iniciado",
        default=False,
        help_text="Informar quando o estágio iniciar",
    )
    estagio_finalizado = models.BooleanField(
        "Estagio Finalizado",
        default=False,
        help_text="Informar quando o estágio finalizar",
    )

    base_operacao_anterior = models.BooleanField(
        "Base ültima Operação",
        default=False,
        help_text="Infomrar se esta operação tem como base a data de aplicação da Operação anterior",
    )

    dias_base_operacao_anterior = models.IntegerField(
        "Dias de Janela Após a aplicação anterior", blank=True, null=True
    )

    obs = models.TextField("Observação", max_length=500, blank=True)

    map_color = models.CharField("Cor no Mapa", max_length=150, null=True, blank=True)
    
    maquina = models.ForeignKey(
        Maquina,
        on_delete=models.PROTECT,
        blank=True,
        null=True,
        related_name="operacoes",
    )

    @property
    def operation_to_dict(self):
        query = Aplicacao.objects.select_related("operacao").filter(
            ativo=True, operacao=self.id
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

        return produtos

    @property
    def operation_done_to_add(self):
        query = Aplicacao.objects.select_related("operacao").filter(
            ativo=True, operacao=self.id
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
        operation = {
            "dap": self.prazo_dap,
            "estagio": self.estagio,
            "aplicado": False,
            "enviado_farmbox": False,
            "produtos": produtos,
            "data prevista": "",
        }
        return operation

    class Meta:
        unique_together = ("estagio", "programa")
        ordering = ["programa", "operacao_numero"]
        verbose_name = "Programa - Operação"
        verbose_name_plural = "Programas - Operações"

    def __str__(self):
        return self.estagio


class MoedaChoices(models.TextChoices):
    BRL = 'BRL', 'R$'
    USD = 'USD', 'USD'

class Aplicacao(Base):
    operacao = models.ForeignKey(
        Operacao, on_delete=models.PROTECT, related_name="programa_related_aplicacao"
    )
    defensivo = models.ForeignKey(Defensivo, on_delete=models.PROTECT)
    dose = models.DecimalField(
        "Dose KG/LT por ha",
        help_text="Dose aplicada de Kg ou Lt por ha.",
        max_digits=10,
        decimal_places=4,
    )
    obs = models.TextField("Observação", max_length=500, blank=True)
    
    preco = models.DecimalField("Preço unitário", max_digits=10, decimal_places=4, default=0, blank=True, null=True)
    moeda = models.CharField("Moeda", max_length=3, choices=MoedaChoices.choices, default=MoedaChoices.BRL, blank=True, null=True)
    valor_final = models.DecimalField("Valor final (R$)", max_digits=12, decimal_places=4, editable=False, default=0, blank=True, null=True)
    valor_aplicacao = models.DecimalField("Valor total aplicado (R$)", max_digits=14, decimal_places=4, editable=False, default=0, blank=True, null=True)

    class Meta:
        unique_together = ("operacao", "defensivo", "ativo", "dose")
        ordering = ["operacao", "defensivo"]
        verbose_name = "Programa - Operações/Aplicações"
        verbose_name_plural = "Programas - Operações/Aplicações"

    def __str__(self):
        return f"{self.defensivo} - {self.dose} - {self.ativo} - {self.operacao.programa.nome_fantasia}"
    
    def calcular_valores(self):
        if self.preco is None or self.dose is None:
            self.valor_final = None
            self.valor_aplicacao = None
            return

        if self.moeda == MoedaChoices.USD:
            try:
                cotacao = CotacaoDolar.objects.latest("data").valor
            except CotacaoDolar.DoesNotExist:
                cotacao = Decimal("0")
            self.valor_final = (self.preco * cotacao).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        else:
            self.valor_final = self.preco

        self.valor_aplicacao = (self.valor_final * self.dose).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    def save(self, *args, **kwargs):
        if self.preco is not None and self.dose is not None:
            self.calcular_valores()
        super().save(*args, **kwargs)


#  ------------- ------------- xxxxxxxxxx -------------  -------------#


class Plantio(Base):
    safra = models.ForeignKey(Safra, on_delete=models.PROTECT)
    ciclo = models.ForeignKey(Ciclo, on_delete=models.PROTECT)
    talhao = models.ForeignKey(
        Talhao, related_name="plantios", on_delete=models.PROTECT
    )
    programa = models.ForeignKey(
        Programa,
        on_delete=models.PROTECT,
        related_name="programa_related_plantio",
        blank=True,
        null=True,
        limit_choices_to={"ativo": True},
    )
    variedade = models.ForeignKey(
        Variedade,
        on_delete=models.PROTECT,
        blank=True,
        null=True,
    )
    finalizado_plantio = models.BooleanField(
        "Finalizado Plantio", default=False, help_text="Finalizado o Plantio"
    )
    
    inicializado_plantio = models.BooleanField(
        "Plantio Começou", default=False, help_text="Informar se começou o plantio"
    )
    finalizado_colheita = models.BooleanField(
        "Finalizado Colheita", default=False, help_text="Finalizada a Colheita"
    )

    area_aproveito = models.BooleanField(
        "Area Aprov.", default=False, help_text="Apontar caso seja Area de Aproveito"
    )
    
    area_planejamento_plantio = models.DecimalField(
        "Area Planejada para o Plantio", help_text="Area Planejada / ha", max_digits=8, decimal_places=2, default=0, blank=True, null=True
    )
    
    area_colheita = models.DecimalField(
        "Area Colheita", help_text="Area Plantada / ha", max_digits=8, decimal_places=2
    )
    area_parcial = models.DecimalField(
        "Area P. Colhida",
        help_text="Area Parcial / ha",
        max_digits=8,
        decimal_places=2,
        blank=True,
        null=True,
    )

    data_plantio = models.DateField(
        help_text="dd/mm/aaaa - Data Efetiva de Plantio",
        blank=True,
        null=True,
    )

    data_prevista_plantio = models.DateField(
        help_text="dd/mm/aaaa - Data Projetada para o Plantio",
        blank=True,
        null=True,
    )

    data_prevista_colheita = models.DateField(
        help_text="dd/mm/aaaa - Data Projetada para a Colheita",
        blank=True,
        null=True,
    )
    
    data_prevista_colheita_real = models.DateField(
        help_text="dd/mm/aaaa - Data Real prevista para a Colheita",
        blank=True,
        null=True,
    )

    data_emergencia = models.DateField(
        help_text="dd/mm/aaaa - Data Emergencia Talhao ", blank=True, null=True
    )

    veiculos_carregados = models.IntegerField("Veículos Carregados / Talhao", default=0)

    area_aferida = models.BooleanField(
        "Área Aferida",
        default=False,
        help_text="Informa se houve a medição da área após o plantio",
    )

    plantio_descontinuado = models.BooleanField(
        "Plantio Descontinuado", default=False, help_text="Plantio interrompido ?"
    )

    replantio = models.BooleanField(
        "Replantio",
        default=False,
        help_text="Apontar caso tenha ocorrido replantio nesta Parcela / Safra / Ciclo",
    )
    
    planner_divisoes = models.JSONField(default=list, blank=True, editable=False)

    farmbox_update_geometry = models.BooleanField(
        "Atualizar geometria via Farmbox", default=True
    )
    farmbox_update = models.BooleanField(
        "Atualziar via Farmbox",
        default=True,
        help_text="Falso caso não seja pra atualizar com os dados do Farmbox",
    )

    talhao_desativado = models.BooleanField(
        "Parcela Desativada",
        default=False,
        help_text="Apontar caso a Parcela tenha sido desativada nesta Safra / Ciclo",
    )

    cronograma_programa = models.JSONField(null=True, blank=True)
    map_centro_id = models.JSONField(null=True, blank=True)
    map_geo_points = models.JSONField(null=True, blank=True)
    id_farmbox = models.PositiveIntegerField(
        "ID Plantio Farmbox",
        help_text="Id de cada plantio do farmbox",
        blank=True,
        null=True,
        unique=True,
    )
    
    acompanhamento_medias = models.BooleanField(
        "Acompanhamento das Médias", default=True, help_text="Acompanha as médias do Plantio / Safra?"
    )


    @property
    def cultura_ui(self):
        cultura_nome = ""
        variedade_nome = ""

        if self.variedade_id:
            variedade_nome = self.variedade.variedade or ""

            if self.variedade.cultura_id:
                cultura_nome = self.variedade.cultura.cultura or ""

        return get_cultura_ui_preset(
            cultura_nome=cultura_nome,
            variedade_nome=variedade_nome,
        )
        
        
    @property
    def get_dap(self):
        dap = 0
        today = datetime.date.today()
        if self.data_plantio:
            dap = today - self.data_plantio
            dap = dap.days + 1
        return dap

    get_dap.fget.short_description = "DAP"

    @property
    def get_cronograma_programa(self):
        cronograma = [
            {
                "Data Plantio": self.data_plantio,
                "Area_plantio": self.area_colheita,
                "id": self.id,
            }
        ]
        qs = Operacao.objects.select_related("programa").all()
        qs = [x for x in qs if x.programa == self.programa]
        # queryset = Aplicacao.objects.select_related("operacao").filter(
        #     operacao__programa=self.programa
        # )
        if len(qs) > 0:
            for i in qs:
                data_plantio = (
                    self.data_plantio if self.data_plantio else self.programa.start_date
                )
                produtos = []
                if data_plantio:
                    prazo = i.prazo_dap if i.prazo_dap is not None else 0
                    etapa = {
                        "Estagio": i.estagio,
                        "estagio_id": i.pk,
                        "dap": i.prazo_dap,
                        "Data Prevista": data_plantio + datetime.timedelta(days=prazo),
                        "produtos": produtos,
                    }
                    cronograma.append(etapa)
                else:
                    print(f"Sem Data de Plantio {data_plantio}")
        return cronograma

    get_cronograma_programa.fget.short_description = "Programação Programa"

    @property
    def get_detail_cronograma_and_aplication(self):
        cronograma = [
            {
                "Data Plantio": self.data_plantio,
                "Area_plantio": self.area_colheita,
                "id": self.id,
            }
        ]
        qs = Operacao.objects.select_related("programa").filter(ativo=True)
        qs = [x for x in qs if x.programa == self.programa]
        queryset = Aplicacao.objects.select_related("operacao").filter(
            operacao__programa=self.programa
        )
        if len(qs) > 0:
            for i in qs:
                data_plantio = (
                    self.data_plantio if self.data_plantio else self.programa.start_date
                )
                produtos = []
                for dose_produto in queryset:
                    if (
                        i.estagio == dose_produto.operacao.estagio
                        and dose_produto.ativo == True
                    ):
                        produtos.append(
                            {
                                "produto": dose_produto.defensivo.produto,
                                "dose": dose_produto.dose,
                                "quantidade_total": dose_produto.dose
                                * self.area_colheita,
                            }
                        )
                if data_plantio:
                    etapa = {
                        "Estagio": i.estagio,
                        "estagio_id": i.pk,
                        "dap": i.prazo_dap,
                        "Data Prevista": data_plantio
                        + datetime.timedelta(days=i.prazo_dap),
                        "produtos": produtos,
                    }
                    cronograma.append(etapa)
                else:
                    print(f"Sem Data de Plantio {data_plantio}")
        return cronograma

    @property
    def create_json_cronograma_aplications(self):
        cronograma = [
            {
                "Data Plantio": format_date_json(self.data_plantio),
                "Area_plantio": str(self.area_colheita),
                "id": self.id,
            }
        ]
        qs = Operacao.objects.select_related("programa").filter(ativo=True)
        qs = [x for x in qs if x.programa == self.programa]
        queryset = Aplicacao.objects.select_related("operacao").filter(
            operacao__programa=self.programa
        )
        if len(qs) > 0:
            for i in qs:
                data_plantio = (
                    self.data_plantio if self.data_plantio else self.programa.start_date
                )
                produtos = []
                for dose_produto in queryset:
                    if (
                        i.estagio == dose_produto.operacao.estagio
                        and dose_produto.ativo == True
                    ):
                        produtos.append(
                            {
                                "produto": dose_produto.defensivo.produto,
                                "tipo": dose_produto.defensivo.tipo,
                                "id_farmbox": dose_produto.defensivo.id_farmbox,
                                "formulacao": dose_produto.defensivo.unidade_medida,
                                "dose": str(dose_produto.dose),
                                "quantidade aplicar": str(
                                    round(
                                        (
                                            decimal.Decimal(dose_produto.dose)
                                            * decimal.Decimal(self.area_colheita)
                                        ),
                                        3,
                                    )
                                ),
                            }
                        )
                if data_plantio:
                    time_delta_prazo = (
                        i.prazo_dap if i.prazo_dap <= 0 else i.prazo_dap - 1
                    )
                    etapa = {
                        "estagio": i.estagio,
                        "estagio_id": i.pk,
                        "aplicado": True if i.prazo_dap <= 0 else False,
                        "dap": i.prazo_dap,
                        "enviado_farmbox": False,
                        "data prevista": format_date_json(
                            str(data_plantio), datetime.timedelta(days=time_delta_prazo)
                        ),
                        "produtos": produtos,
                    }
                    cronograma.append(etapa)
                else:
                    print(f"Sem Data de Plantio {data_plantio}")

        return cronograma

    get_detail_cronograma_and_aplication.fget.short_description = (
        "Detalhes de Aplicações"
    )

    @property
    def get_data_prevista_colheita_base_dap(self):
        prazo = self.variedade.dias_ciclo
        return self.data_plantio + datetime.timedelta(days=prazo)

    def save(self, *args, **kwargs):
        if (
            self.pk is not None
            and self.cronograma_programa is None
            and self.data_plantio is not None
        ):
            if self.programa:
                newVal = self.create_json_cronograma_aplications
                self.cronograma_programa = newVal
        if (
            self.pk is not None
            and self.data_plantio is None
            and self.cronograma_programa is not None
        ):
            self.cronograma_programa = None
        if (self.area_planejamento_plantio is None and self.area_colheita is not None):
            self.area_planejamento_plantio = self.area_colheita
            
        super(Plantio, self).save(*args, **kwargs)

    class Meta:
        unique_together = ("safra", "ciclo", "talhao")
        ordering = ["data_plantio"]
        verbose_name = "Plantio"
        verbose_name_plural = "Plantios"
        indexes = [
            models.Index(
                fields=[
                    "safra",
                    "ciclo",
                    "talhao",
                    "programa",
                    "variedade",
                    "data_plantio",
                ]
            )
        ]

    # def __str__(self):
    #     if self.variedade is not None:
    #         return f"{self.talhao.id_talhao} | {self.talhao.fazenda.nome} | {self.safra}-{self.ciclo} | {self.variedade.variedade}| {str(self.area_colheita)}"
    #     return f"{self.talhao.id_talhao} | {self.talhao.fazenda.nome} | {self.safra}-{self.ciclo} | {str(self.area_colheita)}"

    def __str__(self):
        talhao = self.talhao.id_talhao if self.talhao_id else "-"
        projeto = self.talhao.fazenda.nome if self.talhao_id and self.talhao.fazenda_id else "-"
        safra = self.safra.safra if self.safra_id else "-"
        ciclo = self.ciclo.ciclo if self.ciclo_id else "-"

        cultura = "-"
        variedade = "-"

        if self.variedade_id:
            variedade = self.variedade.variedade or "-"
            if self.variedade.cultura_id:
                cultura = self.variedade.cultura.cultura or "-"

        area = self.area_colheita or self.area_planejamento_plantio or 0

        status = "NAO_INICIADO"

        if self.plantio_descontinuado:
            status = "DESCONTINUADO"
        elif self.finalizado_colheita:
            status = "FINALIZADO_COLHEITA"
        elif self.finalizado_plantio:
            status = "FINALIZADO_PLANTIO"
        elif self.inicializado_plantio:
            status = "INICIALIZADO_PLANTIO"

        flags = []

        if self.area_aferida:
            flags.append("AREA_AFERIDA")

        if self.replantio:
            flags.append("REPLANTIO")

        flags_text = f" | {' | '.join(flags)}" if flags else ""

        return (
            f"{talhao} | {projeto} | {cultura} | {variedade} | "
            f"{safra}-{ciclo} | {area} ha | {status}{flags_text}"
        )
class PlantioExtratoArea(Base):
    plantio = models.ForeignKey(Plantio, on_delete=models.PROTECT)

    area_plantada = models.DecimalField(
        "Area plantada",
        help_text="Area Parcial Plantada",
        max_digits=8,
        decimal_places=2,
        blank=True,
        null=True,
    )

    data_plantio = models.DateField(
        help_text="dd/mm/aaaa - Data Efetiva de Plantio",
        null=True
    )

    aguardando_chuva = models.BooleanField(
        "Plantio Aguardando a chuva",
        default=False,
        help_text="Apontar caso o Plantio esteja aguardando a chuva",
    )

    finalizado_plantio = models.BooleanField(
        "Plantio da parcela finalizado",
        default=False,
        help_text="Informar se o plantio da parcela encerrou",
    )

    # =========================
    # KML / Geometria
    # =========================
    kml_file = models.FileField(
        "Arquivo KML",
        upload_to="plantio_extrato_area/kml/",
        blank=True,
        null=True,
    )

    kml_name = models.CharField(
        "Nome do KML",
        max_length=255,
        blank=True,
        null=True,
    )

    kml_content = models.TextField(
        "Conteúdo do KML",
        blank=True,
        null=True,
    )

    kml_points = models.JSONField(
        "Pontos do KML",
        blank=True,
        null=True,
        default=list,
        help_text="Lista normalizada de pontos no formato [{'lat': ..., 'lng': ...}]",
    )

    kml_area_m2 = models.DecimalField(
        "Área do KML (m²)",
        max_digits=14,
        decimal_places=2,
        blank=True,
        null=True,
    )

    kml_perimeter_m = models.DecimalField(
        "Perímetro do KML (m)",
        max_digits=14,
        decimal_places=2,
        blank=True,
        null=True,
    )

    kml_is_closed = models.BooleanField(
        "Geometria fechada",
        default=True,
    )

    def has_kml(self):
        return bool(self.kml_points)

    has_kml.boolean = True
    has_kml.short_description = "KML"

    def save(self, *args, **kwargs):
        if self.ativo is True:
            plantio = self.plantio
            area_informada = self.area_plantada if self.area_plantada else 0

            if self.pk:
                total_area = PlantioExtratoArea.objects.filter(
                    plantio=plantio,
                    ativo=True
                ).exclude(pk=self.pk).aggregate(
                    total_area_plantada=Sum("area_plantada")
                )["total_area_plantada"] or 0
            else:
                total_area = PlantioExtratoArea.objects.filter(
                    plantio=plantio,
                    ativo=True
                ).aggregate(
                    total_area_plantada=Sum("area_plantada")
                )["total_area_plantada"] or 0

            if self.finalizado_plantio:
                plantio.area_colheita = plantio.area_planejamento_plantio
                plantio.finalizado_plantio = True
                if not self.area_plantada:
                    self.area_plantada = plantio.area_planejamento_plantio - total_area
            else:
                plantio.area_colheita = total_area + area_informada

            plantio.inicializado_plantio = True

            if plantio.data_plantio is None:
                plantio.data_plantio = self.data_plantio

            plantio.save()

        super().save(*args, **kwargs)

    def __str__(self):
        return (
            f"{self.plantio.talhao.fazenda.nome} | "
            f"{self.plantio.talhao.id_talhao} | "
            f"{self.plantio.safra}-{self.plantio.ciclo} | "
            f"{str(self.area_plantada)}"
        )

    class Meta:
        ordering = ["data_plantio", "plantio"]
        verbose_name = "Extrato do Plantio"
        verbose_name_plural = "Extrato dos Plantios"


class ColheitaPlantioExtratoArea(Base):
    plantio = models.ForeignKey(Plantio,on_delete=models.PROTECT)
    area_colhida = models.DecimalField(
        "Area Colhida",
        help_text="Area Parcial Colhida",
        max_digits=8,
        decimal_places=2,
        blank=True,
        null=True,
    )
    
    data_colheita = models.DateField(
        help_text="dd/mm/aaaa - Data Efetiva de Colheita",
        blank=True,
        null=True,
    )
    
    time = models.TimeField(blank=True, null=True)
    
    class Meta:
        unique_together = ('time', 'data_colheita', 'plantio')
        ordering = ["data_colheita", 'plantio']
        verbose_name = 'Extrato da Colheita'
        verbose_name_plural = 'Extrato das Colheitas'


class Colheita(Base):
    AlphanumericValidator = RegexValidator(
        r"^[0-9a-zA-Z]*$", "Somente letras e números permitido."
    )

    plantio = models.ForeignKey(
        Plantio, on_delete=models.PROTECT, related_name="plantio_colheita", db_index=True
    )
    data_colheita = models.DateField(help_text="dd/mm/aaaa", blank=True, null=True)
    romaneio = models.CharField(
        "Romaneio", max_length=40, help_text="Número do Romaneio"
    )
    placa = models.CharField(
        "Placa",
        max_length=7,
        help_text="Placa do Veículo",
        validators=[AlphanumericValidator, MinLengthValidator(7)],
    )
    motorista = models.CharField(
        "Nome Motorista", max_length=40, help_text="Nome do Motorista"
    )

    ticket      = models.CharField("Ticket", max_length=20, blank=True, null=True)
    op          = models.CharField("OP", max_length=20, blank=True, null=True, unique=True)
    nota_fiscal = models.CharField("Nota Fiscal", max_length=50, blank=True, null=True)

    peso_tara = models.PositiveIntegerField(
        "Peso Tara",
        help_text="Informe o Peso Tara do Veículo",
    )

    peso_bruto = models.PositiveIntegerField(
        "Peso Bruto",
        help_text="Informe o Peso Bruto do Veículo",
    )

    umidade = models.DecimalField(
        "Umidade",
        help_text="Informe a Umidade da Carga",
        max_digits=4,
        decimal_places=2,
        blank=True,
        null=True,
    )

    desconto_umidade = models.DecimalField(
        "Desc. Umidade",
        help_text="Desconto Umidade Calculado",
        max_digits=8,
        decimal_places=2,
        blank=True,
        null=True,
    )

    impureza = models.DecimalField(
        "Impureza",
        help_text="Informe a impureza da Carga",
        max_digits=4,
        decimal_places=2,
        blank=True,
        null=True,
    )

    desconto_impureza = models.DecimalField(
        "Desc. Impureza",
        help_text="Desconto Impureza Calculado",
        max_digits=8,
        decimal_places=2,
        blank=True,
        null=True,
    )

    bandinha = models.DecimalField(
        "Bandinha",
        help_text="Informe a Bandinha da Carga",
        max_digits=4,
        decimal_places=2,
        blank=True,
        null=True,
    )

    desconto_bandinha = models.DecimalField(
        "Desc. Bandinha",
        help_text="Desconto Bandinha Calculado",
        max_digits=8,
        decimal_places=2,
        blank=True,
        null=True,
    )

    peso_liquido = models.DecimalField(
        "Peso Liquido",
        help_text="Peso Líquido Calculado",
        max_digits=8,
        decimal_places=2,
        blank=True,
        null=True,
    )

    peso_scs_liquido = models.DecimalField(
        "Sacos Liquido",
        help_text="Peso Líquido Calculado em Sacos de 60Kg",
        max_digits=8,
        decimal_places=2,
        blank=True,
        null=True,
    )

    peso_scs_limpo_e_seco = models.DecimalField(
        "Sacos Limpo e Seco",
        help_text="Peso Limpo e Seco Calculado em Sacos de 60Kg",
        max_digits=8,
        decimal_places=2,
        blank=True,
        null=True,
    )

    deposito = models.ForeignKey(
        Deposito, on_delete=models.PROTECT, related_name="deposito_colheita", db_index=True
    )
    
    id_farmtruck = models.CharField(
        "ID Plantio Farmtruck APP",
        max_length=100,
        blank=True,
        null=True,
    )

    # @property
    # def peso_saco_umido(self):
    #     return self.peso_umido / 60

    # @property
    # def peso_saco_liquido(self):
    #     return self.peso_liquido / 60

    def save(self, *args, **kwargs):
        umidade_dict = {
            "Arroz": 12,
            "Soja": 14,
            "Feijão": 14,
        }
        impureza_dict = {
            "Arroz": 2,
            "Soja": 0,
            "Feijão": 0,
        }
        if self.umidade is not None:
            peso_liquido = decimal.Decimal(self.peso_bruto - self.peso_tara)
            if self.umidade > umidade_dict[self.plantio.variedade.cultura.cultura]:
                unit_d = decimal.Decimal(
                    umidade_dict[self.plantio.variedade.cultura.cultura] / 1000
                )
                desconto_umidade = (
                    (
                        (
                            self.umidade
                            - umidade_dict[self.plantio.variedade.cultura.cultura]
                        )
                        * 100
                        * unit_d
                    )
                    * peso_liquido
                    / 100
                )
                self.desconto_umidade = desconto_umidade
                print("desconto umidade ", desconto_umidade)
            else:
                self.desconto_umidade = 0

        if self.impureza is not None:
            # REGRA FAZENDAO
            descontar_imp_num = 0
            if self.impureza > impureza_dict[self.plantio.variedade.cultura.cultura]:
                descontar_imp_num = (
                    self.impureza
                    - impureza_dict[self.plantio.variedade.cultura.cultura]
                )
            if self.deposito.id_d == 4:
                good_imp = 1
                if self.impureza >= good_imp:
                    descontar_imp_num = self.impureza - good_imp
                else:
                    descontar_imp_num = 0
            peso_liquido = decimal.Decimal(self.peso_bruto - self.peso_tara)
            desconto_impureza = (peso_liquido * descontar_imp_num) / 100
            self.desconto_impureza = desconto_impureza
            print("Impureza ", desconto_impureza)

        print(self.bandinha)
        if self.bandinha is not None:
            peso_liquido = decimal.Decimal(self.peso_bruto - self.peso_tara)
            desconto_bandinha = (peso_liquido * self.bandinha) / 100
            self.desconto_bandinha = desconto_bandinha
            print("Bandinha", desconto_bandinha)
        if self.bandinha == None:
            self.bandinha = 0
            self.desconto_bandinha = 0

        self.peso_liquido = decimal.Decimal(self.peso_bruto - self.peso_tara)
        self.peso_scs_limpo_e_seco = self.peso_liquido
        if self.desconto_umidade:
            self.peso_liquido = self.peso_liquido - self.desconto_umidade
            self.peso_scs_limpo_e_seco = (
                self.peso_scs_limpo_e_seco - self.desconto_umidade
            )
        if self.desconto_impureza:
            self.peso_liquido = self.peso_liquido - self.desconto_impureza
            self.peso_scs_limpo_e_seco = (
                self.peso_scs_limpo_e_seco - self.desconto_impureza
            )
        if self.desconto_bandinha:
            self.peso_liquido = self.peso_liquido - self.desconto_bandinha

        self.peso_scs_liquido = self.peso_liquido / 60
        self.peso_scs_limpo_e_seco = self.peso_scs_limpo_e_seco / 60
        super(Colheita, self).save(*args, **kwargs)

    class Meta:
        unique_together = (("plantio", "romaneio", "ticket"))
        ordering = ["data_colheita"]
        verbose_name = "Colheita"
        verbose_name_plural = "Colheitas"
        indexes = [
            models.Index(fields=["plantio", "data_colheita"]),
        ]

    def __str__(self):
        return f"{self.romaneio} | {self.plantio.talhao.id_talhao} - {self.plantio.talhao.fazenda.nome} | {str(round(self.peso_liquido,2))}"


class PlantioDetail(Plantio):
    class Meta:
        proxy = True
        verbose_name = "Plantio - Resumo Colheita"
        verbose_name_plural = "Plantios - Resumo Colheita"


class PlantioDetailPlantio(Plantio):
    class Meta:
        proxy = True
        verbose_name = "Plantio - Resumo Plantio"
        verbose_name_plural = "Plantios - Resumo Plantio"


class AplicacaoPlantio(Base):
    plantio = models.ForeignKey(
        Plantio,
        on_delete=models.PROTECT,
    )
    estagio = models.ForeignKey(
        Operacao,
        on_delete=models.PROTECT,
        blank=True,
        null=True,
    )
    defensivo = models.ForeignKey(Defensivo, on_delete=models.PROTECT)
    dose = models.DecimalField(
        "Dose KG/LT por ha",
        help_text="Dose aplicada de Kg ou Lt por ha.",
        max_digits=8,
        decimal_places=3,
    )
    data_prevista = models.DateField(
        help_text="dd/mm/aaaa - Data Prevista Aplicação",
        blank=True,
        null=True,
    )
    aplicado = models.BooleanField(
        "Aplicação Efetuada",
        default=False,
        help_text="Informar se a Aplicação foi realizada",
    )

    obs = models.TextField("Observação", max_length=500, blank=True)

    class Meta:
        unique_together = ("plantio", "estagio", "defensivo")
        # ordering = ["data_colheita"]
        verbose_name = "Aplicação Plantio"
        verbose_name_plural = "Aplicações Plantio"

    def __str__(self):
        return f"{self.estagio} - {self.defensivo} - {self.dose}"


class CicloAtual(Base):
    nome = models.CharField(
        "Safra / Ciclo Atual", max_length=150, null=True, blank=True
    )
    safra = models.ForeignKey(Safra, on_delete=models.PROTECT)
    ciclo = models.ForeignKey(Ciclo, on_delete=models.PROTECT)

    class Meta:
        verbose_name = "Safra - Ciclo Atual"
        verbose_name_plural = "Safra - Ciclo Atuais"

    def __str__(self):
        return f"{self.safra} - {self.ciclo}"


class PlannerPlantio(Base):
    projeto = models.ForeignKey(Projeto, on_delete=models.PROTECT)
    cultura = models.ForeignKey(Cultura, on_delete=models.PROTECT)
    variedade = models.ForeignKey(
        Variedade, on_delete=models.PROTECT, blank=True, null=True
    )
    safra = models.ForeignKey(Safra, on_delete=models.PROTECT)
    ciclo = models.ForeignKey(Ciclo, on_delete=models.PROTECT)
    start_date = models.DateField(
        help_text="Data Prevista Início Programa / Plantio",
        blank=True,
        null=True,
    )
    area = models.DecimalField(
        "Area Prevista",
        help_text="Informar Area Prevista",
        blank=True,
        null=True,
        max_digits=10,
        decimal_places=2,
    )

    class Meta:
        verbose_name = "Planejamento Plantio"
        verbose_name_plural = "Planejamento Plantios"
        unique_together = ("projeto", "cultura", "ciclo", "safra", "start_date")
        ordering = ["start_date"]

    def __str__(self):
        return f"{self.projeto} - {self.safra}-{self.ciclo} - {self.start_date} - {self.cultura}"


class Visitas(Base):
    fazenda = models.ForeignKey(Fazenda, on_delete=models.PROTECT)
    projeto = models.ManyToManyField(Projeto)
    data = models.DateField(
        "Data Visita", help_text="dd/mm/aaaa - Data efetiva da Visita"
    )
    resp_visita = models.CharField(
        "Responsável pela Visita",
        help_text="Pessoa que foi visitar a fazenda",
        max_length=100,
        blank=True,
        null=True,
    )
    resp_fazenda = models.CharField(
        "Responsável Recebedor da Fazenda",
        help_text="Pessoa que foi receber a visita na fazenda",
        max_length=100,
        blank=True,
        null=True,
    )
    observacoes_gerais = models.TextField("Observações Gerais", blank=True, null=True)

    class Meta:
        ordering = ["-data"]
        verbose_name = "Visita"
        verbose_name_plural = "Visitas"
        # unique_together = ("fazenda", "data", "projeto")

    def __str__(self):
        return f"{self.data} - {self.fazenda.nome}"


def get_img_upload_path(instance, filename):
    base_path = "visitas"
    file_name = f"{instance.visita.data}_{instance.visita.fazenda.nome}/"
    return os.path.join(base_path, file_name, filename)

def get_nf_path(instance, filename):
    base_path = "notasfiscais"
    file_name = f"{instance.defensivo.produto}/"
    return os.path.join(base_path, file_name, filename)


class RegistroVisitas(Base):
    visita = models.ForeignKey(Visitas, on_delete=models.PROTECT)
    image = models.ImageField("Imagem", upload_to=get_img_upload_path)
    image_link_url = models.URLField(
        "Link da Imagem", blank=True, null=True, max_length=250
    )
    image_title = models.CharField(
        "Título da Imagem", blank=True, null=True, max_length=100
    )
    obs = models.TextField("Obs", blank=True, null=True)

    @property
    def image_url(self):
        if self.image:
            return self.image.url
        return ""  # or some default

    class Meta:
        ordering = ["criados"]
        verbose_name = "Visita - Registro"
        verbose_name_plural = "Visitas - Registros"

    def __str__(self):
        if self.image_title:
            return self.image_title
        return "Imagem sem Titulo"

    # def save(self, *args, **kwargs):
    #     super().save(*args, **kwargs)
    #     # Dropbox API
    #     dropbox_access_token = settings.DROPBOX_OAUTH2_REFRESH_TOKEN
    #     dbx = dropbox.Dropbox(dropbox_access_token)

    #     file_name = os.path.basename(self.image.path)

    #     # Upload the file to Dropbox
    #     # with open(self.image.path, "rb") as f:
    #     #     response = dbx.files_upload(f.read(), "/" + file_name)
    #     # Generate shared link
    #     # shared_link_metadata = dbx.sharing_create_shared_link(response.path_display)
    #     file_link_metadata = dbx.sharing_create_shared_link_with_settings(
    #         self.image.name
    #     )
    #     downloadable_url = file_link_metadata.url.replace("dl=0", "dl=1")
    #     # Save the shared link to the model
    #     print(downloadable_url)

    #     self.image_link_url = downloadable_url
    #     super().save(*args, **kwargs)


class FarmApplicacoesSequence(models.Model):
    projeto = models.ForeignKey(Projeto, on_delete=delete_project_sequence)
    safra = models.ForeignKey(Safra, on_delete=models.PROTECT)
    last_number = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["projeto", "safra"], name="farmapp_sequence_project_season"),
        ]
        verbose_name = "Sequência FarmApplicacoes"
        verbose_name_plural = "Sequências FarmApplicacoes"


class AppFarmboxIntegration(Base):
    provider = models.CharField("Sistema de aplicações", max_length=20, choices=[("farmbox", "Farmbox"), ("farmapplicacoes", "FarmApplicacoes")], default="farmbox", db_index=True)
    app_nuumero = models.CharField('AP Número', max_length=200, null=True, blank=True)
    app_fazenda = models.CharField('Fazenda AP', max_length=200, null=True, blank=True)
    app         = models.JSONField(null=True, blank=True)
    
    class Meta:
        verbose_name = 'Aps Integração'
        verbose_name_plural = 'Aps Integrações'

#------------------------------------------------ ## ------------------------------------------------#
#--------------- LOGICA PARA OS LEMBRETES DO WHATSAPP DAS PRE ST ------------------------------------#
#------------------------------------------------ ## ------------------------------------------------#

class Base(models.Model):
    criados = models.DateTimeField("Criação", auto_now_add=True)
    modificado = models.DateTimeField("Atualização", auto_now=True)
    ativo = models.BooleanField("Ativo", default=True)
    observacao = models.TextField("Observação", blank=True, null=True)

    class Meta:
        abstract = True


class StProtheusIntegration(Base):
    STATUS_ABERTA = "aberta"
    STATUS_AGUARDANDO_BASE = "aguardando_base"
    STATUS_CONCLUIDA = "concluida"

    STATUS_CHOICES = [
        (STATUS_ABERTA, "Aberta"),
        (STATUS_AGUARDANDO_BASE, "Aguardando base"),
        (STATUS_CONCLUIDA, "Concluída"),
    ]

    st_numero = models.CharField("ST Número", max_length=200, null=True, blank=True, db_index=True)
    st_fazenda = models.CharField("Fazenda ST", max_length=200, null=True, blank=True)
    pre_st_image_url = models.URLField("URL da imagem da Pré-ST", max_length=2048, blank=True, default="")
    app = models.JSONField("Detalhes", null=True, blank=True)
    
    integracao_ativa = models.BooleanField(
        "Integração ativa",
        default=False,
        help_text="Enquanto falso, a ST será tratada como concluída para não gerar atrasos falsos.",
        db_index=True,
    )

    status_fluxo = models.CharField(
        "Status do fluxo",
        max_length=30,
        choices=STATUS_CHOICES,
        default=STATUS_ABERTA,
        db_index=True,
    )

    # marco 1: analista ajustou quantidades e disparou a ação
    analista_disparou_em = models.DateTimeField(
        "Analista disparou em",
        null=True,
        blank=True,
        db_index=True,
    )
    analista_payload = models.JSONField(
        "Payload analista",
        null=True,
        blank=True,
    )

    # marco 2: base gerou a ST / separou / enviou
    base_enviou_em = models.DateTimeField(
        "Base enviou em",
        null=True,
        blank=True,
        db_index=True,
    )
    base_payload = models.JSONField(
        "Payload base",
        null=True,
        blank=True,
    )

    # dados que podem vir no segundo movimento
    st_gerada = models.CharField(
        "ST gerada",
        max_length=200,
        null=True,
        blank=True,
    )
    nf_numero = models.CharField(
        "NF número",
        max_length=200,
        null=True,
        blank=True,
    )

    # janelas em horas, para não deixar tudo travado em 24h
    prazo_primeira_etapa_horas = models.PositiveIntegerField(
        "Prazo 1ª etapa (horas)",
        default=24,
    )
    prazo_segunda_etapa_horas = models.PositiveIntegerField(
        "Prazo 2ª etapa (horas)",
        default=24,
    )

    # controle de aviso, para o cron não reenviar
    alerta_primeira_etapa_enviado_em = models.DateTimeField(
        "Alerta 1ª etapa enviado em",
        null=True,
        blank=True,
    )
    alerta_segunda_etapa_enviado_em = models.DateTimeField(
        "Alerta 2ª etapa enviado em",
        null=True,
        blank=True,
    )

    concluido_em = models.DateTimeField("Concluído em", null=True, blank=True)

    class Meta:
        verbose_name = "ST Integração"
        verbose_name_plural = "STs Integrações"
        ordering = ["-criados"]

    def __str__(self):
        return f"{self.st_numero or '-'}"

    @property
    def prazo_primeira_etapa_limite(self):
        return self.criados + timedelta(hours=self.prazo_primeira_etapa_horas)

    @property
    def prazo_segunda_etapa_limite(self):
        if not self.analista_disparou_em:
            return None
        return self.analista_disparou_em + timedelta(hours=self.prazo_segunda_etapa_horas)

    @property
    def tempo_ate_primeira_etapa(self):
        if not self.analista_disparou_em:
            return None
        return self.analista_disparou_em - self.criados

    @property
    def tempo_ate_segunda_etapa(self):
        if not self.analista_disparou_em or not self.base_enviou_em:
            return None
        return self.base_enviou_em - self.analista_disparou_em

    @property
    def primeira_etapa_em_atraso(self):
        if self.analista_disparou_em:
            return self.analista_disparou_em > self.prazo_primeira_etapa_limite
        return timezone.now() > self.prazo_primeira_etapa_limite

    @property
    def segunda_etapa_em_atraso(self):
        limite = self.prazo_segunda_etapa_limite
        if not limite:
            return False
        if self.base_enviou_em:
            return self.base_enviou_em > limite
        return timezone.now() > limite

    def registrar_analista_disparo(self, payload=None, save=True, ocorrido_em=None):
        ocorreu = ocorrido_em or timezone.now()

        if not self.analista_disparou_em:
            self.analista_disparou_em = ocorreu

        if payload is not None:
            self.analista_payload = payload

        self.status_fluxo = self.STATUS_AGUARDANDO_BASE

        if save:
            self.save(update_fields=[
                "analista_disparou_em",
                "analista_payload",
                "status_fluxo",
                "modificado",
            ])

    def registrar_base_envio(
        self,
        payload=None,
        st_gerada=None,
        nf_numero=None,
        save=True,
        ocorrido_em=None,
    ):
        ocorreu = ocorrido_em or timezone.now()

        if not self.base_enviou_em:
            self.base_enviou_em = ocorreu

        if payload is not None:
            self.base_payload = payload

        if st_gerada is not None:
            self.st_gerada = st_gerada

        if nf_numero is not None:
            self.nf_numero = nf_numero

        self.status_fluxo = self.STATUS_CONCLUIDA
        self.concluido_em = self.base_enviou_em

        if save:
            self.save(update_fields=[
                "base_enviou_em",
                "base_payload",
                "st_gerada",
                "nf_numero",
                "status_fluxo",
                "concluido_em",
                "modificado",
            ])

class HeaderPlanejamentoAgricola(Base):
    projeto = models.ForeignKey(Projeto, on_delete=models.PROTECT)
    codigo_planejamento = models.CharField('Código do Planejamento', max_length=200)
    safra = models.ForeignKey(Safra, on_delete=models.PROTECT)
    ciclo = models.ForeignKey(Ciclo, on_delete=models.PROTECT)
    
    class Meta:
        unique_together = ("projeto", "safra", "ciclo")
        verbose_name = 'Header Planejamento Agrícola'
        verbose_name_plural =  'Headers Planejamentos Agrícola'
    
    def __str__(self):
        return f'{self.projeto} {self.safra} {self.ciclo} {self.codigo_planejamento}'


class BuyProducts(Base):
    defensivo           = models.ForeignKey(Defensivo, on_delete=models.PROTECT)
    quantidade_comprada = models.DecimalField('Quantidade Comprada em Kg', max_digits=12 , decimal_places=2)
    fazenda             = models.ForeignKey(Fazenda, on_delete=models.PROTECT)
    projeto             = models.ManyToManyField(Projeto)
    sit_pago            = models.BooleanField("Satus Pagamento" , default=False)
    data_pagamento      = models.DateField('Data Pagamento', blank=True, null=True)
    nota_fiscal         = models.CharField("Número da Nota Fiscal", max_length=255, blank=True, null=True)
    nf_file             = models.FileField("NF", upload_to=get_nf_path, blank=True, null=True)
    fornecedor          = models.CharField("Fornecedor", max_length=255, blank=True, null=True)
    nr_pedido           = models.CharField("Número do pedido", max_length=255, blank=True, null=True)
    
    
    class Meta:
        verbose_name = "Produto Comprado"
        verbose_name_plural = "Produtos Comprados"
        ordering = ["defensivo"]
    
    def __str__(self) -> str:
        return f'{self.defensivo.produto} - {self.fazenda.nome}'

class SentSeeds(Base):
    data_envio      = models.DateField(help_text="dd/mm/aaaa - Data Envio da Semente", blank=True, null=True)
    variedade       = models.ForeignKey(Variedade, on_delete=models.PROTECT, blank=True, null=True, default=9)
    quantidade_bags = models.IntegerField("Quantidade de Bags Enviados", blank=True, null=True)
    peso_bag        = models.DecimalField('Peso dos Bags Enviados em Kg', max_digits=12 , decimal_places=2,default=700)
    peso_total      = models.DecimalField('Peso total da carga enviada em Kg', max_digits=12 , decimal_places=2, blank=True, null=True)
    nota_fiscal     = models.CharField("Número da Nota Fiscal", max_length=255, blank=True, null=True, unique=True)
    origem          = models.ForeignKey(Fazenda, on_delete=models.PROTECT, blank=True, null=True,  related_name="related_origem_semente", default=17)
    destino         = models.ForeignKey(Fazenda, on_delete=models.PROTECT, blank=True, null=True, related_name="related_destino_semente")
    safra           = models.ForeignKey(Safra, on_delete=models.PROTECT, blank=True, null=True, default=3)
    ciclo           = models.ForeignKey(Ciclo, on_delete=models.PROTECT, blank=True, null=True, default=5)
    
    
    
    def save(self, *args, **kwargs):
        if self.quantidade_bags is not None and self.peso_bag is not None:
            self.peso_total = self.peso_bag * self.quantidade_bags
        super(SentSeeds, self).save(*args, **kwargs)
    
    
    class Meta:
        verbose_name = "Envio de Semente"
        verbose_name_plural = "Envio de Sementes"
        ordering = ["-data_envio"]
    
    def __str__(self) -> str:
        return f'{self.data_envio} - {self.destino.nome} - {self.peso_total}'

class SeedStock(Base):
    data_apontamento = models.DateField(help_text="dd/mm/aaaa - Data Apontamento do Estoque", blank=True, null=True)
    estoque_atual    = models.DecimalField('Estoque Atual na Data em Kg', max_digits=12 , decimal_places=2)
    variedade        = models.ForeignKey(Variedade, on_delete=models.PROTECT, blank=True, null=True)
    fazenda          = models.ForeignKey(Fazenda, on_delete=models.PROTECT, blank=True, null=True,  related_name="related_origem_semente_estoque")
    
    
    class Meta:
        verbose_name = "Estoque de Semente"
        verbose_name_plural = "Estoque de Sementes"
        ordering = ["-data_apontamento"]
    
    def __str__(self) -> str:
        return f'{self.data_apontamento} - {self.fazenda.nome} - {self.estoque_atual}'
class SeedConfig(Base):
    data_apontamento = models.DateField(help_text="dd/mm/aaaa - Data última Regulagem", blank=True, null=True)
    regulagem        = models.DecimalField('Regulagem das Plantadeiras em Kg/ha', max_digits=12 , decimal_places=2)
    fazenda          = models.ForeignKey(Fazenda, on_delete=models.PROTECT, blank=True, null=True,  related_name="related_origem_semente_regulagem")
    variedade        = models.ForeignKey(Variedade, on_delete=models.PROTECT, blank=True, null=True)
    
    
    class Meta:
        verbose_name = "Regulagem da Plantadeira"
        verbose_name_plural = "Regulagem das Plantadeiras"
        ordering = ["-data_apontamento"]
    
    def __str__(self) -> str:
        return f'{self.data_apontamento} - {self.fazenda.nome} - {self.regulagem}'


class BackgroundTaskStatus(Base): 
    task_id    = models.CharField(max_length=100, unique=True)
    task_name  = models.CharField(max_length=100)
    status     = models.CharField(max_length=50, default='pending')  # pending, running, done, failed
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at   = models.DateTimeField(null=True, blank=True)
    result     = models.JSONField(null=True, blank=True)
    
    
    class Meta:
        verbose_name = "Background Task"
        verbose_name_plural = 'Background Tasks'
        ordering = ["-criados"]
        
    def __str__(self) -> str:
        return f'{self.task_id} - {self.task_name} - {self.status}'
    

class TiposAtividadeEmails(Base):
    tipo = models.CharField(max_length=200, unique=True)
    
    def __str__(self):
        return self.tipo
class EmailAberturaST(Base):
    email     = models.EmailField(unique=True)
    projetos  = models.ManyToManyField("Projeto", related_name="emails_abertura_st")
    atividade = models.ManyToManyField("TiposAtividadeEmails", related_name="atividades_emails_abertura_st", blank=True)

    def __str__(self):
        return self.email

class AlertRule(Base):
    """
    Regra de alerta baseada em dias após plantio.
    Você define:
      - filtros (cultura/variedade – ambos opcionais)
      - dia alvo (ideal) e antecedência (lead_days) para abrir a janela
      - recorrência (ex.: semanal)
      - canais e destinatários
    """
    FREQ_CHOICES = [
        ("DAILY", "Diário"),
        ("WEEKLY", "Semanal"),
        ("MONTHLY", "Mensal"),
    ]

    nome      = models.CharField(max_length=140, unique=True)
    descricao = models.CharField(max_length=140, unique=True)

    # Filtros (um ou ambos). Se ambos vazios -> aplica a todos os plantios.
    cultura = models.ForeignKey(Cultura, on_delete=models.SET_NULL, blank=True, null=True, related_name="alert_rules")
    variedade = models.ForeignKey(Variedade, on_delete=models.SET_NULL, blank=True, null=True, related_name="alert_rules")

    # Janela relativa ao plantio
    target_day = models.PositiveIntegerField(
        help_text="Dia ideal para a análise (ex.: 55)."
    )
    
    lead_days = models.PositiveIntegerField(
        default=0,
        help_text="Quantos dias antes do dia ideal a janela se abre (ex.: 5 abre a janela em 50)."
    )

    # Recorrência
    freq = models.CharField(max_length=10, choices=FREQ_CHOICES, default="WEEKLY")
    weekday = models.PositiveSmallIntegerField(
        default=0,
        help_text="0=Segunda ... 6=Domingo (use se freq for semanal)."
    )

    # Canais
    send_email = models.BooleanField(default=True)
    send_whatsapp = models.BooleanField(default=True)

    # Destinatários
    # recipients = models.ManyToManyField(EncarregadoContact, blank=True, related_name="alert_rules")


    class Meta:
        indexes = [
            models.Index(fields=["ativo"]),
        ]

    def __str__(self):
        alvo = f"D{self.target_day}"
        janela = f"{self.target_day - self.lead_days}–{self.target_day}"
        filtro = (
            f" [{self.cultura or '*'} / {self.variedade or '*'}]"
        )
        return f"{self.nome} ({alvo} janela {janela}){filtro}"

    # Helpers de janela
    @property
    def window_days(self):
        start = max(0, self.target_day - self.lead_days)
        end = self.target_day
        return start, end

    def window_date_range_for_today(self, today=None):
        """
        Retorna (data_min, data_max) para filtrar Plantio.data_plantio entre (today - end) e (today - start)
        Ex.: target=55, lead=5 -> start=50, end=55
             data_plantio ∈ [today-55, today-50]
        """
        if today is None:
            today = timezone.localdate()
        start, end = self.window_days
        data_min = today - timedelta(days=end)
        data_max = today - timedelta(days=start)
        return data_min, data_max

    def filtered_plantios_in_window(self, today=None):
        """
        Filtra Plantio pela cultura/variedade (se definidos) dentro da janela “em análise” hoje.
        """
        data_min, data_max = self.window_date_range_for_today(today)
        qs = Plantio.objects.filter(
            data_plantio__gte=data_min,
            data_plantio__lte=data_max,
            inicializado_plantio=True,
            plantio_descontinuado=False,
            finalizado_colheita=False
            )
        if self.cultura_id:
            qs = qs.filter(variedade__cultura_id=self.cultura_id)
        if self.variedade_id:
            qs = qs.filter(variedade_id=self.variedade_id)
        return qs



class FarmPolygon(models.Model):
    MODE_MANUAL = "manual"
    MODE_TRACKING = "tracking"

    MODE_CHOICES = [
        (MODE_MANUAL, "Manual"),
        (MODE_TRACKING, "Tracking"),
    ]

    submitted_email = models.EmailField(blank=True, default="")
    user_name = models.CharField(max_length=255, default="")
    name = models.CharField(max_length=255)
    farm_name = models.CharField(max_length=255, blank=True, default="")
    mode = models.CharField(max_length=20, choices=MODE_CHOICES, default=MODE_MANUAL)

    points = models.JSONField(default=list, blank=True)
    is_closed = models.BooleanField(default=False)

    area_m2 = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    perimeter_m = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)

    observation = models.TextField(blank=True, default="")

    is_active = models.BooleanField("Ativo", default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Polígono"
        verbose_name_plural = "Polígonos"

    def __str__(self):
        return f"{self.name} - {self.farm_name or 'Sem fazenda'}"
    
    
# models.py

class FarmboxPlantioSyncState(Base):
    safra = models.OneToOneField(
        Safra,
        on_delete=models.PROTECT,
        related_name="farmbox_sync_state",
    )

    last_sync_at = models.DateTimeField(
        "Última sincronização",
        blank=True,
        null=True,
    )

    last_updated_since_ms = models.BigIntegerField(
        "Último updated_since enviado",
        blank=True,
        null=True,
    )

    last_total_received = models.PositiveIntegerField(
        "Último total recebido",
        default=0,
    )

    last_result = models.JSONField(
        "Último resultado",
        blank=True,
        null=True,
    )

    class Meta:
        verbose_name = "Sync Plantio Farmbox"
        verbose_name_plural = "Sync Plantios Farmbox"

    def __str__(self):
        return f"{self.safra} - {self.last_sync_at or 'Nunca sincronizado'}"

class FarmWarehouse(models.Model):
    fazenda = models.ForeignKey(Fazenda, on_delete=models.PROTECT, related_name="farm_warehouses")
    projetos = models.ManyToManyField(Projeto, through="FarmWarehouseProject", related_name="farm_warehouses")
    name = models.CharField(max_length=120)
    active = models.BooleanField(default=True)
    filial = models.CharField(max_length=20, blank=True, default="")
    armazem = models.CharField(max_length=20, blank=True, default="")
    stock_enabled_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["fazenda", "name"], name="farm_wh_farm_name"),
            models.UniqueConstraint(fields=["filial", "armazem"], condition=~models.Q(filial="") & ~models.Q(armazem=""), name="farm_wh_erp_destination"),
        ]

    def __str__(self):
        return f"{self.fazenda.nome} / {self.name}"


class FarmWarehouseProject(models.Model):
    warehouse = models.ForeignKey(FarmWarehouse, on_delete=models.PROTECT, related_name="project_links")
    projeto = models.ForeignKey(Projeto, on_delete=models.PROTECT)
    is_default = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["warehouse", "projeto"], name="farm_wh_project_link"),
            models.UniqueConstraint(fields=["projeto"], condition=models.Q(is_default=True), name="farm_wh_link_one_default"),
            models.CheckConstraint(check=models.Q(is_default=False) | models.Q(active=True), name="farm_wh_link_default_active"),
        ]

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.warehouse_id and self.projeto_id:
            if self.warehouse.fazenda_id != self.projeto.fazenda_id:
                raise ValidationError("Projeto e almoxarifado devem pertencer à mesma fazenda.")
            if self.is_default and not self.warehouse.active:
                raise ValidationError("Almoxarifado padrão deve estar ativo.")


class FarmStockBalance(models.Model):
    average_unit_cost = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    inventory_value = models.DecimalField(max_digits=24, decimal_places=6, null=True, blank=True)
    warehouse = models.ForeignKey(FarmWarehouse, on_delete=models.PROTECT)
    product = models.ForeignKey(Defensivo, on_delete=models.PROTECT)
    unit = models.CharField(max_length=8)
    quantity = models.DecimalField(max_digits=18, decimal_places=6, default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["warehouse", "product"], name="farm_stock_wh_product"),
        ]


class FarmStockMovement(models.Model):
    movement_date = models.DateField(null=True, blank=True)
    unit_cost = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    total_cost = models.DecimalField(max_digits=24, decimal_places=6, null=True, blank=True)
    projeto = models.ForeignKey(Projeto, on_delete=models.PROTECT, null=True, blank=True)
    warehouse = models.ForeignKey(FarmWarehouse, on_delete=models.PROTECT)
    product = models.ForeignKey(Defensivo, on_delete=models.PROTECT)
    unit = models.CharField(max_length=8)
    kind = models.CharField(max_length=24, choices=[("opening", "Saldo inicial"), ("entry", "Entrada"), ("exit", "Saída"), ("adjustment_in", "Ajuste positivo"), ("adjustment_out", "Ajuste negativo"), ("ap_exit", "Retirada AP"), ("ap_return", "Devolução AP"), ("ap_reverse_in", "Estorno de retirada AP"), ("ap_reverse_out", "Estorno de devolução AP"), ("manual_reverse_in", "Estorno de saída"), ("manual_reverse_out", "Estorno de entrada"), ("transfer_out", "Saída por transferência"), ("transfer_in", "Entrada por transferência")])
    quantity = models.DecimalField(max_digits=18, decimal_places=6)
    balance_after = models.DecimalField(max_digits=18, decimal_places=6)
    operation_id = models.UUIDField(unique=True)
    transfer_id = models.UUIDField(null=True, blank=True, db_index=True)
    actor_uid = models.CharField(max_length=128)
    application_id = models.BigIntegerField(null=True, blank=True)
    application_code = models.CharField(max_length=80, blank=True, default="")
    ap_movement_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    reverses = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversal")
    note = models.CharField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        constraints = [
            models.CheckConstraint(check=models.Q(quantity__gt=0), name="farm_stock_move_positive"),
            models.UniqueConstraint(fields=["transfer_id", "kind"], condition=models.Q(transfer_id__isnull=False), name="farm_stock_transfer_side"),
            models.CheckConstraint(check=(models.Q(kind__in=["transfer_in","transfer_out"], transfer_id__isnull=False) | (~models.Q(kind__in=["transfer_in","transfer_out"]) & models.Q(transfer_id__isnull=True))), name="farm_stock_transfer_ref"),
        ]
        indexes = [models.Index(fields=["warehouse", "product", "-id"], name="farm_stock_move_lookup")]


class FarmStockPending(models.Model):
    """Durable intent; blocks stock writes until the Mongo outcome is resolved."""
    operation_id = models.UUIDField(primary_key=True, serialize=False)
    projeto = models.ForeignKey(Projeto, on_delete=models.PROTECT)
    warehouse = models.ForeignKey(FarmWarehouse, on_delete=models.PROTECT)
    application_id = models.BigIntegerField()
    application_code = models.CharField(max_length=80)
    actor_uid = models.CharField(max_length=128)
    expected_version = models.CharField(max_length=80)
    entries = models.JSONField(default=list)
    payload = models.JSONField(default=dict)
    state = models.CharField(max_length=16, default="pending", db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["warehouse"], condition=models.Q(state="pending"), name="farm_stock_one_pending_wh")]


class ProtheusIntegrationEvent(models.Model):
    """Append-only receipt of authenticated fiscal callbacks; no stock posting."""
    event_type = models.CharField(max_length=20, choices=[("nf_received", "NF recebida"), ("nf_deleted", "Exclusão de NF")], db_index=True)
    received_at = models.DateTimeField(auto_now_add=True, db_index=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    document = models.CharField(max_length=80, blank=True, default="", db_index=True)
    origin_branch = models.CharField(max_length=40, blank=True, default="", db_index=True)
    content_type = models.CharField(max_length=200, blank=True, default="")
    body_sha256 = models.CharField(max_length=64, blank=True, default="", db_index=True)
    raw_body = models.TextField(blank=True, default="")
    payload = models.JSONField(default=dict, blank=True)
    enriched_payload = models.JSONField(default=dict, blank=True)
    result = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=20, default="received", choices=[("received", "Recebido"), ("parsed", "Interpretado"), ("completed", "Processado"), ("failed", "Falha no processamento")], db_index=True)

    class Meta:
        ordering = ["-received_at", "-pk"]
        verbose_name = "Evento fiscal Protheus"
        verbose_name_plural = "Eventos fiscais Protheus"

    def __str__(self):
        return f"{self.get_event_type_display()} | {self.origin_branch}/{self.document} | {self.pk}"


class FarmStockReceipt(models.Model):
    source_type = models.CharField(max_length=16, choices=[("fiscal", "Nota Fiscal"), ("requisition", "Requisição")], default="fiscal", db_index=True)
    request_id = models.UUIDField(null=True, blank=True, unique=True)
    created_by = models.CharField(max_length=128, blank=True, default="")
    request_note = models.CharField(max_length=1000, blank=True, default="")
    event = models.ForeignKey(ProtheusIntegrationEvent, on_delete=models.PROTECT, related_name="stock_receipts", null=True, blank=True)
    warehouse = models.ForeignKey(FarmWarehouse, on_delete=models.PROTECT, null=True, blank=True)
    document = models.CharField(max_length=80)
    series = models.CharField(max_length=20)
    origin_branch = models.CharField(max_length=40)
    destination_branch = models.CharField(max_length=20)
    destination_storage = models.CharField(max_length=20)
    status = models.CharField(max_length=24, default="unassigned", db_index=True)
    destination_audit = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["document", "series", "origin_branch", "destination_branch", "destination_storage"], name="farm_receipt_fiscal_key"),
            models.CheckConstraint(check=(models.Q(source_type="fiscal", event__isnull=False, request_id__isnull=True) | models.Q(source_type="requisition", event__isnull=True, request_id__isnull=False)), name="farm_receipt_source_ref")]


class FarmStockReceiptItem(models.Model):
    receipt = models.ForeignKey(FarmStockReceipt, on_delete=models.PROTECT, related_name="items")
    item_index = models.PositiveIntegerField()
    protheus_code = models.CharField(max_length=80)
    description = models.CharField(max_length=300)
    fiscal_quantity = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    requested_quantity = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    fiscal_value = models.DecimalField(max_digits=24, decimal_places=6, null=True, blank=True)
    expected_quantity = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    unit = models.CharField(max_length=8, blank=True, default="")
    product = models.ForeignKey(Defensivo, on_delete=models.PROTECT, null=True, blank=True)
    source = models.JSONField(default=dict)
    received_quantity = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    movement = models.OneToOneField(FarmStockMovement, on_delete=models.PROTECT, null=True, blank=True, related_name="fiscal_receipt_item")
    confirmed_by = models.CharField(max_length=128, blank=True, default="")
    confirmed_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=2000, blank=True, default="")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["receipt", "item_index"], name="farm_receipt_item_index"),
            models.CheckConstraint(check=(models.Q(fiscal_quantity__isnull=False, requested_quantity__isnull=True) | models.Q(fiscal_quantity__isnull=True, requested_quantity__gt=0, requested_quantity__isnull=False)), name="farm_receipt_item_source_qty")]


class FarmSetupEvent(models.Model):
    """Immutable audit of administrative property setup operations."""
    actor_uid = models.CharField(max_length=128)
    actor_email = models.EmailField(blank=True, default="")
    operation = models.CharField(max_length=32)
    summary = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class UserProjectAccess(models.Model):
    """Authoritative project grants, separate from Firebase token capacity."""
    uid = models.CharField(max_length=128, primary_key=True)
    project_ids = models.JSONField(default=list)
    legacy_names = models.JSONField(default=list)
    updated_by = models.CharField(max_length=128)
    updated_at = models.DateTimeField(auto_now=True)
