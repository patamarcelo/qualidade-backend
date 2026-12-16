from django.test import SimpleTestCase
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
