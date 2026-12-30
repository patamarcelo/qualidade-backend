from decimal import Decimal
from uuid import uuid4
from unittest.mock import patch
from types import SimpleNamespace
from django.test import TestCase
from rest_framework.test import APIRequestFactory
from diamante.models import Fazenda, Projeto, Defensivo, FarmWarehouse, FarmWarehouseProject, FarmStockBalance, FarmStockMovement
from diamante.farm_applicacoes import management, stock_overview


class FarmStockOverviewTests(TestCase):
    def setUp(self):
        self.farm = Fazenda.objects.create(nome="Overview A", id_d=991200)
        self.other = Fazenda.objects.create(nome="Overview B", id_d=991201)
        self.p1 = Projeto.objects.create(nome="Overview 1", id_d=991200, fazenda=self.farm)
        self.p2 = Projeto.objects.create(nome="Overview 2", id_d=991201, fazenda=self.farm)
        self.p3 = Projeto.objects.create(nome="Overview 3", id_d=991202, fazenda=self.other)
        self.w1 = FarmWarehouse.objects.create(fazenda=self.farm, name="Shared")
        self.w2 = FarmWarehouse.objects.create(fazenda=self.farm, name="Other")
        self.w3 = FarmWarehouse.objects.create(fazenda=self.other, name="Restricted")
        for w,p in [(self.w1,self.p1),(self.w1,self.p2),(self.w2,self.p1),(self.w3,self.p3)]:
            FarmWarehouseProject.objects.create(warehouse=w, projeto=p)
        self.product = Defensivo.objects.create(produto="Overview product", unidade_medida="l_ha", formulacao="liquido", tipo="herbicida", id_farmbox=991200)
        for w,q in [(self.w1,"100.125"),(self.w2,"-20.125"),(self.w3,"999")]:
            FarmStockBalance.objects.create(warehouse=w, product=self.product, unit="l", quantity=Decimal(q))
        for w,p,day in [(self.w1,self.p1,"2026-12-01"),(self.w1,self.p2,"2026-12-02"),(self.w3,self.p3,"2026-12-03")]:
            FarmStockMovement.objects.create(warehouse=w, projeto=p, product=self.product, unit="l", kind="entry",
                quantity=1, balance_after=1, operation_id=uuid4(), actor_uid="test", note="private", movement_date=day)
        self.factory = APIRequestFactory()

    def call(self, params=None, projects=None, claim=True):
        allowed = Projeto.objects.filter(pk__in=projects if projects is not None else [self.p1.pk,self.p2.pk])
        with patch.object(stock_overview,"access",return_value=({"canManageFarmStock":claim},allowed)):
            return stock_overview.consolidated(self.factory.get("/",params or {}))

    def test_deduplicates_warehouse_and_keeps_negative_balance(self):
        result = self.call()
        self.assertEqual(result.status_code,200)
        self.assertEqual(set(result.data["selected_warehouse_ids"]),{self.w1.pk,self.w2.pk})
        self.assertEqual(Decimal(result.data["balances"][0]["quantity"]),Decimal("80"))
        self.assertEqual(len(result.data["balances"][0]["locations"]),2)
        self.assertEqual(result.data["movement_count"],2)

    def test_scope_selection_and_dates(self):
        response = self.call({"warehouse_ids":str(self.w1.pk),"start_date":"2026-12-02"},projects=[self.p1.pk])
        self.assertEqual(response.status_code,200)
        self.assertEqual(Decimal(response.data["balances"][0]["quantity"]),Decimal("100.125"))
        self.assertEqual(response.data["movement_count"],0)
        self.assertEqual(response.data["movements"],[])
        authorized = self.call({"warehouse_ids":str(self.w1.pk)}, projects=[self.p1.pk])
        self.assertEqual(authorized.data["movement_count"],1)
        self.assertEqual(authorized.data["movements"][0]["project"],self.p1.nome)
        self.assertEqual(self.call({"warehouse_ids":str(self.w3.pk)}).status_code,403)
        self.assertEqual(self.call({"farm_ids":str(self.other.pk)}).status_code,403)
        self.assertEqual(self.call({"farm_ids":""}).data["balances"],[])
        self.assertEqual(self.call(claim=False).status_code,403)
        self.assertEqual(self.call({"start_date":"2026-12-10","end_date":"2026-12-01"}).status_code,400)

    def test_actual_claims_scope_with_shared_warehouse(self):
        Projeto.objects.filter(pk__in=[self.p1.pk,self.p2.pk,self.p3.pk]).update(farm_applicacoes_enabled=True)
        private = FarmWarehouse.objects.create(fazenda=self.farm, name="Only project 2")
        FarmWarehouseProject.objects.create(warehouse=private, projeto=self.p2)
        FarmStockMovement.objects.create(warehouse=self.w1, projeto=None, product=self.product, unit="l", kind="entry",
            quantity=1, balance_after=1, operation_id=uuid4(), actor_uid="test", note="warehouse entry", movement_date="2026-12-03")
        user = SimpleNamespace(uid="test-farm-user", custom_claims={"canAccessFarmApplicacoes":True,"canManageFarmStock":True,
            "projetosLiberados":[self.p1.nome]})
        # Do not mock access(): exercise the real claim-to-project resolution.
        with patch.object(management,"authenticated_user",return_value=user):
            response = stock_overview.consolidated(self.factory.get("/"))
            self.assertEqual(response.status_code,200)
            self.assertEqual([f["id"] for f in response.data["farms"]],[self.farm.pk])
            self.assertEqual({w["id"] for w in response.data["warehouses"]},{self.w1.pk,self.w2.pk})
            self.assertEqual(response.data["movement_count"],2)
            self.assertEqual({m["project"] for m in response.data["movements"]},{self.p1.nome,None})
            forbidden = stock_overview.consolidated(self.factory.get("/",{"warehouse_ids":str(private.pk)}))
            self.assertEqual(forbidden.status_code,403)
            user.custom_claims["projetosLiberados"] = []
            empty = stock_overview.consolidated(self.factory.get("/"))
            self.assertEqual(empty.status_code,200)
            for key in ("farms","warehouses","balances","movements"):
                self.assertEqual(empty.data[key],[])

    def test_zero_net_balance_hidden_without_hiding_movements(self):
        FarmStockBalance.objects.filter(warehouse=self.w2).update(quantity=Decimal("-100.125"))
        response = self.call()
        self.assertEqual(response.data["balances"], [])
        self.assertEqual(response.data["movement_count"], 2)

    def test_multiple_farms(self):
        response = self.call(projects=[self.p1.pk,self.p2.pk,self.p3.pk])
        self.assertEqual(len(response.data["farms"]),2)
        self.assertEqual(Decimal(response.data["balances"][0]["quantity"]),Decimal("1079"))

