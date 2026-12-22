"""Materialize the first imported base contour in eligible plantios only."""
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from ..models import Plantio


def plantio_cache_keys(safra, ciclo):
    return (
        f"get_plantio_operacoes_detail_json_program_qs_plantio_{safra}_{ciclo}",
        f"get_plantio_operacoes_detail_json_program_qs_plantio_web_{safra}_{ciclo}",
        f"get_plantio_operacoes_detail_qs_plantio_{safra}_{ciclo}",
        f"get_plantio_map_{safra}_{ciclo}",
    )


def sync_missing_plantio_geometry(talhao, *, confirmar=True):
    """Copy only geometry and center from a validated, imported base contour.

    The import caller locks the project before saving the base. Simulation
    counts eligible records without writing. No legacy Plantio.save() hooks
    run, so official, planned, planted and harvested areas remain untouched.
    """
    if (not talhao.ativo or not talhao.draw_default
            or talhao.talhao_origem_id is not None
            or not talhao.map_geo_points or not talhao.map_centro_id):
        return 0

    # SQL NULL, JSON null and an empty JSON array represent missing geometry.
    # Never replace a nonempty contour (even if malformed).
    candidates = Plantio.objects.filter(
        Q(map_geo_points__isnull=True) | Q(map_geo_points=None) | Q(map_geo_points=[]),
        talhao_id=talhao.pk,
        ativo=True,
        plantio_descontinuado=False,
        talhao_desativado=False,
        finalizado_colheita=False,
        farmbox_update_geometry=True,
    )
    if not confirmar:
        return candidates.count()

    with transaction.atomic():
        rows = list(candidates.order_by("pk").select_for_update(of=("self",))
                    .values_list("pk", "safra__safra", "ciclo__ciclo"))
        if not rows:
            return 0
        updated = candidates.filter(pk__in=[pk for pk, _, _ in rows]).update(
            map_geo_points=talhao.map_geo_points,
            map_centro_id=talhao.map_centro_id,
            modificado=timezone.now(),
        )
        keys = {key for _, safra, ciclo in rows for key in plantio_cache_keys(safra, ciclo)}
        if updated:
            # Bulk update intentionally bypasses save signals. Invalidate the
            # same caches after the surrounding import transaction commits.
            transaction.on_commit(lambda: cache.delete_many(sorted(keys)))
        return updated
