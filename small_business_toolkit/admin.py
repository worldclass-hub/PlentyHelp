from django.contrib import admin
from django.utils.html import format_html
from .models import Invoice, InvoiceItem, Document


class InvoiceItemInline(admin.TabularInline):
    model = InvoiceItem
    extra = 1
    fields = ['description', 'quantity', 'unit_price', 'line_total']
    readonly_fields = ['line_total']


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ['invoice_number', 'customer_name', 'total', 'currency', 'status', 'created_at']
    list_filter = ['status', 'created_at', 'currency']
    search_fields = ['invoice_number', 'customer_name', 'business_name']
    readonly_fields = ['created_at', 'updated_at', 'subtotal', 'tax_amount', 'total']
    inlines = [InvoiceItemInline]
    ordering = ['-created_at']


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = [
        'title', 'doc_type', 'size_display', 'overlay_count_display',
        'has_sig_display', 'created_at', 'updated_at'
    ]
    list_filter = ['doc_type', 'is_archived', 'created_at']
    search_fields = ['title', 'session_id']
    readonly_fields = ['created_at', 'updated_at', 'size_bytes', 'base_image_preview']
    ordering = ['-updated_at']
    fieldsets = (
        ('Basic Info', {
            'fields': ('session_id', 'title', 'doc_type', 'notes')
        }),
        ('Content', {
            'fields': ('base_image_preview', 'editor_state', 'page_width', 'page_height'),
            'classes': ('collapse',),
        }),
        ('Storage', {
            'fields': ('size_bytes',),
        }),
        ('Signatures', {
            'fields': ('teacher_signature', 'principal_signature'),
            'classes': ('collapse',),
        }),
        ('Status', {
            'fields': ('is_archived', 'created_at', 'updated_at'),
        }),
    )

    def size_display(self, obj):
        if not obj.size_bytes:
            return '—'
        size = obj.size_bytes
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size < 1024:
                return f'{size:.1f} {unit}'
            size /= 1024
        return f'{size:.2f} TB'
    size_display.short_description = 'Size'

    def overlay_count_display(self, obj):
        return obj.overlay_count()
    overlay_count_display.short_description = 'Overlays'

    def has_sig_display(self, obj):
        parts = []
        if obj.has_teacher_signature(): parts.append('👨‍🏫')
        if obj.has_principal_signature(): parts.append('🏫')
        return ' '.join(parts) if parts else '—'
    has_sig_display.short_description = 'Signatures'

    def base_image_preview(self, obj):
        if obj.base_image:
            return format_html(
                '<img src="{}" style="max-width: 300px; border-radius: 8px; border: 1px solid #ddd;" />',
                obj.base_image
            )
        return '—'
    base_image_preview.short_description = 'Preview'