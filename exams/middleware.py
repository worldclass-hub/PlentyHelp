from django.utils.deprecation import MiddlewareMixin
from django.utils import timezone
from datetime import timedelta
from .models import StudentAttempt


class CleanupExpiredResultsMiddleware(MiddlewareMixin):
    """
    Auto-cleanup middleware:
    1. Delete expired COMPLETED results (30 min after viewing)
    2. Mark stale IN_PROGRESS as ABANDONED (older than 2 hours)
    3. Delete very old ABANDONED attempts (older than 24 hours)
    """
    
    def process_request(self, request):
        try:
            # 1. Delete expired COMPLETED results (30 min after viewing)
            expired = StudentAttempt.objects.filter(status='COMPLETED')[:50]
            for attempt in expired:
                if attempt.is_result_expired():
                    attempt.delete()
            
            # 2. Mark stale IN_PROGRESS as ABANDONED (older than 2 hours)
            stale_cutoff = timezone.now() - timedelta(hours=2)
            StudentAttempt.objects.filter(
                status='IN_PROGRESS',
                started_at__lt=stale_cutoff
            ).update(
                status='ABANDONED',
                submitted_at=timezone.now()
            )
            
            # 3. Delete very old ABANDONED attempts (older than 24 hours)
            abandoned_cutoff = timezone.now() - timedelta(hours=24)
            StudentAttempt.objects.filter(
                status='ABANDONED',
                started_at__lt=abandoned_cutoff
            ).delete()
            
        except Exception:
            # Silently fail to prevent breaking requests
            pass
        
        return None