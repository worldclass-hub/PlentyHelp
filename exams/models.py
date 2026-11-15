from django.db import models
from django.conf import settings
import uuid


class ExamCategory(models.TextChoices):
    BECE = 'BECE', 'BECE'
    NORMAL = 'NORMAL', 'Normal School'


class Subject(models.Model):
    name = models.CharField(max_length=100)
    category = models.CharField(max_length=10, choices=ExamCategory.choices)
    
    def __str__(self):
        return f"{self.name} ({self.category})"
    
    class Meta:
        unique_together = ['name', 'category']


class Exam(models.Model):
    title = models.CharField(max_length=200)
    category = models.CharField(max_length=10, choices=ExamCategory.choices)
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name='exams')
    duration_minutes = models.IntegerField(default=120)
    instructions = models.TextField(blank=True)
    total_questions = models.IntegerField(default=0)
    
    # For NORMAL category only
    class_level = models.CharField(max_length=10, blank=True, null=True)
    term = models.CharField(max_length=20, blank=True, null=True)
    session = models.CharField(max_length=20, blank=True, null=True)
    
    # Who created it (for NORMAL exams)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.CASCADE, 
        null=True, 
        blank=True,
        related_name='created_exams'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)
    
    def __str__(self):
        if self.category == ExamCategory.NORMAL:
            return f"{self.title} ({self.class_level} - {self.term} Term)"
        return f"{self.title} ({self.category})"
    
    def update_total_questions(self):
        self.total_questions = self.questions.count()
        self.save()


class Question(models.Model):
    QUESTION_TYPES = [
        ('OBJECTIVE', 'Objective'),
        ('THEORY', 'Theory'),
    ]
    
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name='questions')
    question_number = models.IntegerField(default=1)
    text = models.TextField()
    
    question_type = models.CharField(max_length=10, choices=QUESTION_TYPES, default='OBJECTIVE')
    
    image_svg = models.TextField(blank=True, null=True, help_text="SVG diagram for the question")
    
    option_a = models.CharField(max_length=500, blank=True, null=True)
    option_b = models.CharField(max_length=500, blank=True, null=True)
    option_c = models.CharField(max_length=500, blank=True, null=True)
    option_d = models.CharField(max_length=500, blank=True, null=True)
    
    CORRECT_CHOICES = [
        ('A', 'A'), ('B', 'B'), ('C', 'C'), ('D', 'D'),
    ]
    correct_answer = models.CharField(max_length=1, choices=CORRECT_CHOICES, blank=True, null=True)
    
    theory_answer = models.TextField(blank=True, null=True, help_text="Model answer for theory questions")
    marks = models.IntegerField(default=1, help_text="Marks allocated for this question")
    
    year = models.CharField(max_length=10, blank=True, null=True)
    
    def __str__(self):
        return f"Q{self.question_number} ({self.question_type}): {self.text[:50]}..."
    
    class Meta:
        ordering = ['question_number']
        unique_together = ['exam', 'question_number']


class StudentAttempt(models.Model):
    # ANONYMOUS - No user required
    session_id = models.CharField(max_length=100, db_index=True, default='', help_text="Unique session ID for anonymous users")
    student_name = models.CharField(max_length=100, blank=True, null=True, help_text="Optional student name")
    
    exam = models.ForeignKey(
        Exam, 
        on_delete=models.CASCADE,
        related_name='attempts'
    )
    score = models.IntegerField(default=0)
    total_questions = models.IntegerField(default=0)
    answers = models.JSONField(default=dict)
    question_ids = models.JSONField(default=list, blank=True)
    
    subject_mapping = models.JSONField(default=dict, blank=True)
    exam_types = models.JSONField(default=list, blank=True)
    
    started_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    
    result_viewed_at = models.DateTimeField(null=True, blank=True)
    
    # ✅ UPDATED: Added ABANDONED status
    STATUS_CHOICES = [
        ('IN_PROGRESS', 'In Progress'),
        ('COMPLETED', 'Completed'),
        ('TIMED_OUT', 'Timed Out'),
        ('ABANDONED', 'Abandoned'),  # ✅ NEW
    ]
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default='IN_PROGRESS')
    
    def __str__(self):
        return f"{self.session_id} - {self.exam.title} - {self.status}"
    
    def percentage(self):
        if self.total_questions == 0:
            return 0
        return round((self.score / self.total_questions) * 100, 2)
    
    def is_completed(self):
        return self.status == 'COMPLETED'
    
    def time_taken(self):
        if self.submitted_at and self.started_at:
            return self.submitted_at - self.started_at
        return None
    
    def get_subjects(self):
        if self.subject_mapping:
            return list(self.subject_mapping.keys())
        if self.question_ids:
            questions = Question.objects.filter(id__in=self.question_ids)
            return list(set([q.exam.subject.name for q in questions if q.exam and q.exam.subject]))
        return []
    
    def get_subjects_display(self):
        subjects = self.get_subjects()
        return ", ".join(subjects) if subjects else self.exam.subject.name if self.exam.subject else 'General'
    
    def is_result_expired(self):
        """Check if result has expired (30 minutes after viewing)"""
        if not self.result_viewed_at:
            return False
        from django.utils import timezone
        from datetime import timedelta
        expiry_time = self.result_viewed_at + timedelta(minutes=30)
        return timezone.now() > expiry_time
    
    def delete_if_expired(self):
        """Delete the attempt if it has expired"""
        if self.is_result_expired():
            self.delete()
            return True
        return False
    
    def mark_as_abandoned(self):
        """Mark this attempt as abandoned (user navigated away)"""
        if self.status == 'IN_PROGRESS':
            from django.utils import timezone
            self.status = 'ABANDONED'
            self.submitted_at = timezone.now()
            self.save()
            return True
        return False