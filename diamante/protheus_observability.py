"""Observe existing Protheus callbacks without adding stock side effects."""
import base64
import hashlib
import json
import logging
from functools import wraps

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone

from .models import ProtheusIntegrationEvent

logger = logging.getLogger(__name__)
EVENT_ATTR = "_protheus_integration_event_id"
# Do not persist authentication headers, query strings or Gmail provider details.
RESULT_FIELDS = (
    "received", "payload_type", "keys", "email_sent", "email_error",
    "doc", "filial_origem", "itens_count", "sucesso_count", "erro_count",
    "total_quantidade", "farmbox_input_values_send_enabled",
    "farmbox_input_values_payloads_count", "farmbox_input_values_sent_count",
    "farmbox_input_values_errors_count", "farmbox_input_values_payloads",
    "farmbox_input_values_sent", "farmbox_input_values_errors",
)


def json_value(value):
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder, ensure_ascii=False, allow_nan=False))


def _update(request, **fields):
    event_id = getattr(request, EVENT_ATTR, None)
    if event_id is None:
        return
    try:
        # Savepoint prevents an audit failure from poisoning a surrounding transaction.
        with transaction.atomic():
            ProtheusIntegrationEvent.objects.filter(pk=event_id).update(**fields)
    except Exception:
        logger.exception("Protheus fiscal audit update failed: event_id=%s", event_id)


def _start(request, event_type):
    try:
        body = request.body or b""
        try:
            raw = body.decode("utf-8")
            if "\x00" in raw:
                raise ValueError("PostgreSQL text cannot contain NUL")
        except (UnicodeDecodeError, ValueError):
            raw = "base64:" + base64.b64encode(body).decode("ascii")
        with transaction.atomic():
            event = ProtheusIntegrationEvent.objects.create(
                event_type=event_type, raw_body=raw,
                body_sha256=hashlib.sha256(body).hexdigest(),
                content_type=str(request.content_type or "")[:200],
            )
        setattr(request, EVENT_ATTR, event.pk)
    except Exception:
        # Observability must not interrupt the existing production integration.
        logger.exception("Unable to capture Protheus fiscal callback: %s", event_type)


def record_payload(request, payload):
    """Capture the parser output before enrichment or downstream network calls."""
    if getattr(request, EVENT_ATTR, None) is None:
        return
    try:
        doc = payload if isinstance(payload, dict) else {}
        _update(request, payload=json_value(payload), status="parsed",
                document=str(doc.get("doc") or doc.get("nf_doc") or "")[:80],
                origin_branch=str(doc.get("filial_origem") or "")[:40])
    except Exception:
        logger.exception("Unable to serialize parsed Protheus fiscal payload")


def record_enriched(request, payload):
    if getattr(request, EVENT_ATTR, None) is None:
        return
    try:
        _update(request, enriched_payload=json_value(payload))
    except Exception:
        logger.exception("Unable to serialize enriched Protheus fiscal payload")


def observe_fiscal_callback(event_type):
    """Run after DRF authentication/permissions; preserve the original response."""
    def decorate(view):
        @wraps(view)
        def wrapped(self, request, *args, **kwargs):
            _start(request, event_type)
            try:
                response = view(self, request, *args, **kwargs)
            except Exception as exc:
                _update(request, status="failed", completed_at=timezone.now(),
                        result={"exception_type": type(exc).__name__})
                raise
            if getattr(request, EVENT_ATTR, None) is not None:
                try:
                    data = response.data if isinstance(getattr(response, "data", None), dict) else {}
                    code = response.status_code
                    summary = {k: data[k] for k in RESULT_FIELDS if k in data}
                    summary["http_status"] = code
                    _update(request, status="completed" if 200 <= code < 400 else "failed",
                            completed_at=timezone.now(), result=json_value(summary))
                except Exception:
                    logger.exception("Unable to capture Protheus fiscal callback outcome")
            return response
        return wrapped
    return decorate
