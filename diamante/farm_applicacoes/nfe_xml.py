"""Administrative NF-e XML staging, without stock or external side effects."""
import hashlib
import re
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from xml.etree.ElementTree import ParseError
from django.db import transaction, connection
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from diamante.models import FarmStockReceipt, FarmStockReceiptItem, FarmWarehouse, FarmWarehouseProject, ProtheusIntegrationEvent
from .receipt_services import code, decimal_value

NS = {"n": "http://www.portalfiscal.inf.br/nfe"}
MAX_XML = 1024 * 1024
XML_SOURCE = "manual_nfe_xml"


def read_upload(upload):
    if upload is None or upload.size > MAX_XML:
        raise ValidationError("Selecione um XML de até 1 MB.")
    return upload.read(MAX_XML + 1)


def parse_xml(raw):
    if not raw or len(raw) > MAX_XML:
        raise ValidationError("XML vazio ou maior que 1 MB.")
    try:
        root = ElementTree.fromstring(raw, forbid_dtd=True, forbid_entities=True, forbid_external=True)
        raw.decode("utf-8-sig")
    except (ParseError, DefusedXmlException, UnicodeError, ValueError):
        raise ValidationError("XML inválido ou não permitido.")
    def get(node, path):
        return (node.findtext(path, default="", namespaces=NS) or "").strip()
    if root.tag != "{"+NS["n"]+"}nfeProc" or root.get("versao") != "4.00":
        raise ValidationError("Envie o XML processado da NF-e 4.00 (nfeProc).")
    notes = root.findall("n:NFe/n:infNFe", NS)
    protocols = root.findall("n:protNFe/n:infProt", NS)
    if len(notes) != 1 or len(protocols) != 1:
        raise ValidationError("Esperada exatamente uma NF-e e um protocolo.")
    n, p = notes[0], protocols[0]
    key = get(p, "n:chNFe")
    if not re.fullmatch(r"[0-9]{44}", key) or n.get("Id") != "NFe"+key:
        raise ValidationError("Chave de acesso inconsistente.")
    digits = sum(int(d)*(2+i%8) for i,d in enumerate(reversed(key[:-1])))
    if int(key[-1]) != (11-digits%11 if digits%11 > 1 else 0):
        raise ValidationError("Dígito verificador da chave inválido.")
    doc = get(n, "n:ide/n:nNF")
    series = get(n, "n:ide/n:serie")
    issuer = get(n, "n:emit/n:CNPJ")
    if (not re.fullmatch(r"[0-9]{1,9}", doc) or not re.fullmatch(r"[0-9]{1,3}", series)
            or issuer != key[6:20] or doc.zfill(9) != key[25:34] or series.zfill(3) != key[22:25]
            or key[20:22] != "55" or get(n,"n:ide/n:mod") != "55"):
        raise ValidationError("Identificação fiscal inconsistente.")
    # The operational export from some sources omits tpAmb in infProt.
    # Accept only absence, never an explicitly conflicting or empty value.
    protocol_env_node = p.find("n:tpAmb", NS)
    protocol_env = get(p, "n:tpAmb")
    if (get(n,"n:ide/n:tpAmb") != "1" or (protocol_env_node is not None and protocol_env != "1")
            or get(p,"n:cStat") != "100" or not get(p,"n:nProt")
            or get(n,"n:ide/n:finNFe") != "1"):
        raise ValidationError("NF-e normal de produção com protocolo de autorização obrigatório.")
    warnings = []
    if protocol_env_node is None:
        warnings.append("O protocolo não informa tpAmb; a identificação da NF-e indica produção (1).")
    if root.find("n:NFe/{http://www.w3.org/2000/09/xmldsig#}Signature", NS) is None:
        warnings.append("XML sem assinatura digital. A autenticidade fiscal não foi verificada.")
    rows = []
    details = n.findall("n:det", NS)
    if len(details) > 999:
        raise ValidationError("NF-e excede o limite de 999 itens.")
    # Reserve all explicit indices first, so a missing index never collides
    # with a valid number elsewhere in a partially indexed export.
    seen = set()
    for det in details:
        index = det.get("nItem")
        if index is None:
            continue
        if not re.fullmatch(r"[0-9]{1,3}", index) or not int(index) or int(index) in seen:
            raise ValidationError("Índice fiscal inválido ou repetido.")
        seen.add(int(index))
    inferred = 0
    for position, det in enumerate(details, 1):
        index = det.get("nItem")
        missing_index = index is None
        if missing_index:
            # Prefer the order in the XML, falling back to the next free
            # internal index. Do not modify the source XML.
            index = position if position not in seen else next(i for i in range(1, 1000) if i not in seen)
            seen.add(index)
            inferred += 1
        else:
            index = int(index)
        qty = decimal_value(get(det,"n:prod/n:qCom"), "Quantidade")
        value = decimal_value(get(det,"n:prod/n:vProd"), "Valor")
        fiscal_unit = get(det,"n:prod/n:uCom").upper()
        unit = {"L":"l","KG":"kg","UN":"un"}.get(fiscal_unit, "")
        if qty <= 0:
            raise ValidationError("Quantidade deve ser positiva.")
        rows.append(dict(item_index=int(index), protheus_code=code(get(det,"n:prod/n:cProd"),"Produto",80),
            description=code(get(det,"n:prod/n:xProd"),"Descrição",300), fiscal_quantity=str(qty),
            fiscal_value=str(value), unit=unit, fiscal_unit=fiscal_unit, cfop=get(det,"n:prod/n:CFOP")))
        if missing_index:
            rows[-1].update(item_index_inferred=True, xml_position=position)
    if inferred:
        warnings.append(f"{inferred} item(ns) sem nItem: numeração interna atribuída automaticamente, sem alterar o XML.")
    if not rows:
        raise ValidationError("NF-e sem produtos.")
    return dict(access_key=key, document=str(int(doc)), series=str(int(series)), issuer_cnpj=issuer,
        issuer=get(n,"n:emit/n:xNome"), recipient=get(n,"n:dest/n:xNome"),
        recipient_tax_id=get(n,"n:dest/n:CNPJ") or get(n,"n:dest/n:CPF"),
        issued_at=get(n,"n:ide/n:dhEmi"), protocol=get(p,"n:nProt"),
        total=str(decimal_value(get(n,"n:total/n:ICMSTot/n:vNF"),"Total NF")),
        items=rows, warnings=warnings, sha256=hashlib.sha256(raw).hexdigest())


def document_filter(document):
    return r"^0*" + str(int(document)) + r"$"


@transaction.atomic
def import_xml(raw, warehouse_id, origin_branch, reason, actor_uid):
    data = parse_xml(raw)
    origin = code(origin_branch, "Filial de origem Protheus", 40) if origin_branch else ""
    reason = code(reason, "Justificativa do destino e da importação", 1000) if reason else "Destino confirmado na importação manual do XML."
    from .receipt_services import lock_fiscal_imports
    lock_fiscal_imports()
    # Legacy callbacks do not consistently contain the access key. Fail closed
    # on any matching number, even across branches, until an admin reconciles it.
    pattern = document_filter(data["document"])
    if (ProtheusIntegrationEvent.objects.filter(document__regex=pattern).exists()
            or FarmStockReceipt.objects.filter(document__regex=pattern).exists()
            or ProtheusIntegrationEvent.objects.filter(payload__access_key=data["access_key"]).exists()):
        raise ValidationError("Já existe evento ou recebimento com esta NF. Revise a conciliação; nenhuma duplicata foi criada.")
    warehouse = FarmWarehouse.objects.select_for_update().filter(pk=warehouse_id, active=True).first()
    if not warehouse:
        raise ValidationError("Selecione um almoxarifado ativo.")
    if not FarmWarehouseProject.objects.filter(warehouse=warehouse, active=True,
            projeto__fazenda_id=warehouse.fazenda_id, projeto__farm_applicacoes_enabled=True).exists():
        raise ValidationError("Almoxarifado sem projeto ativo vinculado.")
    payload = dict(data, source=XML_SOURCE, filial_origem=origin, itens=[
        dict(row, produto=row["protheus_code"], produto_desc=row["description"],
             nf_doc=data["document"], nf_serie=data["series"], filial_destino=warehouse.filial,
             armazem_destino=warehouse.armazem, nf_quantidade=row["fiscal_quantity"], nf_valor=row["fiscal_value"])
        for row in data["items"]])
    event = ProtheusIntegrationEvent.objects.create(event_type="nf_received", status="completed",
        completed_at=timezone.now(), document=data["document"], origin_branch=origin,
        content_type="application/xml", body_sha256=data["sha256"], raw_body=raw.decode("utf-8-sig"),
        payload=payload, result={"source":XML_SOURCE,"authorization_verified_online":False,"actor":actor_uid,
            "warnings":data["warnings"]})
    receipt = FarmStockReceipt.objects.create(event=event, warehouse=warehouse, document=data["document"],
        series=data["series"], origin_branch=origin, destination_branch=warehouse.filial,
        destination_storage=warehouse.armazem, status="pending",
        destination_audit=[{"action":"xml_import","actor":actor_uid,"at":timezone.now().isoformat(),
            "warehouse_id":warehouse.pk,"reason":reason,"access_key":data["access_key"],
            "warnings":data["warnings"]}])
    for row in data["items"]:
        FarmStockReceiptItem.objects.create(receipt=receipt, item_index=row["item_index"],
            protheus_code=row["protheus_code"], description=row["description"],
            fiscal_quantity=row["fiscal_quantity"], fiscal_value=row["fiscal_value"],
            expected_quantity=row["fiscal_quantity"],
            unit=row["unit"], source=row)
    return receipt
