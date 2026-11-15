from django.core.management.base import BaseCommand
from exams.models import Subject, Exam, ExamCategory

class Command(BaseCommand):
    help = 'Seed BECE subjects and exams (without dummy questions)'

    def handle(self, *args, **kwargs):
        self.stdout.write(self.style.SUCCESS('🌱 Starting to seed BECE subjects and exams...'))
        
        # Create subjects
        self.seed_subjects()
        
        # Create exams for each subject (without questions)
        self.create_exams()
        
        self.stdout.write(self.style.SUCCESS('✅ All BECE subjects and exams seeded successfully!'))

    def seed_subjects(self):
        """Create subjects for BECE only"""
        subjects_data = {
            'BECE': [
                'English Language', 'Mathematics', 'Basic Science', 'Basic Technology',
                'Social Studies', 'Civic Education', 'Christian Religious Studies',
                'Islamic Religious Studies', 'Yoruba', 'Igbo', 'Hausa',
                'French Language', 'Information Technology', 'Computer Studies',
                'Agricultural Science', 'Home Economics', 'Fine Arts', 'Creative Arts',
                'Music', 'Physical Education', 'Business Studies', 'Introductory Technology'
            ]
        }
        
        created_count = 0
        for category, subjects in subjects_data.items():
            for subject_name in subjects:
                subject, created = Subject.objects.get_or_create(
                    name=subject_name,
                    category=category
                )
                if created:
                    created_count += 1
                    self.stdout.write(f'  ✅ Created: {subject_name} ({category})')
        
        self.stdout.write(self.style.SUCCESS(f'📚 Created {created_count} new subjects'))

    def create_exams(self):
        """Create exam shells for each subject (without questions)"""
        subjects = Subject.objects.filter(category='BECE')
        
        created_count = 0
        for subject in subjects:
            for year in ['2022', '2023', '2024', '2025', '2026']:
                exam_title = f"BECE {subject.name} Past Questions {year}"
                
                exam, created = Exam.objects.get_or_create(
                    title=exam_title,
                    category='BECE',
                    subject=subject,
                    defaults={
                        'duration_minutes': 45,
                        'is_active': True,
                        'instructions': f"BECE past questions for {subject.name} - {year}"
                    }
                )
                if created:
                    created_count += 1
                    self.stdout.write(f'  ✅ Created: {exam_title}')
        
        self.stdout.write(self.style.SUCCESS(f'📚 Created {created_count} exam shells'))