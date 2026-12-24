"""Superuser-only cancellation of an unconfirmed receipt, preserving the fiscal event."""
from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from django.template.response import TemplateResponse
from django.urls import reverse
from django.http import HttpResponseNotAllowed, HttpResponseRedirect
from rest_framework.exceptions import ValidationError
from diamante.models import FarmStockReceipt, ProtheusIntegrationEvent
from .receipt_services import cancel_fiscal_receipt, fiscal_cancellation_block_reason


class CancelReceiptForm(forms.Form):
    receipt = forms.TypedChoiceField(label="Recebimento a cancelar", coerce=int, widget=forms.RadioSelect)
    reason = forms.CharField(label="Motivo do cancelamento", max_length=1000,
                             widget=forms.Textarea(attrs={"rows": 3, "class": "form-control"}))
    confirmed = forms.BooleanField(label="Confirmo o cancelamento deste recebimento fiscal.")

    def __init__(self, *args, eligible, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["receipt"].choices = [
            (r.pk, f"NF {r.document} · Série {r.series or '—'} · {r.warehouse or 'Sem destino'} (recebimento #{r.pk})")
            for r in eligible
        ]
        if len(eligible) == 1:
            self.fields["receipt"].initial = eligible[0].pk


def cancel_receipt_view(model_admin, request, event_id):
    if not request.user.is_superuser:
        raise PermissionDenied
    if request.method not in ("GET", "POST"):
        return HttpResponseNotAllowed(["GET", "POST"])
    event = get_object_or_404(ProtheusIntegrationEvent, pk=event_id, event_type="nf_received")
    rows = list(FarmStockReceipt.objects.filter(event=event, source_type="fiscal")
                .select_related("warehouse__fazenda").order_by("pk"))
    details = [{"receipt": r, "blocked": fiscal_cancellation_block_reason(r)} for r in rows]
    eligible = [row["receipt"] for row in details if not row["blocked"]]
    form = CancelReceiptForm(request.POST if request.method == "POST" else None, eligible=eligible)
    if request.method == "POST" and form.is_valid():
        try:
            receipt = cancel_fiscal_receipt(event.pk, form.cleaned_data["receipt"],
                                            "django:" + str(request.user.pk), form.cleaned_data["reason"])
        except ValidationError as exc:
            form.add_error(None, str(exc.detail))
        else:
            messages.success(request, f"NF {receipt.document} cancelada. Pendência removida; estoque físico inalterado.")
            return HttpResponseRedirect(reverse("admin:diamante_protheusintegrationevent_change", args=[event.pk]))
    return TemplateResponse(request, "admin/diamante/protheusintegrationevent/cancel_receipt.html", {
        **model_admin.admin_site.each_context(request), "opts": model_admin.model._meta,
        "title": "Cancelar recebimento fiscal", "event": event, "details": details,
        "eligible": eligible, "form": form,
    })
