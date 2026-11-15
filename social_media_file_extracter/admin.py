from django.contrib import admin
from .models import ExtractionLog


@admin.register(ExtractionLog)
class ExtractionLogAdmin(admin.ModelAdmin):
    list_display = ['platform', 'title_short', 'format_type', 'status', 'created_at']
    list_filter = ['status', 'platform', 'created_at']
    search_fields = ['url', 'title', 'session_id']
    readonly_fields = ['session_id', 'url', 'title', 'platform', 'format_type', 'quality', 'status', 'error_message', 'created_at']
    ordering = ['-created_at']

    def title_short(self, obj):
        return (obj.title or obj.url)[:60]
    title_short.short_description = 'Title'