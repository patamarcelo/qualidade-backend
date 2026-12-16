"""Superuser-only preview and import in the existing fiscal admin."""
import base64
import binascii
from django import forms
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.contrib import messages
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import reverse
from rest_framework.exceptions import ValidationError
from diamante.models import FarmWarehouse
from .nfe_xml import parse_xml, read_upload, import_xml, MAX_XML

SALT = "diamante.nfe_xml.preview.v1"


class UploadForm(forms.Form):
    xml = forms.FileField(label="Arquivo XML NF-e", widget=forms.ClearableFileInput(attrs={"class":"form-control-file","accept":".xml,application/xml,text/xml"}))


class ConfirmForm(forms.Form):
    token = forms.CharField(widget=forms.HiddenInput, max_length=2*MAX_XML)
    origin_branch = forms.CharField(label="Filial de origem Protheus (opcional)", max_length=40, required=False, help_text="O XML contém o CNPJ do emitente, mas não o código interno da filial. Deixe vazio se desconhecido.")
    warehouse = forms.ModelChoiceField(label="Almoxarifado de destino", queryset=FarmWarehouse.objects.none())
    reason = forms.CharField(label="Observações (opcional)", max_length=1000, required=False, widget=forms.Textarea(attrs={"rows":2}))
    confirmed = forms.BooleanField(label="Conferi o destinatário e o almoxarifado de destino.")
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("origin_branch", "warehouse", "reason"):
            self.fields[name].widget.attrs["class"] = "form-control"
        self.fields["warehouse"].help_text = "Selecione o almoxarifado físico que receberá a mercadoria. Não é necessário vínculo com filial/armazém Protheus para XML manual. O destino deve ter projeto ativo vinculado."
        self.fields["warehouse"].queryset = FarmWarehouse.objects.filter(active=True).select_related("fazenda").order_by("fazenda__nome","name")


def xml_import_view(model_admin, request):
    if not request.user.is_superuser:
        raise PermissionDenied
    upload = UploadForm()
    form = None
    preview = None
    error = None
    if request.method == "POST":
        if request.POST.get("stage") == "confirm":
            form = ConfirmForm(request.POST)
            if form.is_valid():
                try:
                    signed = signing.loads(form.cleaned_data["token"], salt=SALT, max_age=900)
                    if signed["user"] != request.user.pk:
                        raise signing.BadSignature
                    raw = base64.b64decode(signed["xml"], validate=True)
                    preview = parse_xml(raw)
                    receipt = import_xml(raw, form.cleaned_data["warehouse"].pk,
                        form.cleaned_data["origin_branch"], form.cleaned_data["reason"], "django:"+str(request.user.pk))
                    messages.success(request, "NF importada. Recebimento pendente de conferência física; estoque inalterado.")
                    return redirect(reverse("admin:diamante_protheusintegrationevent_change", args=[receipt.event_id]))
                except (signing.BadSignature, binascii.Error, KeyError, ValueError):
                    error = "Prévia inválida ou expirada. Envie o XML novamente."
                    form = None
                except ValidationError as exc:
                    error = str(exc.detail)
            else:
                try:
                    signed = signing.loads(request.POST.get("token", ""), salt=SALT, max_age=900)
                    if signed["user"] != request.user.pk:
                        raise signing.BadSignature
                    preview = parse_xml(base64.b64decode(signed["xml"], validate=True))
                except (signing.BadSignature, binascii.Error, KeyError, ValueError, ValidationError):
                    form = None
                    error = "Prévia inválida ou expirada. Envie o XML novamente."
        else:
            upload = UploadForm(request.POST, request.FILES)
            if upload.is_valid():
                try:
                    raw = read_upload(upload.cleaned_data["xml"])
                    preview = parse_xml(raw)
                    token = signing.dumps({"user":request.user.pk,"xml":base64.b64encode(raw).decode("ascii")}, salt=SALT, compress=True)
                    form = ConfirmForm(initial={"token":token})
                except ValidationError as exc:
                    error = str(exc.detail)
    return TemplateResponse(request, "admin/diamante/protheusintegrationevent/import_xml.html", {
        **model_admin.admin_site.each_context(request), "opts":model_admin.model._meta,
        "title":"Importar XML NF-e", "upload":upload, "form":form,"preview":preview,"error":error})
