from django.db import models


class ExtractionLog(models.Model):
    """Log of every extraction request (for rate limiting + analytics)"""
    session_id = models.CharField(max_length=100, db_index=True)
    url = models.URLField(max_length=500)
    title = models.CharField(max_length=300, blank=True, null=True)
    platform = models.CharField(max_length=50, blank=True, null=True)
    format_type = models.CharField(max_length=10, blank=True, null=True)
    quality = models.CharField(max_length=20, blank=True, null=True)
    status = models.CharField(
        max_length=20,
        choices=[
            ('PENDING', 'Pending'),
            ('SUCCESS', 'Success'),
            ('FAILED', 'Failed'),
        ],
        default='PENDING'
    )
    error_message = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Extraction Log'
        verbose_name_plural = 'Extraction Logs'

    def __str__(self):
        return f"{self.platform} - {self.title or self.url[:50]} - {self.status}"

    @classmethod
    def get_today_count(cls, session_id):
        """Count of extractions by this session today"""
        from django.utils import timezone
        from datetime import timedelta
        cutoff = timezone.now() - timedelta(hours=24)
        return cls.objects.filter(
            session_id=session_id,
            created_at__gte=cutoff
        ).count()