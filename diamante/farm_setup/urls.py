from django.urls import path
from . import views

urlpatterns = [
    path("catalog/", views.catalog, name="farm-setup-catalog"),
    path("projects/<int:project_id>/plots/", views.plots, name="farm-setup-plots"),
    path("import-kml/", views.import_kml, name="farm-setup-import-kml"),
    path("preview/", views.preview, name="farm-setup-preview"),
    path("confirm/", views.confirm, name="farm-setup-confirm"),
    path("history/", views.history, name="farm-setup-history"),
    path("config/<str:kind>/<int:pk>/", views.config, name="farm-setup-config"),
]
