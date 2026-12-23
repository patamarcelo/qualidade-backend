from decimal import Decimal
from uuid import uuid4
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TransactionTestCase
from rest_framework.test import APIRequestFactory
from diamante.models import (Fazenda, Projeto, Defensivo, FarmWarehouse, FarmWarehouseProject,
    FarmStockReceipt, FarmStockBalance, FarmStockMovement, ProtheusIntegrationEvent)
from diamante.farm_applicacoes import requisitions, receipts, transfers
from diamante.farm_applicacoes.stock import post_manual, reverse_manual
from rest_framework.exceptions import ValidationError


class RequisitionTransferTests(TransactionTestCase):
    def setUp(self):
        self.farm1 = Fazenda.objects.create(nome="Transfer source", id_d=990100)
        self.farm2 = Fazenda.objects.create(nome="Transfer target", id_d=990101)
        self.p1 = Projeto.objects.create(nome="Transfer source project", id_d=990100, fazenda=self.farm1, farm_applicacoes_enabled=True)
        self.p2 = Projeto.objects.create(nome="Transfer target project", id_d=990101, fazenda=self.farm2, farm_applicacoes_enabled=True)
        self.w1 = FarmWarehouse.objects.create(fazenda=self.farm1, name="Source")
        self.w2 = FarmWarehouse.objects.create(fazenda=self.farm2, name="Target")
        FarmWarehouseProject.objects.create(warehouse=self.w1, projeto=self.p1)
        FarmWarehouseProject.objects.create(warehouse=self.w2, projeto=self.p2)
        self.a = Defensivo.objects.create(produto="Product A", unidade_medida="l_ha", formulacao="liquido", tipo="herbicida", id_farmbox=990100)
        self.b = Defensivo.objects.create(produto="Product B", unidade_medida="kg_ha", formulacao="liquido", tipo="herbicida", id_farmbox=990101)
        self.actor = SimpleNamespace(uid="tester")
        self.api = APIRequestFactory()

    def create_req(self, items=None, operation=None):
        return requisitions.requisitions(self.api.post("/", {"warehouse_id":self.w2.pk,
            "operation_id":str(operation or uuid4()), "items": items or [
                {"product_id":self.a.pk,"quantity":"20"},{"product_id":self.b.pk,"quantity":"10"}]}, format="json"))

    def remove(self, r, item):
        return requisitions.remove_item(self.api.post("/",{"reason":"Substituído por NF"},format="json"),r,item)

    def confirm(self, r, item, product, qty):
        with patch.object(receipts,"project_scope",return_value=(self.actor,{"canManageFarmStock":True},[self.w2.pk])):
            return receipts.confirm(self.api.post("/",{"warehouse_id":self.w2.pk,"item_id":item,
                "product_id":product.pk,"quantity":str(qty),"confirm_physical":True},format="json"),self.p2.pk,r)

    def test_manual_receipt_multi_items_removal_and_confirmation(self):
        op=uuid4()
        with patch.object(requisitions,"administrator",return_value=self.actor):
            response=self.create_req(operation=op)
            self.assertEqual(response.status_code,201)
            r=response.data
            self.assertEqual(r["source_type"],"requisition")
            self.assertEqual(len(r["items"]),2)
            self.assertIsNone(r["items"][0]["fiscal_quantity"])
            self.assertEqual(self.create_req(operation=op).data["id"],r["id"])
            self.assertEqual(FarmStockReceipt.objects.count(),1)
            self.assertFalse(ProtheusIntegrationEvent.objects.exists())
            self.assertFalse(FarmStockMovement.objects.exists())
            item1,item2=r["items"]
            result=self.remove(r["id"],item2["id"])
            self.assertEqual(result.data["status"],"pending")
            self.assertEqual(len(result.data["items"]),1)
            self.assertEqual(self.confirm(r["id"],item1["id"],self.a,20).data["status"],"received")
            self.assertEqual(self.remove(r["id"],item1["id"]).status_code,400)
            self.assertTrue(any(a["action"]=="remove_requisition_item" for a in FarmStockReceipt.objects.get(pk=r["id"]).destination_audit))
            self.assertEqual(FarmStockBalance.objects.get(warehouse=self.w2,product=self.a).quantity,Decimal("20"))
            self.assertEqual(FarmStockMovement.objects.count(),1)

    def test_removal_after_partial_confirmation_finishes_receipt(self):
        with patch.object(requisitions,"administrator",return_value=self.actor):
            r=self.create_req().data
            item1,item2=r["items"]
            self.assertEqual(self.confirm(r["id"],item1["id"],self.b,20).status_code,400)
            self.assertEqual(self.confirm(r["id"],item1["id"],self.a,20).data["status"],"partial")
            self.assertEqual(self.remove(r["id"],item2["id"]).data["status"],"received")
            self.assertEqual(FarmStockMovement.objects.count(),1)
            self.assertEqual(receipts.pending_receipt_summary(Projeto.objects.filter(pk=self.p2.pk))["count"],0)

    def test_last_removal_cancels_without_stock(self):
        with patch.object(requisitions,"administrator",return_value=self.actor):
            r=self.create_req([{"product_id":self.a.pk,"quantity":"5"}]).data
            result=self.remove(r["id"],r["items"][0]["id"])
            self.assertEqual(result.data["status"],"cancelled")
            self.assertEqual(self.remove(r["id"],r["items"][0]["id"]).status_code,200)
            self.assertFalse(FarmStockMovement.objects.exists())
            self.assertEqual(receipts.pending_receipt_summary(Projeto.objects.filter(pk=self.p2.pk))["count"],0)

    def test_req_rejects_duplicate_products(self):
        with patch.object(requisitions,"administrator",return_value=self.actor):
            response=self.create_req([{"product_id":self.a.pk,"quantity":"5"}]*2)
            self.assertEqual(response.status_code,400)
            self.assertFalse(FarmStockReceipt.objects.exists())

    def perform_transfer(self, data, allowed=None):
        qs=Projeto.objects.filter(pk__in=allowed or [self.p1.pk,self.p2.pk])
        with patch.object(transfers,"authenticated_user",return_value=self.actor), patch.object(transfers,"access",return_value=({"canManageFarmStock":True},qs)):
            return transfers.transfer(self.api.post("/",data,format="json"),self.p1.pk,self.w1.pk)

    def transfer_payload(self):
        post_manual(self.w1.pk,self.p1.pk,{"operation_id":str(uuid4()),"kind":"opening","product_id":self.a.pk,"quantity":"100"},"tester")
        return {"operation_id":str(uuid4()),"destination_id":self.w2.pk,"product_id":self.a.pk,"quantity":"35"}

    def test_transfer_pair_idempotent_and_cannot_reverse_half(self):
        data=self.transfer_payload()
        self.assertEqual(self.perform_transfer(data).status_code,201)
        self.assertEqual(self.perform_transfer(data).status_code,200)
        self.assertEqual(FarmStockBalance.objects.get(warehouse=self.w1,product=self.a).quantity,Decimal("65"))
        self.assertEqual(FarmStockBalance.objects.get(warehouse=self.w2,product=self.a).quantity,Decimal("35"))
        moves=FarmStockMovement.objects.filter(transfer_id=data["operation_id"])
        self.assertEqual(set(moves.values_list("kind",flat=True)),{"transfer_in","transfer_out"})
        self.assertEqual(moves.count(),2)
        with self.assertRaises(ValidationError):
            reverse_manual(self.w1.pk,self.p1.pk,moves.get(kind="transfer_out").pk,str(uuid4()),"tester")

    def test_transfer_denied_or_overbalance_never_posts(self):
        data=self.transfer_payload()
        self.assertEqual(self.perform_transfer(data,[self.p1.pk]).status_code,403)
        self.assertEqual(self.perform_transfer({**data,"quantity":"101"}).status_code,400)
        self.assertEqual(self.perform_transfer({**data,"destination_id":self.w1.pk}).status_code,400)
        self.assertEqual(FarmStockMovement.objects.count(),1)
        self.assertEqual(FarmStockBalance.objects.get(warehouse=self.w1,product=self.a).quantity,Decimal("100"))
        self.assertFalse(FarmStockBalance.objects.filter(warehouse=self.w2).exists())

    def test_failed_second_post_rolls_back_both_sides(self):
        data=self.transfer_payload()
        create=FarmStockMovement.objects.create
        def fail_in(**kwargs):
            if kwargs.get("kind")=="transfer_in":
                raise ValidationError("simulated posting error")
            return create(**kwargs)
        with patch.object(FarmStockMovement.objects,"create",side_effect=fail_in):
            self.assertEqual(self.perform_transfer(data).status_code,400)
        self.assertEqual(FarmStockMovement.objects.count(),1)
        self.assertEqual(FarmStockBalance.objects.get(warehouse=self.w1,product=self.a).quantity,Decimal("100"))
        self.assertFalse(FarmStockBalance.objects.filter(warehouse=self.w2).exists())
