from django.contrib import admin
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from .models import Subject, Exam, Question, StudentAttempt


class QuestionInline(admin.TabularInline):
    model = Question
    extra = 5
    fields = ['question_number', 'text', 'option_a', 'option_b', 'option_c', 'option_d', 'correct_answer', 'marks']


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ['name', 'category']
    list_filter = ['category']
    search_fields = ['name']


@admin.register(Exam)
class ExamAdmin(admin.ModelAdmin):
    list_display = ['title', 'category', 'subject', 'duration_minutes', 'total_questions', 'is_active', 'created_at']
    list_filter = ['category', 'subject', 'is_active', 'class_level', 'term']
    search_fields = ['title', 'created_by__username']
    inlines = [QuestionInline]
    
    fieldsets = (
        ('Basic Info', {
            'fields': ('title', 'category', 'subject', 'duration_minutes', 'instructions')
        }),
        ('Normal School Only', {
            'fields': ('class_level', 'term', 'session', 'created_by'),
            'classes': ('collapse',),
        }),
        ('Status', {
            'fields': ('is_active',)
        }),
    )


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ['question_number', 'exam', 'text_preview', 'correct_answer', 'marks']
    list_filter = ['exam__category']
    search_fields = ['text', 'exam__title']
    
    def text_preview(self, obj):
        return obj.text[:50] + '...' if len(obj.text) > 50 else obj.text
    text_preview.short_description = 'Question Text'


@admin.register(StudentAttempt)
class StudentAttemptAdmin(admin.ModelAdmin):
    list_display = [
        'session_id',
        'student_name',
        'display_subjects_taken',
        'display_exam_types',
        'score', 
        'total_questions', 
        'percentage_display',
        'status', 
        'submitted_at',
        'is_result_expired_display'
    ]
    list_filter = ['status', 'exam__category']  # ✅ ABANDONED now shows in filter
    search_fields = ['session_id', 'student_name', 'exam__title']
    readonly_fields = ['started_at', 'submitted_at', 'result_viewed_at']
    
    # Add bulk actions
    actions = ['delete_all_in_progress', 'delete_all_abandoned', 'delete_expired']
    
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.select_related('exam', 'exam__subject')
    
    def delete_all_in_progress(self, request, queryset):
        count = StudentAttempt.objects.filter(status='IN_PROGRESS').count()
        StudentAttempt.objects.filter(status='IN_PROGRESS').delete()
        self.message_user(request, f'🗑️ Deleted {count} IN_PROGRESS attempts.')
    delete_all_in_progress.short_description = '🗑️ Delete ALL In-Progress attempts'
    
    def delete_all_abandoned(self, request, queryset):
        count = StudentAttempt.objects.filter(status='ABANDONED').count()
        StudentAttempt.objects.filter(status='ABANDONED').delete()
        self.message_user(request, f'🗑️ Deleted {count} ABANDONED attempts.')
    delete_all_abandoned.short_description = '🗑️ Delete ALL Abandoned attempts'
    
    def delete_expired(self, request, queryset):
        count = 0
        for attempt in StudentAttempt.objects.filter(status='COMPLETED'):
            if attempt.is_result_expired():
                attempt.delete()
                count += 1
        self.message_user(request, f'🗑️ Deleted {count} expired results.')
    delete_expired.short_description = '🗑️ Delete expired results'
    
    def display_subjects_taken(self, obj):
        try:
            if obj.subject_mapping:
                subjects = list(obj.subject_mapping.keys())
                if subjects:
                    badges = []
                    for subject in subjects:
                        badges.append(
                            f'<span style="background: #2d3a4f; color: #5eead4; padding: 2px 10px; border-radius: 12px; font-size: 11px; margin: 2px 2px 2px 0; display: inline-block; border: 1px solid rgba(94,234,212,0.2);">{subject}</span>'
                        )
                    return mark_safe(''.join(badges))
            
            if obj.question_ids and len(obj.question_ids) > 0:
                question_ids = obj.question_ids[:100] if len(obj.question_ids) > 100 else obj.question_ids
                questions = Question.objects.filter(id__in=question_ids)
                subjects = list(set([q.exam.subject.name for q in questions if q.exam and q.exam.subject]))
                
                if subjects:
                    badges = []
                    for subject in subjects:
                        badges.append(
                            f'<span style="background: #2d3a4f; color: #5eead4; padding: 2px 10px; border-radius: 12px; font-size: 11px; margin: 2px 2px 2px 0; display: inline-block; border: 1px solid rgba(94,234,212,0.2);">{subject}</span>'
                        )
                    return mark_safe(''.join(badges))
            
            if obj.exam and obj.exam.subject:
                return mark_safe(
                    f'<span style="background: #2d3a4f; color: #5eead4; padding: 2px 10px; border-radius: 12px; font-size: 11px; border: 1px solid rgba(94,234,212,0.2);">{obj.exam.subject.name}</span>'
                )
            
            return '-'
        except Exception:
            return obj.exam.title if obj.exam else '-'
    display_subjects_taken.short_description = '📚 Subjects Taken'
    
    def display_exam_types(self, obj):
        try:
            if obj.exam_types:
                types = []
                for t in obj.exam_types:
                    if t == 'THEORY':
                        types.append('<span style="color: #fbbf24; background: rgba(251,191,36,0.15); padding: 2px 8px; border-radius: 10px; font-size: 10px; border: 1px solid rgba(251,191,36,0.2);">📝 Theory</span>')
                    else:
                        types.append('<span style="color: #c084fc; background: rgba(168,85,247,0.15); padding: 2px 8px; border-radius: 10px; font-size: 10px; border: 1px solid rgba(168,85,247,0.2);">🎯 Objective</span>')
                return mark_safe(' '.join(types))
            
            if obj.question_ids and len(obj.question_ids) > 0:
                question_ids = obj.question_ids[:100] if len(obj.question_ids) > 100 else obj.question_ids
                questions = Question.objects.filter(id__in=question_ids)
                types = list(set([q.question_type for q in questions if q.question_type]))
                
                if types:
                    type_badges = []
                    for t in types:
                        if t == 'THEORY':
                            type_badges.append('<span style="color: #fbbf24; background: rgba(251,191,36,0.15); padding: 2px 8px; border-radius: 10px; font-size: 10px; border: 1px solid rgba(251,191,36,0.2);">📝 Theory</span>')
                        else:
                            type_badges.append('<span style="color: #c084fc; background: rgba(168,85,247,0.15); padding: 2px 8px; border-radius: 10px; font-size: 10px; border: 1px solid rgba(168,85,247,0.2);">🎯 Objective</span>')
                    return mark_safe(' '.join(type_badges))
            
            return '-'
        except Exception:
            return '-'
    display_exam_types.short_description = '📋 Exam Types'
    
    def percentage_display(self, obj):
        if obj.total_questions and obj.total_questions > 0:
            pct = (obj.score / obj.total_questions) * 100
            if pct >= 70:
                color, bg, border, icon = '#34d399', 'rgba(52,211,153,0.1)', 'rgba(52,211,153,0.2)', '✅'
            elif pct >= 40:
                color, bg, border, icon = '#fbbf24', 'rgba(251,191,36,0.1)', 'rgba(251,191,36,0.2)', '📝'
            else:
                color, bg, border, icon = '#f87171', 'rgba(248,113,113,0.1)', 'rgba(248,113,113,0.2)', '❌'
            return mark_safe(
                f'<span style="color: {color}; background: {bg}; padding: 2px 10px; border-radius: 12px; font-weight: 600; border: 1px solid {border};">{icon} {pct:.1f}%</span>'
            )
        return mark_safe(
            '<span style="color: #94a3b8; background: rgba(255,255,255,0.05); padding: 2px 10px; border-radius: 12px; font-weight: 600;">- 0%</span>'
        )
    percentage_display.short_description = '📊 Percentage'
    
    def is_result_expired_display(self, obj):
        if obj.status == 'ABANDONED':
            return mark_safe('<span style="color: #f59e0b; font-weight: bold;">🚫 ABANDONED</span>')
        
        if obj.is_result_expired():
            return mark_safe('<span style="color: #ef4444; font-weight: bold;">⏰ EXPIRED</span>')
        elif obj.status == 'COMPLETED' and obj.result_viewed_at:
            from django.utils import timezone
            from datetime import timedelta
            expiry = obj.result_viewed_at + timedelta(minutes=30)
            remaining = expiry - timezone.now()
            minutes = int(remaining.total_seconds() // 60)
            seconds = int(remaining.total_seconds() % 60)
            return mark_safe(f'<span style="color: #34d399;">⏳ {minutes}m {seconds}s left</span>')
        return '-'
    is_result_expired_display.short_description = '⏰ Status'