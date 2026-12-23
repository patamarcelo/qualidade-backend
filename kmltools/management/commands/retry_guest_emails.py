"""Resume guest notification outbox after interruptions (no historical backfill)."""
from django.core.management.base import BaseCommand
from django.db.models import Q

from kmltools.guest_checkout import KIND
from kmltools.models import KMLMergeJob
from kmltools.newservices.guest_email import MAX_ATTEMPTS, process_notifications


class Command(BaseCommand):
    help = "Retry queued/failed guest payment emails; accepted messages are skipped."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50)

    def handle(self, *args, **options):
        pending = Q()
        for channel in ("customer", "admin"):
            prefix = f"metrics__guest_checkout_v1__notifications__{channel}"
            pending |= Q(**{
                f"{prefix}__status__in": ["pending", "sending", "failed", "blocked"],
                f"{prefix}__attempts__lt": MAX_ATTEMPTS,
            })
        jobs = KMLMergeJob.objects.filter(
            pending, download_unlock_source=KIND, download_unlocked=True,
            status=KMLMergeJob.STATUS_SUCCESS,
        ).order_by("-created_at").values_list("pk", flat=True)
        job_ids = list(jobs[:max(1, options["limit"])])
        for job_id in job_ids:
            process_notifications(job_id)
        self.stdout.write(f"Processed {len(job_ids)} guest notification jobs.")
