"""Guest single-export checkout, isolated from account credits and subscriptions."""
import logging
import os

import stripe
from django.core import signing
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import FileResponse, Http404
from django.utils import timezone
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from .authentication import FirebaseAuthentication
from .models import KMLMergeJob

logger = logging.getLogger(__name__)
GUEST_KEY = "guest_checkout_v1"
FUNNEL_KEY = "conversion_v1"
SALT = "kmltools.guest-download.v1"
KIND = "guest_single_export"
PUBLIC_EVENTS = {"offer_viewed", "single_clicked", "pack_clicked", "login_started", "login_completed", "checkout_failed", "checkout_cancelled"}
LINK_MAX_AGE = 30 * 24 * 60 * 60


class GuestThrottle(AnonRateThrottle):
    rate = "30/min"


def _now():
    return timezone.now().isoformat()


def _site():
    return os.getenv("KML_SITE_URL", "https://kmlunifier.com").rstrip("/")


def _api():
    return os.getenv("KML_PUBLIC_API_URL", "https://diamante-quality.up.railway.app/kmltools").rstrip("/")


def _state(job):
    return dict((job.metrics or {}).get(GUEST_KEY) or {})


def _save(job, state=None, event=None):
    metrics = dict(job.metrics or {})
    if state is not None:
        metrics[GUEST_KEY] = state
    if event:
        funnel = dict(metrics.get(FUNNEL_KEY) or {})
        if event not in funnel:
            funnel[event] = _now()
        metrics[FUNNEL_KEY] = funnel
    job.metrics = metrics
    job.save(update_fields=["metrics"])


def _owned_job(request, job_id, guest_only=False):
    # The existing random browser ID is a capability. UUID alone grants no access.
    anon = (request.headers.get("X-ANON-ID") or "").strip()
    user = request.user if getattr(request.user, "is_authenticated", False) else None
    job = KMLMergeJob.objects.select_for_update().filter(pk=job_id).first()
    if not job or job.status != KMLMergeJob.STATUS_SUCCESS or not job.storage_path:
        raise Http404
    if guest_only:
        if not anon or not job.anon_id or anon != job.anon_id:
            raise Http404
        if job.user_id and job.user_id != getattr(user, "pk", None):
            # A paid guest may still return from Stripe after signing in elsewhere.
            if not _state(job).get("session_id"):
                raise Http404
    elif not ((user and job.user_id == user.pk) or (anon and job.anon_id == anon)):
        raise Http404
    return job


def _return_url(job_id, session_id="{CHECKOUT_SESSION_ID}"):
    return f"{_site()}/?guest_checkout=success&job_id={job_id}&session_id={session_id}"


def _signed_url(job_id, session_id, *, source=None):
    payload = {"job": str(job_id), "session": session_id}
    if source == "email":
        payload["source"] = "email"
    token = signing.dumps(payload, salt=SALT)
    return f"{_api()}/billing/guest-file/{token}/"


def _session_matches(session, job, state):
    metadata = session.get("metadata") or {}
    return (
        session.get("id") == state.get("session_id")
        and session.get("mode") == "payment"
        and metadata.get("kind") == KIND
        and metadata.get("job_id") == str(job.pk)
        and session.get("payment_status") == "paid"
    )


def fulfill_guest_session(session, *, notify=True):
    """Idempotent fulfillment; only Stripe-verified paid sessions may unlock."""
    from .newservices.guest_email import capture_customer_details, prepare_notifications, queue_notifications

    metadata = session.get("metadata") or {}
    if metadata.get("kind") != KIND or not metadata.get("job_id"):
        return False
    with transaction.atomic():
        job = KMLMergeJob.objects.select_for_update().filter(pk=metadata["job_id"]).first()
        if not job or job.status != KMLMergeJob.STATUS_SUCCESS or not job.storage_path:
            return False
        state = _state(job)
        if not _session_matches(session, job, state):
            return False
        newly_paid = not state.get("paid_at")
        if newly_paid:
            state.update(paid_at=_now(), amount_total=session.get("amount_total"), currency=session.get("currency"))
            if not job.download_unlocked:
                job.download_unlocked = True
                job.download_unlocked_at = timezone.now()
                job.download_unlock_source = KIND
                job.save(update_fields=["download_unlocked", "download_unlocked_at", "download_unlock_source"])
        capture_customer_details(state, session)
        # Do not retroactively email older purchases just because Stripe replays
        # a webhook. Administrators can explicitly reconcile/retry them.
        if notify and (newly_paid or state.get("notifications")):
            prepare_notifications(state)
        _save(job, state, "payment_confirmed")
        if notify and state.get("notifications"):
            transaction.on_commit(lambda job_id=job.pk: queue_notifications(job_id))
    return True


class ConversionEventView(APIView):
    authentication_classes = (FirebaseAuthentication,)
    permission_classes = (AllowAny,)
    throttle_classes = (GuestThrottle,)

    def post(self, request, job_id):
        event = request.data.get("event")
        if not isinstance(event, str) or event not in PUBLIC_EVENTS:
            return Response({"detail": "Invalid event."}, status=400)
        with transaction.atomic():
            job = _owned_job(request, job_id)
            _save(job, event=event)
        return Response(status=204)


class GuestCheckoutView(APIView):
    authentication_classes = (FirebaseAuthentication,)
    permission_classes = (AllowAny,)
    throttle_classes = (GuestThrottle,)

    def post(self, request, job_id):
        if os.getenv("KML_GUEST_CHECKOUT_ENABLED", "true").lower() in ("false", "0", "off"):
            return Response({"detail": "Guest checkout is temporarily unavailable. Sign in to purchase."}, status=503)
        stripe.api_key = os.getenv("STRIPE_SECRET_KEY")
        price_id = os.getenv("STRIPE_PRICE_ID_SINGLE_1")
        if not stripe.api_key or not price_id:
            return Response({"detail": "Checkout is temporarily unavailable."}, status=503)
        # Lock per job to reuse open sessions and prevent duplicate purchases.
        # Stripe idempotency also protects retries after a failed database write.
        try:
            with transaction.atomic():
                job = _owned_job(request, job_id, guest_only=True)
                state = _state(job)
                _save(job, event="single_clicked")
                old_id = state.get("session_id")
                if state.get("paid_at") and old_id:
                    return Response({"checkout_url": _return_url(job.pk, old_id)})
                if job.user_id and not old_id:
                    return Response({"detail": "Sign in to purchase this account result."}, status=409)
                if job.download_unlocked and not old_id:
                    return Response({"detail": "This result is already unlocked. Sign in to download."}, status=409)
                if old_id:
                    old = stripe.checkout.Session.retrieve(old_id)
                    if old.get("status") == "complete":
                        return Response({"checkout_url": _return_url(job.pk, old_id)})
                    if old.get("status") == "open" and old.get("url"):
                        return Response({"checkout_url": old["url"]})
                    if old.get("status") != "expired":
                        return Response({"detail": "Checkout is being processed. Please try again."}, status=409)
                session = stripe.checkout.Session.create(
                    mode="payment",
                    line_items=[{"price": price_id, "quantity": 1}],
                    success_url=_return_url(job.pk),
                    cancel_url=f"{_site()}/result/{job.pk}?guest_checkout=cancel",
                    customer_creation="if_required",
                    metadata={"kind": KIND, "job_id": str(job.pk)},
                    idempotency_key=f"kml-guest-{job.pk}-{old_id or 'first'}",
                )
                state = {"session_id": session["id"], "created_at": _now()}
                _save(job, state, "checkout_created")
                return Response({"checkout_url": session["url"]})
        except Http404:
            raise
        except Exception:
            logger.exception("Guest checkout creation failed for job %s", job_id)
            with transaction.atomic():
                job = _owned_job(request, job_id, guest_only=True)
                _save(job, event="checkout_failed")
            return Response({"detail": "Could not open secure checkout. Please try again."}, status=502)


class GuestPaymentView(APIView):
    authentication_classes = (FirebaseAuthentication,)
    permission_classes = (AllowAny,)
    throttle_classes = (GuestThrottle,)

    def post(self, request, job_id):
        with transaction.atomic():
            job = _owned_job(request, job_id, guest_only=True)
            state = _state(job)
        session_id = state.get("session_id")
        if not session_id or request.data.get("session_id") != session_id:
            raise Http404
        if not state.get("paid_at"):
            stripe.api_key = os.getenv("STRIPE_SECRET_KEY")
            try:
                session = stripe.checkout.Session.retrieve(session_id)
                if not fulfill_guest_session(session):
                    return Response({"detail": "Payment is not confirmed yet."}, status=409)
            except Exception:
                logger.exception("Guest payment verification failed for job %s", job_id)
                return Response({"detail": "Could not verify payment. Please try again."}, status=502)
        elif state.get("notifications"):
            from .newservices.guest_email import queue_notifications
            queue_notifications(job_id)
        return Response({"download_url": _signed_url(job_id, session_id)})


class GuestFileView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    throttle_classes = (GuestThrottle,)

    def get(self, request, token):
        try:
            payload = signing.loads(token, salt=SALT, max_age=LINK_MAX_AGE)
            with transaction.atomic():
                job = KMLMergeJob.objects.select_for_update().get(pk=payload["job"])
                state = _state(job)
                if not state.get("paid_at") or state.get("session_id") != payload["session"] or not job.download_unlocked or job.status != KMLMergeJob.STATUS_SUCCESS:
                    raise Http404
                file = default_storage.open(job.storage_path, "rb")
                now = timezone.now()
                job.first_downloaded_at = job.first_downloaded_at or now
                job.last_downloaded_at = now
                job.download_count += 1
                job.save(update_fields=["first_downloaded_at", "last_downloaded_at", "download_count"])
                if payload.get("source") == "email":
                    state["email_download_count"] = state.get("email_download_count", 0) + 1
                    state["email_last_downloaded_at"] = _now()
                _save(job, state, event="file_downloaded")
        except (signing.BadSignature, KMLMergeJob.DoesNotExist, KeyError, ValueError, FileNotFoundError):
            raise Http404
        response = FileResponse(file, as_attachment=True, filename=f"kmlunifier-{job.pk}.kml", content_type="application/vnd.google-earth.kml+xml")
        response["Cache-Control"] = "private, no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response
