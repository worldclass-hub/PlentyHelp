import csv
import json
import os
from django.core.management.base import BaseCommand
from django.db import transaction
from exams.models import Subject, Exam, Question, ExamCategory

class Command(BaseCommand):
    help = 'Manually add past questions from CSV or JSON file (supports Objective & Theory)'

    def add_arguments(self, parser):
        parser.add_argument('--file', type=str, help='Path to CSV or JSON file')
        parser.add_argument('--subject', type=str, help='Subject name (e.g., English Language)')
        parser.add_argument('--year', type=int, help='Year of exam (e.g., 2025)')
        parser.add_argument('--type', type=str, default='BECE', help='Exam type: BECE, JAMB, WAEC')
        parser.add_argument('--all', action='store_true', help='Import all CSV files in the data/bce/ folder')

    def handle(self, *args, **kwargs):
        file_path = kwargs.get('file')
        subject_name = kwargs.get('subject')
        year = kwargs.get('year')
        exam_type = kwargs.get('type').upper()
        import_all = kwargs.get('all')

        if import_all:
            self.import_all_files()
            return

        if not file_path or not subject_name:
            self.stdout.write(self.style.ERROR('❌ Please provide --file and --subject'))
            self.stdout.write('Example: python manage.py add_past_questions --file data/bce/English_Language_2025.csv --subject "English Language" --year 2025 --type BECE')
            return

        self.import_single_file(file_path, subject_name, year, exam_type)

    def import_single_file(self, file_path, subject_name, year, exam_type):
        """Import a single CSV file"""
        self.stdout.write(f'📥 Importing: {file_path}')
        
        # Get or create subject
        subject, created = Subject.objects.get_or_create(
            name=subject_name.title(),
            category=exam_type
        )
        if created:
            self.stdout.write(self.style.SUCCESS(f'✅ Created subject: {subject_name} ({exam_type})'))

        # Get or create exam
        exam_title = f"{exam_type} {subject_name} Past Questions {year}" if year else f"{exam_type} {subject_name} Past Questions"
        exam, created = Exam.objects.get_or_create(
            title=exam_title,
            category=exam_type,
            subject=subject,
            defaults={
                'duration_minutes': 45,
                'is_active': True,
                'instructions': f"{exam_type} past questions for {subject_name} - {year if year else 'All Years'}"
            }
        )

        # Delete existing questions for this subject/year if year provided
        if year:
            deleted = Question.objects.filter(exam=exam, year=str(year)).delete()
            self.stdout.write(f'🗑️ Deleted {deleted[0]} existing questions for {subject_name} ({year})')

        # Import questions
        count = 0
        theory_count = 0
        if file_path.endswith('.csv'):
            count, theory_count = self.import_csv(file_path, exam, year)
        elif file_path.endswith('.json'):
            count, theory_count = self.import_json(file_path, exam, year)
        else:
            self.stdout.write(self.style.ERROR('❌ Unsupported file format. Use CSV or JSON.'))
            return

        exam.total_questions = Question.objects.filter(exam=exam).count()
        exam.save()

        self.stdout.write(self.style.SUCCESS(
            f'✅ Imported {count} questions ({theory_count} theory) for {subject_name} {year or "all years"} ({exam_type})'
        ))

    def import_all_files(self):
        """Import all CSV files from the data/bce/ folder"""
        data_dir = os.path.join(os.getcwd(), 'data', 'bce')
        if not os.path.exists(data_dir):
            self.stdout.write(self.style.ERROR('❌ No "data/bce/" folder found. Create one and add CSV files.'))
            return

        csv_files = [f for f in os.listdir(data_dir) if f.endswith('.csv')]
        if not csv_files:
            self.stdout.write(self.style.WARNING('⚠️ No CSV files found in data/bce/ folder.'))
            return

        self.stdout.write(f'📥 Found {len(csv_files)} CSV files to import...')
        
        for csv_file in csv_files:
            file_path = os.path.join(data_dir, csv_file)
            # Extract subject and year from filename: English_Language_2025.csv
            parts = csv_file.replace('.csv', '').split('_')
            if len(parts) >= 3:
                subject_name = ' '.join(parts[:-1])
                year = int(parts[-1]) if parts[-1].isdigit() else None
                
                self.stdout.write(f'\n📂 Processing: {subject_name} - {year}')
                self.import_single_file(file_path, subject_name, year, 'BECE')

    def import_csv(self, file_path, exam, year):
        """Import questions from CSV file (supports both Objective and Theory)"""
        count = 0
        theory_count = 0
        
        with open(file_path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            
            # Check if file has the new format with question_type column
            has_question_type = 'question_type' in reader.fieldnames if reader.fieldnames else False
            
            for row in reader:
                # Skip empty rows
                if not row.get('text'):
                    continue
                
                question_type = row.get('question_type', 'OBJECTIVE').upper() if has_question_type else 'OBJECTIVE'
                
                if question_type == 'OBJECTIVE':
                    # Objective question
                    Question.objects.create(
                        exam=exam,
                        question_number=count + 1,
                        text=row.get('text', 'No question'),
                        question_type='OBJECTIVE',
                        option_a=row.get('option_a', ''),
                        option_b=row.get('option_b', ''),
                        option_c=row.get('option_c', ''),
                        option_d=row.get('option_d', ''),
                        correct_answer=row.get('correct_answer', 'A').upper(),
                        marks=int(row.get('marks', 1)),
                        year=str(year or row.get('year', '')),
                    )
                else:
                    # Theory question
                    theory_count += 1
                    Question.objects.create(
                        exam=exam,
                        question_number=count + 1,
                        text=row.get('text', 'No question'),
                        question_type='THEORY',
                        option_a='',
                        option_b='',
                        option_c='',
                        option_d='',
                        correct_answer='',
                        marks=int(row.get('marks', 10)),
                        year=str(year or row.get('year', '')),
                        theory_answer=row.get('theory_answer', ''),
                    )
                
                count += 1
        
        return count, theory_count

    def import_json(self, file_path, exam, year):
        """Import questions from JSON file (supports both Objective and Theory)"""
        count = 0
        theory_count = 0
        
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            questions = data.get('questions', data if isinstance(data, list) else [])
            
            for q_data in questions:
                question_type = q_data.get('question_type', 'OBJECTIVE').upper()
                
                if question_type == 'OBJECTIVE':
                    Question.objects.create(
                        exam=exam,
                        question_number=count + 1,
                        text=q_data.get('question', q_data.get('text', 'No question')),
                        question_type='OBJECTIVE',
                        option_a=q_data.get('option_a', q_data.get('a', '')),
                        option_b=q_data.get('option_b', q_data.get('b', '')),
                        option_c=q_data.get('option_c', q_data.get('c', '')),
                        option_d=q_data.get('option_d', q_data.get('d', '')),
                        correct_answer=q_data.get('correct_answer', q_data.get('answer', 'A')).upper(),
                        marks=int(q_data.get('marks', 1)),
                        year=str(year or q_data.get('year', '')),
                    )
                else:
                    theory_count += 1
                    Question.objects.create(
                        exam=exam,
                        question_number=count + 1,
                        text=q_data.get('question', q_data.get('text', 'No question')),
                        question_type='THEORY',
                        option_a='',
                        option_b='',
                        option_c='',
                        option_d='',
                        correct_answer='',
                        marks=int(q_data.get('marks', 10)),
                        year=str(year or q_data.get('year', '')),
                        theory_answer=q_data.get('theory_answer', ''),
                    )
                
                count += 1
        
        return count, theory_count