from django.urls import path
from . import management, stock, receipts

urlpatterns = [
    path("receipts/count/", receipts.global_pending_count),
    path("receipts/xml/preview/", receipts.xml_preview),
    path("receipts/xml/import/", receipts.xml_import),
    path("receipts/<int:receipt_id>/reopen/", receipts.reopen),
    path("projects/<int:project_id>/receipts/count/", receipts.pending_count),
    path("receipts/admin/", receipts.admin_receipts),
    path("receipts/<int:receipt_id>/redirect/", receipts.redirect),
    path("projects/<int:project_id>/receipts/", receipts.project_receipts),
    path("projects/<int:project_id>/receipts/<int:receipt_id>/confirm/", receipts.confirm),
    path("catalog/products/", management.products_catalog),
    path("projects/<int:project_id>/warehouses/<int:warehouse_id>/stock/", stock.stock),
    path("projects/<int:project_id>/warehouses/<int:warehouse_id>/stock/movements/<int:movement_id>/reverse/", stock.reverse),
    path("projects/<int:project_id>/warehouses/<int:warehouse_id>/stock/movements/<int:movement_id>/edit/", stock.edit),
    path("projects/<int:project_id>/warehouses/<int:warehouse_id>/stock/activate/", stock.activate),
    path("projects/<int:project_id>/warehouses/<int:warehouse_id>/stock/recover/", stock.recover),
    path("projects/<int:project_id>/warehouses/<int:warehouse_id>/stock/catalog/", stock.catalog),
    path("projects/<int:project_id>/warehouses/", management.warehouses),
    path("projects/<int:project_id>/applications/<str:application_id>/catalog/<str:kind>/", management.application_catalog),
    path("projects/<int:project_id>/applications/<str:application_id>/actions/", management.application_action),
    path("projects/<int:project_id>/applications/<str:application_id>/map/", management.application_map),
    path("project-catalog/", management.project_catalog),
    path("users/<str:uid>/permissions/", management.user_permissions),
    path("projects/", management.projects),
    path("projects/<int:project_id>/applications/", management.applications),
]
