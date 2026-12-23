"""Paid guest export notifications. Private audit/outbox lives inside guest_checkout_v1.

Both messages use the existing KML-only Resend credentials and sender. No user
account, raw storage URL, original input attachments or BCC is required.
"""
import html
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import requests
import stripe
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import close_old_connections, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from kmltools.models import KMLMergeJob
from kmltools import guest_checkout as guest

logger = logging.getLogger(__name__)
CHANNELS = ("customer", "admin")
MAX_ATTEMPTS = 3
LEASE = timedelta(minutes=2)
IDEMPOTENCY_WINDOW = timedelta(hours=23)
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="kml-guest-email")


def _email(value):
    if not isinstance(value, str):
        return ""
    value = value.strip()
    try:
        validate_email(value)
    except ValidationError:
        return ""
    return value if len(value) <= 254 else ""


def capture_customer_details(state, session):
    details = session.get("customer_details") or {}
    if not state.get("customer_email"):
        email = _email(details.get("email")) or _email(session.get("customer_email"))
        if email:
            state["customer_email"] = email
    if isinstance(session.get("livemode"), bool):
        state["livemode"] = session["livemode"]
    if not state.get("payment_intent") and isinstance(session.get("payment_intent"), str):
        state["payment_intent"] = session["payment_intent"]


def prepare_notifications(state, channels=CHANNELS):
    """Only verified live payments enqueue real messages."""
    if state.get("livemode") is not True:
        return
    items = state.setdefault("notifications", {})
    for channel in channels:
        if channel in items:
            continue
        if channel == "customer" and state.get("email_sent_at"):
            items[channel] = {"status": "sent", "sent_at": state["email_sent_at"], "legacy": True}
        else:
            items[channel] = {"status": "pending", "attempts": 0, "generation": 1}


def _paid_job(job, state):
    return (
        state.get("paid_at")
        and state.get("session_id")
        and state.get("livemode") is True
        and job.status == KMLMergeJob.STATUS_SUCCESS
        and job.download_unlocked
        and job.download_unlock_source == guest.KIND
        and job.storage_path
    )


def _amount(state):
    amount = state.get("amount_total")
    currency = str(state.get("currency") or "").upper()
    if isinstance(amount, int) and currency == "USD":
        return f"US$ {amount // 100}.{amount % 100:02d}"
    return f"{amount} {currency} (Stripe minor units)"


def _payload(job, state, channel):
    sender = os.getenv("KML_DEFAULT_FROM", "KML Unifier <team@kmlunifier.com>")
    reply = os.getenv("KML_REPLY_EMAIL", "contact@kmlunifier.com")
    if channel == "customer":
        recipient = _email(state.get("customer_email"))
        if not recipient:
            return None, "Stripe customer email is missing"
        url = html.escape(guest._signed_url(job.pk, state["session_id"], source="email"), quote=True)
        subject = "Your KML Unifier export is ready"
        body = (
            '<h2>Your payment is confirmed</h2><p>Your merged KML is ready.</p>'
            f'<p><a href="{url}">Download your KML</a></p>'
            '<p>This private link is valid for 30 days. Need help? contact@kmlunifier.com</p>'
        )
    else:
        # Same administrative recipient as the former download email's BCC;
        # an explicit empty setting disables the administrative message.
        recipient = _email(os.getenv("KML_SALES_NOTIFICATION_EMAIL", "patamarcelo@gmail.com"))
        if not recipient:
            return None, "KML_SALES_NOTIFICATION_EMAIL missing or invalid"
        subject = "KML Unifier — New confirmed guest sale"
        fields = (
            ("Product", "Single KML Export"),
            ("Amount", _amount(state)),
            ("Customer email", state.get("customer_email") or "Not provided"),
            ("Payment confirmed", state.get("paid_at")),
            ("Checkout session", state.get("session_id")),
            ("Payment intent", state.get("payment_intent") or "—"),
            ("Job", job.pk),
            ("Country", job.visitor_country_name or job.visitor_country or "—"),
            ("Result", "Unlocked"),
        )
        body = '<h2>New confirmed sale</h2>' + "".join(
            f"<p><b>{html.escape(str(label))}:</b> {html.escape(str(value))}</p>"
            for label, value in fields
        )
        # No customer download capability in the administrative message.
    return {"from": sender, "to": [recipient], "reply_to": reply, "subject": subject, "html": body}, None


def _claim(job_id, channel):
    with transaction.atomic():
        job = KMLMergeJob.objects.select_for_update().filter(pk=job_id).first()
        if not job:
            return None
        state = guest._state(job)
        record = (state.get("notifications") or {}).get(channel)
        if not _paid_job(job, state) or not record or record.get("status") == "sent":
            return None
        now = timezone.now()
        started = parse_datetime(record.get("started_at") or "")
        if record.get("status") == "sending" and started and now - started < LEASE:
            return None
        first = parse_datetime(record.get("first_attempt_at") or "")
        if first and now - first >= IDEMPOTENCY_WINDOW:
            record.update(status="review", error="Idempotency window elapsed; manual retry required")
            guest._save(job, state)
            return None
        if record.get("attempts", 0) >= MAX_ATTEMPTS:
            if record.get("status") == "sending":
                record.update(status="review", error="Previous attempt interrupted; manual retry required")
                guest._save(job, state)
            return None
        if record.get("status") == "review":
            return None
        if not os.getenv("RESEND_EMAIL_API_KEY_KMLUNIFIER"):
            record.update(status="blocked", error="Resend API key not configured")
            guest._save(job, state)
            return None
        # Persist the exact request before sending: retries must reuse both
        # the same signed URL and the same Resend idempotency key.
        payload = record.get("payload")
        if not payload:
            payload, error = _payload(job, state, channel)
            if error:
                record.update(status="blocked", error=error)
                guest._save(job, state)
                return None
            record["payload"] = payload
        claim = uuid4().hex
        record.update(
            status="sending", claim=claim, started_at=now.isoformat(),
            attempts=record.get("attempts", 0) + 1, error="",
        )
        record.setdefault("first_attempt_at", now.isoformat())
        guest._save(job, state)
        key = f"kml-guest-v2-{channel}-{state['session_id']}-{record['generation']}"
        return claim, key, payload


def _finish(job_id, channel, claim, *, message_id=None, error=None):
    with transaction.atomic():
        job = KMLMergeJob.objects.select_for_update().filter(pk=job_id).first()
        if not job:
            return
        state = guest._state(job)
        record = (state.get("notifications") or {}).get(channel) or {}
        if record.get("claim") != claim:
            return
        record.pop("claim", None)
        if message_id:
            record.update(status="sent", sent_at=guest._now(), message_id=message_id, error="")
            record.pop("payload", None)
            if channel == "customer":
                state["email_sent_at"] = record["sent_at"]  # legacy compatibility
                job.download_email_sent_at = timezone.now()
                job.save(update_fields=["download_email_sent_at"])
            guest._save(job, state, "recovery_email_sent" if channel == "customer" else "admin_sale_email_sent")
        else:
            record.update(status="failed", error=error or "Resend returned no message ID")
            guest._save(job, state, "recovery_email_failed" if channel == "customer" else "admin_sale_email_failed")


def _send_once(job_id, channel):
    claimed = _claim(job_id, channel)
    if not claimed:
        return False
    claim, key, payload = claimed
    try:
        response = requests.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {os.environ['RESEND_EMAIL_API_KEY_KMLUNIFIER']}",
                "Idempotency-Key": key,
            },
            json=payload, timeout=8,
        )
        response.raise_for_status()
        message_id = response.json().get("id")
        if not isinstance(message_id, str) or not message_id:
            raise ValueError("Missing Resend message ID")
    except Exception as exc:
        code = getattr(getattr(exc, "response", None), "status_code", None)
        error = f"Resend HTTP {code}" if code else type(exc).__name__
        _finish(job_id, channel, claim, error=error)
        logger.warning("KML guest %s email failed for job %s: %s", channel, job_id, error)
        return True  # retry if attempts remain
    _finish(job_id, channel, claim, message_id=message_id)
    return False


def process_notifications(job_id, channels=CHANNELS):
    """Background worker; failures never roll back Stripe fulfillment."""
    close_old_connections()
    try:
        # First attempt both channels independently before waiting for retries.
        pending = list(channels)
        for attempt in range(MAX_ATTEMPTS):
            pending = [channel for channel in pending if _send_once(job_id, channel)]
            if not pending or attempt == MAX_ATTEMPTS - 1:
                break
            time.sleep(2 ** (attempt + 1))
    except Exception:
        logger.exception("KML guest notification processing failed for job %s", job_id)
    finally:
        close_old_connections()


def queue_notifications(job_id, channels=CHANNELS):
    try:
        _executor.submit(process_notifications, job_id, channels)
    except Exception:
        # Pending records survive worker/process failure and are recoverable.
        logger.exception("Could not schedule KML guest notifications for job %s", job_id)


def reconcile_guest_payment(job):
    """Fetch an existing checkout from Stripe without sending any email."""
    state = guest._state(job)
    if not state.get("paid_at") or not state.get("session_id") or job.download_unlock_source != guest.KIND:
        return False
    key = os.getenv("STRIPE_SECRET_KEY")
    if not key:
        return False
    session = stripe.checkout.Session.retrieve(state["session_id"], api_key=key)
    return guest.fulfill_guest_session(session, notify=False)


def retry_guest_notifications(job_id, *, resend_customer=False):
    """Explicit admin action. Do not repeat accepted messages unless requested."""
    with transaction.atomic():
        job = KMLMergeJob.objects.select_for_update().filter(pk=job_id).first()
        if not job:
            return False
        state = guest._state(job)
        if not _paid_job(job, state):
            return False
        channels = ("customer",) if resend_customer else CHANNELS
        prepare_notifications(state, channels)
        items = state["notifications"]
        now = timezone.now()
        changed = False
        for channel, record in items.items():
            if channel not in CHANNELS:
                continue
            started = parse_datetime(record.get("started_at") or "")
            if record.get("status") == "sending" and started and now - started < LEASE:
                continue
            if record.get("status") == "sent" and not (resend_customer and channel == "customer"):
                continue
            if resend_customer and channel != "customer":
                continue
            if channel == "customer" and not state.get("customer_email"):
                continue
            first = parse_datetime(record.get("first_attempt_at") or "")
            if record.get("status") == "sent" or (first and now - first >= IDEMPOTENCY_WINDOW):
                # Explicit resend/new attempt outside the provider's deduplication window.
                items[channel] = {
                    "status": "pending", "attempts": 0,
                    "generation": record.get("generation", 0) + 1,
                    "previous_sent_at": record.get("sent_at"),
                }
            else:
                record.update(status="pending", attempts=0, error="")
                record.pop("claim", None)
            changed = True
        if changed:
            guest._save(job, state)
            transaction.on_commit(lambda: queue_notifications(job_id, channels))
        return changed


def refresh_guest_delivery_status(job_id):
    """Read Resend's last known email event without sending anything."""
    key = os.getenv("RESEND_EMAIL_API_KEY_KMLUNIFIER")
    if not key:
        return 0
    job = KMLMergeJob.objects.filter(pk=job_id).first()
    if not job:
        return 0
    state = guest._state(job)
    if not _paid_job(job, state):
        return 0
    checked = 0
    for channel, record in (state.get("notifications") or {}).items():
        if channel not in CHANNELS or record.get("status") != "sent":
            continue
        message_id = record.get("message_id")
        if not message_id:
            continue  # old flow did not persist a provider ID
        try:
            # Provider-generated ID is a UUID; don't insert arbitrary paths.
            from uuid import UUID
            message_id = str(UUID(message_id))
            response = requests.get(
                f"https://api.resend.com/emails/{message_id}",
                headers={"Authorization": f"Bearer {key}"}, timeout=8,
            )
            response.raise_for_status()
            event = response.json().get("last_event")
            if not isinstance(event, str) or len(event) > 40:
                continue
            with transaction.atomic():
                job = KMLMergeJob.objects.select_for_update().get(pk=job_id)
                locked = guest._state(job)
                current = (locked.get("notifications") or {}).get(channel) or {}
                if current.get("message_id") == message_id:
                    current.update(last_event=event, delivery_checked_at=guest._now())
                    guest._save(job, locked)
                    checked += 1
        except Exception:
            logger.warning("Could not refresh guest %s delivery status for job %s", channel, job_id)
    return checked
