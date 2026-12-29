from django.urls import path
from . import views

app_name = "planner"
urlpatterns = [
    path("import-kml/", views.import_kml, name="import-kml"),
    path("options/", views.options, name="options"),
    path("mapa-base/", views.map_base, name="mapa-base"),
    path("mapa-base/sobreposicoes/", views.base_overlaps, name="base-sobreposicoes"),
    path("mapa-base/<int:pk>/geometria/", views.base_geometry_detail, name="base-geometria"),
    path("plantios/", views.plantios, name="plantios"),
    path("criar-plantios/", views.create, name="criar-plantios"),
    path("dividir-talhao/", views.preview_split, name="dividir-talhao"),
    path("confirmar-divisao/", views.confirm_split, name="confirmar-divisao"),
    path("plantios/<int:pk>/geometria/", views.geometry, name="geometria"),
]
