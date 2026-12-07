from django.urls import path
from . import management

urlpatterns = [
    path("project-catalog/", management.project_catalog),
    path("users/<str:uid>/permissions/", management.user_permissions),
    path("projects/", management.projects),
    path("projects/<int:project_id>/applications/", management.applications),
]
