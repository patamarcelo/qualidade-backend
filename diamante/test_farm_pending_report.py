from uuid import uuid4
from types import SimpleNamespace
from unittest.mock import patch
from django.test import TestCase
from rest_framework.test import APIRequestFactory
from diamante.models import (Fazenda, Projeto, Defensivo, FarmWarehouse, FarmWarehouseProject,
    FarmStockReceipt, FarmStockReceiptItem, ProtheusIntegrationEvent)
from diamante.farm_applicacoes import receipts
from django.utils import timezone


class PendingReceiptReportTests(TestCase):
    def setUp(self):
        farm=Fazenda.objects.create(nome="Pending report",id_d=991900)
        self.project=Projeto.objects.create(nome="Pending report project",id_d=991900,fazenda=farm)
        self.w1=FarmWarehouse.objects.create(fazenda=farm,name="One")
        self.w2=FarmWarehouse.objects.create(fazenda=farm,name="Two")
        self.other=FarmWarehouse.objects.create(fazenda=farm,name="Restricted")
        self.product=Defensivo.objects.create(produto="Report product",unidade_medida="l_ha",
            formulacao="liquido",tipo="herbicida",id_farmbox=991900)
        self.event=ProtheusIntegrationEvent.objects.create(event_type="nf_received",status="completed")
        self.api=APIRequestFactory()

    def receipt(self, warehouse, doc, manual=False, status="pending"):
        return FarmStockReceipt.objects.create(warehouse=warehouse, document=doc, series="",
            origin_branch="",destination_branch="",destination_storage="",status=status,
            source_type="requisition" if manual else "fiscal", event=None if manual else self.event,
            request_id=uuid4() if manual else None)

    def item(self,r,number,confirmed=False):
        return FarmStockReceiptItem.objects.create(receipt=r,item_index=number,protheus_code="",description="Report product",
            fiscal_quantity=None if r.source_type=="requisition" else 10,
            requested_quantity=10 if r.source_type=="requisition" else None,expected_quantity=10,unit="l",
            product=self.product,confirmed_at=timezone.now() if confirmed else None,received_quantity=10 if confirmed else None)

    def report(self, params=None):
        with patch.object(receipts,"project_scope",return_value=(SimpleNamespace(uid="test"),{},[self.w1.pk,self.w2.pk])):
            return receipts.pending_report(self.api.get("/",params or {}),self.project.pk)

    def test_scope_partial_and_requisition(self):
        r=self.receipt(self.w1,"NF-1",status="partial");confirmed=self.item(r,1,True);pending=self.item(r,2)
        req=self.receipt(self.w2,"REQ-1",manual=True);self.item(req,1)
        hidden=self.receipt(self.other,"NF-PRIVATE");self.item(hidden,1)
        done=self.receipt(self.w1,"NF-DONE",status="received");self.item(done,1,True)
        all_rows=self.report().data["receipts"]
        self.assertEqual({row["document"] for row in all_rows},{"NF-1","REQ-1"})
        nf=next(row for row in all_rows if row["id"]==r.pk)
        self.assertEqual(nf["confirmed_items"],1);self.assertEqual(nf["total_items"],2)
        self.assertEqual([item["id"] for item in nf["items"]],[confirmed.pk,pending.pk])
        self.assertTrue(nf["items"][0]["confirmed"])
        self.assertEqual(nf["items"][0]["received_quantity"],"10.000000")
        self.assertFalse(nf["items"][1]["confirmed"])
        self.assertEqual([row["id"] for row in self.report({"warehouse_id":self.w2.pk}).data["receipts"]],[req.pk])
        self.assertEqual(self.report({"warehouse_id":self.other.pk}).status_code,404)

    def test_report_is_not_limited_to_200_documents(self):
        for i in range(201):
            self.item(self.receipt(self.w1,"NF-"+str(i)),1)
        self.assertEqual(len(self.report().data["receipts"]),201)
