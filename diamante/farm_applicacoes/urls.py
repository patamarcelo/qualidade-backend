from django.urls import path
from . import management

urlpatterns = [
    path("projects/<int:project_id>/warehouses/", management.warehouses),
    path("projects/<int:project_id>/applications/<str:application_id>/catalog/<str:kind>/", management.application_catalog),
    path("projects/<int:project_id>/applications/<str:application_id>/actions/", management.application_action),
    path("projects/<int:project_id>/applications/<str:application_id>/map/", management.application_map),
    path("project-catalog/", management.project_catalog),
    path("users/<str:uid>/permissions/", management.user_permissions),
    path("projects/", management.projects),
    path("projects/<int:project_id>/applications/", management.applications),
]
