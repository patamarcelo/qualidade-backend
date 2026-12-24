from django.test import SimpleTestCase, TestCase
from rest_framework.exceptions import ValidationError
from diamante.farm_applicacoes.nfe_xml import parse_xml

def example():
    base = "1726121030739700097055001000037327114180162"
    total = sum(int(d)*(2+i%8) for i,d in enumerate(reversed(base)))
    key = base + str(11-total%11 if total%11 > 1 else 0)
    return f"""<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00"><NFe><infNFe Id="NFe{key}"><ide><mod>55</mod><nNF>37327</nNF><serie>1</serie><tpAmb>1</tpAmb><finNFe>1</finNFe></ide><emit><CNPJ>10307397000970</CNPJ></emit><det nItem="1"><prod><cProd>00001</cProd><xProd>Teste</xProd><qCom>220.0000</qCom><vProd>3300.00</vProd><uCom>L</uCom></prod></det><total><ICMSTot><vNF>3300.00</vNF></ICMSTot></total></infNFe></NFe><protNFe><infProt><chNFe>{key}</chNFe><tpAmb>1</tpAmb><cStat>100</cStat><nProt>123</nProt></infProt></protNFe></nfeProc>""".encode()

class XMLParserTests(SimpleTestCase):
    def test_normal(self):
        result = parse_xml(example())
        self.assertEqual(result["document"], "37327")
        self.assertEqual(result["items"][0]["protheus_code"], "00001")
        self.assertEqual(result["items"][0]["unit"], "l")
    def test_homologation(self):
        with self.assertRaises(ValidationError):
            parse_xml(example().replace(b"<tpAmb>1", b"<tpAmb>2"))
    def test_dtd(self):
        with self.assertRaises(ValidationError):
            parse_xml(b'<!DOCTYPE nfeProc [<!ENTITY x "test">]>'+example())
    def test_unknown_unit(self):
        self.assertEqual(parse_xml(example().replace(b"<uCom>L",b"<uCom>CX"))["items"][0]["unit"], "")


    def test_export_without_protocol_environment_or_item_number(self):
        raw = example()
        raw = raw.replace(b"<tpAmb>1</tpAmb><cStat>", b"<cStat>").replace(b' nItem="1"', b"")
        result = parse_xml(raw)
        self.assertEqual(result["items"][0]["item_index"], 1)
        self.assertTrue(result["items"][0]["item_index_inferred"])
        self.assertEqual(result["items"][0]["xml_position"], 1)
        self.assertTrue(any("tpAmb" in warning for warning in result["warnings"]))
        self.assertTrue(any("nItem" in warning for warning in result["warnings"]))
        self.assertTrue(any("assinatura" in warning for warning in result["warnings"]))

    def test_mixed_indices_preserve_explicit_values_and_avoid_collision(self):
        raw = example()
        det = raw[raw.index(b"<det "):raw.index(b"</det>")+len(b"</det>")]
        mixed = raw.replace(det, det.replace(b' nItem="1"', b"") + det + det.replace(b'nItem="1"', b'nItem="5"'))
        result = parse_xml(mixed)
        self.assertEqual([r["item_index"] for r in result["items"]], [2, 1, 5])
        self.assertTrue(result["items"][0]["item_index_inferred"])
        self.assertNotIn("item_index_inferred", result["items"][1])
        self.assertNotIn("item_index_inferred", result["items"][2])

    def test_all_missing_indices_are_sequential(self):
        raw = example()
        det = raw[raw.index(b"<det "):raw.index(b"</det>")+len(b"</det>")]
        no_index = det.replace(b' nItem="1"', b"")
        result = parse_xml(raw.replace(det, no_index * 3))
        self.assertEqual([r["item_index"] for r in result["items"]], [1, 2, 3])

    def test_invalid_explicit_protocol_environment_rejected(self):
        for env in (b"2", b""):
            raw = example().replace(b"<tpAmb>1</tpAmb><cStat>", b"<tpAmb>"+env+b"</tpAmb><cStat>")
            with self.assertRaises(ValidationError):
                parse_xml(raw)

    def test_missing_protocol_environment_does_not_allow_homologation_or_rejected_protocol(self):
        raw = example().replace(b"<tpAmb>1</tpAmb><cStat>", b"<cStat>")
        for invalid in (raw.replace(b"<tpAmb>1</tpAmb>", b"<tpAmb>2</tpAmb>"),
                        raw.replace(b"<cStat>100", b"<cStat>101"),
                        raw.replace(b"<nProt>123</nProt>", b"<nProt></nProt>")):
            with self.assertRaises(ValidationError):
                parse_xml(invalid)

    def test_invalid_or_duplicate_explicit_item_index_rejected(self):
        raw = example()
        for index in (b"", b"0", b"1000", b"abc"):
            with self.assertRaises(ValidationError):
                parse_xml(raw.replace(b'nItem="1"', b'nItem="'+index+b'"'))
        det = raw[raw.index(b"<det "):raw.index(b"</det>")+len(b"</det>")]
        with self.assertRaises(ValidationError):
            parse_xml(raw.replace(det, det + det))

    def test_preexisting_index_and_protocol_are_preserved(self):
        result = parse_xml(example().replace(b'nItem="1"', b'nItem="9"'))
        self.assertEqual(result["items"][0]["item_index"], 9)
        self.assertFalse(any("tpAmb" in w or "nItem" in w for w in result["warnings"]))


class XMLCompatibilityImportTests(TestCase):
    def test_import_preserves_original_and_warnings_and_rejects_duplicate(self):
        from hashlib import sha256
        from diamante.models import (Fazenda, Projeto, FarmWarehouse, FarmWarehouseProject,
            FarmStockReceipt, FarmStockMovement, FarmStockBalance)
        from diamante.farm_applicacoes.nfe_xml import import_xml

        farm = Fazenda.objects.create(nome="XML compatibility", id_d=991960)
        project = Projeto.objects.create(nome="XML compatibility", id_d=991960,
                                         fazenda=farm, farm_applicacoes_enabled=True)
        warehouse = FarmWarehouse.objects.create(fazenda=farm, name="XML compatibility")
        FarmWarehouseProject.objects.create(warehouse=warehouse, projeto=project)
        raw = example().replace(b"<tpAmb>1</tpAmb><cStat>", b"<cStat>").replace(b' nItem="1"', b"")
        receipt = import_xml(raw, warehouse.pk, "", "Conferir fisicamente", "test")
        self.assertEqual(receipt.status, "pending")
        self.assertEqual(receipt.event.raw_body, raw.decode("utf-8"))
        self.assertEqual(receipt.event.body_sha256, sha256(raw).hexdigest())
        self.assertEqual(receipt.event.result["warnings"], receipt.event.payload["warnings"])
        self.assertFalse(receipt.event.result["authorization_verified_online"])
        self.assertEqual(receipt.destination_audit[0]["warnings"], receipt.event.payload["warnings"])
        item = receipt.items.get()
        self.assertEqual(item.item_index, 1)
        self.assertTrue(item.source["item_index_inferred"])
        self.assertFalse(FarmStockMovement.objects.exists())
        self.assertFalse(FarmStockBalance.objects.exists())
        with self.assertRaises(ValidationError):
            import_xml(raw, warehouse.pk, "", "", "test")
        self.assertEqual(FarmStockReceipt.objects.count(), 1)
