"""Only discard AP counters when the project's operational AP collection is empty."""
import logging

from django.db import models
from django.db.models.deletion import ProtectedError

logger = logging.getLogger(__name__)


def _has_applications(projects):
    from qualidade_project.mongo_api import conect_mongo_db

    # The management API scopes applications by the persisted project name.
    # Also check the stored operational farm ID to catch renamed projects.
    names = {project.nome for project in projects}
    farm_ids = {
        project.id_farmbox if project.id_farmbox is not None else project.pk
        for project in projects
    }
    if not names:
        return False
    collection = conect_mongo_db()[0]
    try:
        return collection.find_one({
            "farmApplicacoes": True,
            "$or": [
                {"plantations.plantation.farm_name": {"$in": sorted(names)}},
                {"plantations.plantation.farm.id": {"$in": sorted(farm_ids)}},
            ],
        }, {"_id": 1}) is not None
    finally:
        collection.database.client.close()


def ensure_no_project_applications(projects):
    projects = list(projects)
    if not projects:
        return
    try:
        has_applications = _has_applications(projects)
    except Exception:
        logger.exception("Não foi possível verificar APs vinculadas ao projeto durante a exclusão.")
        raise ProtectedError("Não foi possível verificar se existem aplicações neste projeto.", projects) from None
    if has_applications:
        raise ProtectedError("Exclua primeiro as aplicações do FarmApplicacoes vinculadas ao projeto.", projects)


def delete_project_sequence(collector, field, sub_objs, using):
    """Django on_delete: protect an operational project, cascade empty counters."""
    projects = {sequence.projeto_id: sequence.projeto for sequence in sub_objs}
    try:
        ensure_no_project_applications(projects.values())
    except ProtectedError as exc:
        # Admin deletion preview must show the protected counter, not a 500.
        raise ProtectedError(str(exc.args[0]), sub_objs) from None
    models.CASCADE(collector, field, sub_objs, using)
