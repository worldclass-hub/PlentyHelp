from django.urls import path
from . import views

app_name = 'small_business_toolkit'

urlpatterns = [
    # ============================================================
    # TOOLKIT HOME
    # ============================================================
    path('', views.toolkit_home, name='home'),

    # ============================================================
    # INVOICES
    # ============================================================
    path('invoices/', views.invoice_list, name='invoice_list'),
    path('invoices/new/', views.invoice_create, name='invoice_create'),
    path('invoices/<int:invoice_id>/', views.invoice_view, name='invoice_view'),
    path('invoices/<int:invoice_id>/delete/', views.invoice_delete, name='invoice_delete'),
    path('invoices/<int:invoice_id>/status/', views.invoice_update_status, name='invoice_update_status'),

    # ============================================================
    # DOCUMENT STUDIO
    # ============================================================
    path('studio/', views.studio_home, name='studio_home'),
    path('studio/list/', views.studio_list, name='studio_list'),
    path('studio/capture/', views.studio_capture, name='studio_capture'),
    path('studio/create/', views.studio_create, name='studio_create'),
    path('studio/editor/<int:document_id>/', views.studio_editor, name='studio_editor'),
    path('studio/editor/<int:document_id>/save/', views.studio_save, name='studio_save'),
    path('studio/editor/<int:document_id>/update-base/', views.studio_update_base_image, name='studio_update_base_image'),
    path('studio/editor/<int:document_id>/revert-base/', views.studio_revert_base_image, name='studio_revert_base_image'),
    path('studio/editor/<int:document_id>/delete/', views.studio_delete, name='studio_delete'),
    path('studio/editor/<int:document_id>/rename/', views.studio_rename, name='studio_rename'),

    # ============================================================
    # SAVED SIGNATURES
    # ============================================================
    path('studio/signatures/list/', views.signature_list, name='signature_list'),
    path('studio/signatures/save/', views.signature_save, name='signature_save'),
    path('studio/signatures/import/', views.signature_import, name='signature_import'),
    path('studio/signatures/<int:signature_id>/delete/', views.signature_delete, name='signature_delete'),
    path('studio/signatures/<int:signature_id>/rename/', views.signature_rename, name='signature_rename'),
    path('studio/signatures/<int:signature_id>/export/', views.signature_export, name='signature_export'),
]