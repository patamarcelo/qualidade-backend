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
    xml = forms.FileField(label="Arquivo XML NF-e")


class ConfirmForm(forms.Form):
    token = forms.CharField(widget=forms.HiddenInput, max_length=2*MAX_XML)
    origin_branch = forms.CharField(label="Filial de origem (código Protheus)", max_length=40)
    warehouse = forms.ModelChoiceField(label="Almoxarifado de destino", queryset=FarmWarehouse.objects.none())
    reason = forms.CharField(label="Justificativa / conferência do destino", max_length=1000, widget=forms.Textarea(attrs={"rows":3}))
    confirmed = forms.BooleanField(label="Conferi o destinatário, a filial de origem e o almoxarifado. Entendo que esta importação não valida a NF na SEFAZ.")
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["warehouse"].queryset = FarmWarehouse.objects.filter(active=True).exclude(filial="").exclude(armazem="").select_related("fazenda").order_by("fazenda__nome","name")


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
