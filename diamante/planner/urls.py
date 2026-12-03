from django.urls import path
from . import views

app_name = "planner"
urlpatterns = [
    path("options/", views.options, name="options"),
    path("mapa-base/", views.map_base, name="mapa-base"),
    path("plantios/", views.plantios, name="plantios"),
    path("criar-plantios/", views.create, name="criar-plantios"),
    path("dividir-talhao/", views.preview_split, name="dividir-talhao"),
    path("confirmar-divisao/", views.confirm_split, name="confirmar-divisao"),
    path("plantios/<int:pk>/geometria/", views.geometry, name="geometria"),
]
