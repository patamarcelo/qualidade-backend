from io import BytesIO
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from django.utils import timezone


def export_events(queryset):
    wb = Workbook()
    ws = wb.active
    ws.title = "Eventos fiscais"
    items = wb.create_sheet("Itens fiscais")
    ws.append(["ID","Recebido em","Tipo","Origem","NF","Fonte","Chave de acesso","Destino físico","Conciliação","Status","Itens"])
    items.append(["Evento","NF","Série","Código","Produto","Quantidade fiscal","Unidade","Valor fiscal","Destino filial","Destino armazém"])
    def safe(value):
        # Force untrusted strings to remain strings in Excel.
        return value
    def append(sheet, values):
        sheet.append(values)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    for event in queryset.iterator(chunk_size=200):
        payload = event.payload if isinstance(event.payload, dict) else {}
        rows = payload.get("itens") or []
        if not isinstance(rows, list):
            rows = []
        date = timezone.localtime(event.received_at).replace(tzinfo=None) if timezone.is_aware(event.received_at) else event.received_at
        destinations = "; ".join(sorted({str(r.warehouse) for r in event.stock_receipts.all() if r.warehouse_id}))
        append(ws, [event.pk,date,event.get_event_type_display(),event.origin_branch,event.document,
            "XML manual" if payload.get("source") == "manual_nfe_xml" else "Protheus",
            payload.get("access_key",""),destinations,getattr(event,"stock_reconciliation_state",""),
            event.get_status_display(),len(rows)])
        ws.cell(ws.max_row,2).number_format = "dd/mm/yyyy hh:mm"
        for row in rows:
            if isinstance(row,dict):
                append(items,[event.pk,str(row.get("nf_doc",event.document)),str(row.get("nf_serie","")),
                    str(row.get("produto","")),str(row.get("produto_desc","")),str(row.get("nf_quantidade","")),
                    str(row.get("fiscal_unit",row.get("unit",""))),str(row.get("nf_valor","")),
                    str(row.get("filial_destino","")),str(row.get("armazem_destino",""))])
    for sheet,widths in [(ws,[12,22,22,15,16,18,48,40,22,20,12]),(items,[12,16,10,18,45,22,14,20,20,20])]:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.font = Font(bold=True,color="FFFFFF")
            cell.fill = PatternFill("solid",fgColor="334155")
        for i,width in enumerate(widths,1):
            sheet.column_dimensions[get_column_letter(i)].width = width
    output = BytesIO()
    wb.save(output)
    return output.getvalue()
