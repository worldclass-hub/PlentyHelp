from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.http import JsonResponse
from django.utils import timezone
from django.urls import reverse
from django.db.models import Count, Q
from exams.models import Exam, Question, StudentAttempt, Subject, ExamCategory
import json
import random
import uuid
from datetime import timedelta, datetime


# ============================================================
# HELPER: Get or create session ID
# ============================================================
def get_session_id(request):
    """Get or create a unique session ID for anonymous users"""
    if 'exam_session_id' not in request.session:
        request.session['exam_session_id'] = str(uuid.uuid4())
    return request.session['exam_session_id']


# ============================================================
# AVAILABLE EXAMS (ANONYMOUS)
# ============================================================
def available_exams(request):
    """Show all available exams for anonymous users"""
    exams = Exam.objects.filter(is_active=True)
    session_id = get_session_id(request)
    
    completed_exam_ids = StudentAttempt.objects.filter(
        session_id=session_id,
        status='COMPLETED'
    ).values_list('exam_id', flat=True)
    
    available = exams.exclude(id__in=completed_exam_ids)
    
    normal_exams = available.filter(category__iexact='NORMAL')
    bece_exams = available.filter(category='BECE')
    
    context = {
        'normal_exams': normal_exams,
        'bece_exams': bece_exams,
        'completed_count': StudentAttempt.objects.filter(
            session_id=session_id,
            status='COMPLETED'
        ).count(),
    }
    return render(request, 'student_portal/available_exams.html', context)


def my_results(request):
    """View all results for anonymous session - auto-deletes expired"""
    session_id = get_session_id(request)
    attempts = StudentAttempt.objects.filter(
        session_id=session_id,
        status='COMPLETED'
    ).order_by('-submitted_at')
    
    expired_count = 0
    valid_attempts = []
    
    for attempt in attempts:
        if attempt.is_result_expired():
            attempt.delete()
            expired_count += 1
        else:
            valid_attempts.append(attempt)
    
    for attempt in valid_attempts:
        if attempt.total_questions > 0:
            attempt.percentage = (attempt.score / attempt.total_questions) * 100
        else:
            attempt.percentage = 0
        
        if attempt.question_ids and len(attempt.question_ids) > 0:
            questions = Question.objects.filter(id__in=attempt.question_ids)
            
            if attempt.subject_mapping:
                subject_names = list(attempt.subject_mapping.keys())
            else:
                subject_names = list(set([q.exam.subject.name for q in questions if q.exam and q.exam.subject]))
            
            all_years = list(set([str(q.year) for q in questions if q.year]))
            
            if attempt.exam_types:
                all_types = attempt.exam_types
            else:
                all_types = list(set([q.question_type for q in questions if q.question_type]))
            
            if subject_names:
                display_subject = ", ".join(subject_names)
                display_title = f"{display_subject} BECE Exam"
                first_question = questions.first()
                display_year = first_question.year if first_question and first_question.year else '2026'
                display_type = 'BOTH' if len(all_types) > 1 else (all_types[0] if all_types else 'OBJECTIVE')
                display_years = ", ".join(sorted(all_years)) if all_years else display_year
            else:
                display_subject = attempt.exam.subject.name if attempt.exam.subject else 'General'
                display_title = attempt.exam.title
                display_year = attempt.exam.year if hasattr(attempt.exam, 'year') and attempt.exam.year else '2026'
                display_type = 'OBJECTIVE'
                display_years = display_year
        else:
            display_subject = attempt.exam.subject.name if attempt.exam.subject else 'General'
            display_title = attempt.exam.title
            display_year = attempt.exam.year if hasattr(attempt.exam, 'year') and attempt.exam.year else '2026'
            display_type = 'OBJECTIVE'
            display_years = display_year
        
        attempt.display_subject = display_subject
        attempt.display_title = display_title
        attempt.display_year = display_year
        attempt.display_years = display_years
        attempt.display_type = display_type
    
    context = {
        'attempts': valid_attempts,
        'expired_count': expired_count,
    }
    return render(request, 'student_portal/my_results.html', context)


def delete_result(request, attempt_id):
    """Delete a student's exam attempt/result"""
    if request.method != 'POST':
        messages.error(request, 'Invalid request method.')
        return redirect('student_portal:my_results')
    
    session_id = get_session_id(request)
    attempt = get_object_or_404(StudentAttempt, id=attempt_id, session_id=session_id)
    
    exam_title = attempt.display_title if hasattr(attempt, 'display_title') else attempt.exam.title
    attempt.delete()
    
    messages.success(request, f'✅ "{exam_title}" has been deleted successfully.')
    return redirect('student_portal:my_results')


def view_result(request, attempt_id):
    """View a specific result - auto-deletes if expired"""
    session_id = get_session_id(request)
    attempt = get_object_or_404(StudentAttempt, id=attempt_id, session_id=session_id)
    
    if attempt.is_result_expired():
        messages.warning(request, '⏰ This result has expired and has been deleted.')
        attempt.delete()
        return redirect('student_portal:my_results')
    
    if not attempt.result_viewed_at:
        attempt.result_viewed_at = timezone.now()
        attempt.save()
    
    if attempt.status != 'COMPLETED':
        messages.warning(request, 'This exam is not yet completed.')
        return redirect('student_portal:my_results')
    
    question_ids = []
    
    if attempt.question_ids and len(attempt.question_ids) > 0:
        question_ids = attempt.question_ids
    else:
        for q_id in attempt.answers.keys():
            try:
                question_ids.append(int(q_id))
            except (ValueError, TypeError):
                pass
    
    if question_ids:
        questions = Question.objects.filter(id__in=question_ids).order_by('question_number')
    else:
        questions = attempt.exam.questions.all().order_by('question_number')
    
    if not questions.exists():
        questions = attempt.exam.questions.all().order_by('question_number')
    
    if attempt.subject_mapping:
        all_subjects = list(attempt.subject_mapping.keys())
    else:
        all_subjects = []
        for question in questions:
            if question.exam and question.exam.subject:
                subject_name = question.exam.subject.name
                if subject_name not in all_subjects:
                    all_subjects.append(subject_name)
    
    all_years = []
    all_types = []
    for question in questions:
        if question.year:
            year_str = str(question.year)
            if year_str not in all_years:
                all_years.append(year_str)
        if question.question_type:
            type_str = question.question_type
            if type_str not in all_types:
                all_types.append(type_str)
    
    display_subject = None
    display_title = None
    display_year = None
    display_type = None
    display_years = None
    display_types = None
    
    if all_subjects:
        display_subject = ", ".join(all_subjects)
        display_title = f"{display_subject} BECE Exam"
        first_question = questions.first()
        if first_question:
            display_year = first_question.year if first_question.year else '2026'
            if len(all_types) > 1:
                display_type = 'BOTH'
            else:
                display_type = all_types[0] if all_types else 'OBJECTIVE'
            display_types = all_types
    else:
        first_question = questions.first()
        if first_question and first_question.exam and first_question.exam.subject:
            display_subject = first_question.exam.subject.name
            display_title = f"{display_subject} BECE Exam"
            display_year = first_question.year if first_question.year else '2026'
            if len(all_types) > 1:
                display_type = 'BOTH'
            else:
                display_type = all_types[0] if all_types else 'OBJECTIVE'
            display_types = all_types
        else:
            display_subject = attempt.exam.subject.name if attempt.exam.subject else 'General'
            display_title = attempt.exam.title
            display_year = attempt.exam.year if hasattr(attempt.exam, 'year') and attempt.exam.year else '2026'
            display_type = 'OBJECTIVE'
            display_types = ['OBJECTIVE']
    
    if all_years:
        display_years = ", ".join(sorted(all_years))
    else:
        display_years = display_year
    
    subject_stats = {}
    total_correct = 0
    total_questions = questions.count()
    
    question_subject_map = {}
    if attempt.subject_mapping:
        for subject_name, q_ids in attempt.subject_mapping.items():
            for q_id in q_ids:
                question_subject_map[q_id] = subject_name
    
    for question in questions:
        if question.id in question_subject_map:
            subject_name = question_subject_map[question.id]
        elif question.exam and question.exam.subject:
            subject_name = question.exam.subject.name
        else:
            subject_name = 'General'
        
        if subject_name not in subject_stats:
            subject_stats[subject_name] = {
                'correct': 0,
                'total': 0,
                'wrong': 0,
                'questions': []
            }
        
        user_answer = attempt.answers.get(str(question.id))
        
        if question.question_type == 'OBJECTIVE':
            is_correct = user_answer == question.correct_answer
            if is_correct:
                total_correct += 1
                subject_stats[subject_name]['correct'] += 1
            else:
                subject_stats[subject_name]['wrong'] += 1
        else:
            is_correct = False
            subject_stats[subject_name]['wrong'] += 1
        
        subject_stats[subject_name]['total'] += 1
        subject_stats[subject_name]['questions'].append({
            'question': question,
            'user_answer': user_answer,
            'is_correct': is_correct,
        })
    
    overall_percentage = round((total_correct / total_questions) * 100, 2) if total_questions > 0 else 0
    
    for subject, stats in subject_stats.items():
        stats['percentage'] = round((stats['correct'] / stats['total']) * 100, 2) if stats['total'] > 0 else 0
    
    correct_count = sum(1 for q in questions if attempt.answers.get(str(q.id)) == q.correct_answer)
    wrong_count = total_questions - correct_count
    
    remaining_time = None
    if attempt.result_viewed_at:
        expiry_time = attempt.result_viewed_at + timedelta(minutes=30)
        remaining = expiry_time - timezone.now()
        if remaining.total_seconds() > 0:
            minutes = int(remaining.total_seconds() // 60)
            seconds = int(remaining.total_seconds() % 60)
            remaining_time = f"{minutes}m {seconds}s"
        else:
            remaining_time = "Expired"
    
    context = {
        'attempt': attempt,
        'exam': attempt.exam,
        'score': attempt.score,
        'total': attempt.total_questions,
        'percentage': overall_percentage,
        'answers': attempt.answers,
        'questions': questions,
        'subject_stats': subject_stats,
        'total_correct': total_correct,
        'total_questions': total_questions,
        'correct_count': correct_count,
        'wrong_count': wrong_count,
        'display_subject': display_subject,
        'display_title': display_title,
        'display_year': display_year,
        'display_years': display_years,
        'display_type': display_type,
        'display_types': display_types,
        'remaining_time': remaining_time,
    }
    return render(request, 'student_portal/view_result.html', context)


# ============================================================
# BECE EXAM VIEWS
# ============================================================

def bece_dashboard(request):
    """Show BECE exam dashboard with subjects and exam type selection"""
    
    REQUIRED_SUBJECTS = [
        'Agricultural Science', 'Basic Science', 'Basic Technology',
        'Business Studies', 'Christian Religious Studies', 'Civic Education',
        'Cultural and Creative Arts', 'English Language', 'French',
        'Home Economics', 'Information and Communication Technology',
        'Islamic Studies', 'Mathematics', 'National Value Education',
        'Physical & Health Education', 'Yoruba Language'
    ]
    
    SUBJECT_MAPPING = {
        'CRS': 'Christian Religious Studies',
        'Christian Religious Study': 'Christian Religious Studies',
        'christian religious studies': 'Christian Religious Studies',
        'Cultural and Creative Art': 'Cultural and Creative Arts',
        'cultural and creative art': 'Cultural and Creative Arts',
        'Cultural And Creative Art': 'Cultural and Creative Arts',
        'cultural and creative arts': 'Cultural and Creative Arts',
    }
    
    for old_name, new_name in SUBJECT_MAPPING.items():
        old_subjects = Subject.objects.filter(category='BECE', name__iexact=old_name)
        if old_subjects.exists():
            correct_subject, created = Subject.objects.get_or_create(name=new_name, category='BECE')
            for old_subject in old_subjects:
                if old_subject.id != correct_subject.id:
                    exams_to_transfer = Exam.objects.filter(subject=old_subject)
                    for exam in exams_to_transfer:
                        exam.subject = correct_subject
                        exam.save()
                    old_subject.delete()
    
    for subject_name in REQUIRED_SUBJECTS:
        exists = Subject.objects.filter(category='BECE', name__iexact=subject_name).exists()
        if not exists:
            Subject.objects.create(name=subject_name, category='BECE')
    
    bece_subjects = Subject.objects.filter(category='BECE').order_by('name')
    
    for subject in bece_subjects:
        subject.question_count = Question.objects.filter(
            exam__subject=subject, exam__category='BECE'
        ).count()
    
    available_years = Question.objects.filter(
        exam__category='BECE', year__isnull=False
    ).values_list('year', flat=True).distinct().order_by('-year')
    
    available_years = list(available_years)
    has_bece_questions = Question.objects.filter(exam__category='BECE').exists()
    
    # ============================================================
    # ✅ Build availability map + question counts
    # ============================================================
    availability_map = {}
    question_counts = {}
    
    if has_bece_questions:
        all_q = Question.objects.filter(
            exam__category='BECE',
            year__isnull=False
        ).values(
            'exam__subject_id', 'year', 'question_type'
        ).annotate(count=Count('id'))
        
        for row in all_q:
            subject_id = row['exam__subject_id']
            year_str = str(row['year'])
            qtype = row['question_type']
            count = row['count']
            
            # Availability flags
            availability_map[f"{subject_id}|{year_str}|{qtype}"] = True
            availability_map[f"{subject_id}|{year_str}"] = True
            availability_map[f"{subject_id}"] = True
            
            # ✅ Real counts
            question_counts[f"{subject_id}|{year_str}|{qtype}"] = count
    
    context = {
        'subjects': bece_subjects,
        'has_exams': Exam.objects.filter(category='BECE', is_active=True).exists(),
        'subject_count': bece_subjects.count(),
        'available_years': available_years,
        'has_years': len(available_years) > 0,
        'has_questions': has_bece_questions,
        'required_subjects': REQUIRED_SUBJECTS,
        'availability_map_json': json.dumps(availability_map),
        'question_counts_json': json.dumps(question_counts),
        'completed_count': StudentAttempt.objects.filter(
            session_id=get_session_id(request),
            status='COMPLETED'
        ).count(),
    }
    return render(request, 'student_portal/bece_dashboard.html', context)


def start_bece_exam(request):
    """Start a BECE exam with selected subjects, years, and exam types"""
    if request.method != 'POST':
        return redirect('student_portal:bece_dashboard')
    
    selected_subject_ids = request.POST.getlist('subjects')
    selected_years = request.POST.getlist('years')
    exam_types = request.POST.getlist('exam_type')
    
    if not selected_subject_ids:
        messages.error(request, 'Please select at least one subject.')
        return redirect('student_portal:bece_dashboard')
    
    if not selected_years:
        messages.error(request, 'Please select at least one year.')
        return redirect('student_portal:bece_dashboard')
    
    if not exam_types:
        messages.error(request, 'Please select at least one exam type (Objective or Theory).')
        return redirect('student_portal:bece_dashboard')
    
    selected_years = [str(year) for year in selected_years]
    
    request.session['bece_subjects'] = selected_subject_ids
    request.session['bece_years'] = selected_years
    request.session['bece_exam_types'] = exam_types
    
    return redirect('student_portal:take_bece_exam')


def take_bece_exam(request):
    """Take a BECE exam - creates attempt and redirects to session"""
    subject_ids = request.session.get('bece_subjects', [])
    years = request.session.get('bece_years', [])
    exam_types = request.session.get('bece_exam_types', ['OBJECTIVE'])
    
    if not subject_ids:
        messages.error(request, 'Please select subjects first.')
        return redirect('student_portal:bece_dashboard')
    
    subjects = Subject.objects.filter(id__in=subject_ids, category='BECE')
    
    all_questions = []
    question_subject_map = {}
    position = 0
    subject_questions_map = {}
    
    objective_count = 0
    theory_count = 0
    
    for subject in subjects:
        exams = Exam.objects.filter(category='BECE', subject=subject, is_active=True)
        subject_questions = []
        
        for exam in exams:
            questions = exam.questions.filter(question_type__in=exam_types)
            
            if years:
                str_years = [str(y) for y in years]
                questions = questions.filter(year__in=str_years)
            
            questions = list(questions.order_by('question_number'))
            
            for q in questions:
                all_questions.append(q)
                subject_questions.append(q.id)
                question_subject_map[str(position)] = subject.name
                position += 1
                
                if q.question_type == 'OBJECTIVE':
                    objective_count += 1
                elif q.question_type == 'THEORY':
                    theory_count += 1
        
        if subject_questions:
            subject_questions_map[subject.name] = subject_questions
    
    if not all_questions:
        types_str = ", ".join(exam_types)
        messages.error(request, f'No {types_str} questions found for your selected subjects and years.')
        return redirect('student_portal:bece_dashboard')
    
    temp_exam = Exam.objects.filter(category='BECE', is_active=True).first()
    if not temp_exam:
        messages.error(request, 'No BECE exam found.')
        return redirect('student_portal:bece_dashboard')
    
    question_ids_list = [q.id for q in all_questions]
    num_subjects = len(subject_questions_map)
    
    # ============================================================
    # ✅ ACCURATE TIME CALCULATION
    # 1 min per objective, 5 min per theory, min 30, max 300
    # ============================================================
    duration_minutes = (objective_count * 1) + (theory_count * 5)
    
    if duration_minutes < 30:
        duration_minutes = 30
    if duration_minutes > 300:
        duration_minutes = 300
    
    print(f"⏱️ Time calc: {objective_count} obj + {theory_count} theory = {duration_minutes} min")
    
    session_id = get_session_id(request)
    attempt = StudentAttempt.objects.create(
        session_id=session_id,
        student_name=request.session.get('student_name', ''),
        exam=temp_exam,
        total_questions=len(all_questions),
        answers={},
        question_ids=question_ids_list,
        subject_mapping=subject_questions_map,
        exam_types=exam_types,
        status='IN_PROGRESS'
    )
    
    request.session['bece_attempt_id'] = attempt.id
    request.session['bece_question_ids'] = [q.id for q in all_questions]
    request.session['bece_question_subject'] = question_subject_map
    request.session['bece_total_questions'] = len(all_questions)
    request.session['bece_exam_types'] = exam_types
    request.session['bece_subject_questions'] = subject_questions_map
    request.session['bece_duration_minutes'] = duration_minutes
    request.session['bece_num_subjects'] = num_subjects
    request.session['bece_years'] = years
    request.session['bece_objective_count'] = objective_count
    request.session['bece_theory_count'] = theory_count
    request.session['bece_started_at'] = timezone.now().isoformat()
    
    return redirect('student_portal:take_bece_exam_session', attempt_id=attempt.id)


def take_bece_exam_session(request, attempt_id):
    """Take BECE exam - handles both OBJECTIVE and THEORY with subject tabs"""
    attempt = get_object_or_404(StudentAttempt, id=attempt_id, session_id=get_session_id(request))
    
    question_ids = request.session.get('bece_question_ids', [])
    question_subject_map = request.session.get('bece_question_subject', {})
    subject_questions_map = request.session.get('bece_subject_questions', {})
    total_questions = len(question_ids)
    exam_types = request.session.get('bece_exam_types', ['OBJECTIVE'])
    
    duration_minutes = request.session.get('bece_duration_minutes', 45)
    num_subjects = request.session.get('bece_num_subjects', 1)
    
    # ✅ Calculate remaining time from start time
    remaining_seconds = duration_minutes * 60
    started_at_iso = request.session.get('bece_started_at')
    if started_at_iso:
        try:
            started_at = datetime.fromisoformat(started_at_iso)
            if timezone.is_naive(started_at):
                started_at = timezone.make_aware(started_at)
            elapsed = (timezone.now() - started_at).total_seconds()
            remaining_seconds = max(0, (duration_minutes * 60) - elapsed)
        except (ValueError, TypeError):
            pass
    
    subject_names = list(subject_questions_map.keys())
    current_subject = request.GET.get('subject', subject_names[0] if subject_names else None)
    
    if current_subject not in subject_questions_map and subject_names:
        current_subject = subject_names[0]
    
    if current_subject and current_subject in subject_questions_map:
        subject_question_ids = subject_questions_map[current_subject]
    else:
        subject_question_ids = question_ids
        current_subject = 'All Subjects'
    
    current_position = int(request.GET.get('q', 0))
    total_subject_questions = len(subject_question_ids)
    
    if current_position >= total_subject_questions:
        return redirect('student_portal:finish_bece_exam', attempt_id=attempt.id)
    
    question = get_object_or_404(Question, id=subject_question_ids[current_position])
    selected_answer = attempt.answers.get(str(question.id), None)
    
    question_type = question.question_type
    
    question_text_before = question.text
    question_text_after = ''
    
    if question.question_type == 'THEORY' and '---DIAGRAM---' in question.text:
        parts = question.text.split('---DIAGRAM---')
        question_text_before = parts[0].strip()
        question_text_after = parts[1].strip() if len(parts) > 1 else ''
    
    subject_tabs = []
    for subject, q_ids in subject_questions_map.items():
        answered = sum(1 for q_id in q_ids if str(q_id) in attempt.answers)
        total = len(q_ids)
        subject_tabs.append({
            'name': subject,
            'total': total,
            'answered': answered,
            'unanswered': total - answered,
            'is_active': subject == current_subject,
        })
    
    options = []
    if question.question_type == 'OBJECTIVE':
        options = [
            {'label': 'A', 'text': question.option_a},
            {'label': 'B', 'text': question.option_b},
            {'label': 'C', 'text': question.option_c},
            {'label': 'D', 'text': question.option_d},
        ]
    
    question_data = []
    for idx, q_id in enumerate(subject_question_ids):
        answered = str(q_id) in attempt.answers
        q = Question.objects.get(id=q_id)
        question_data.append({
            'position': idx,
            'number': idx + 1,
            'answered': answered,
            'question_id': q_id,
            'type': q.question_type,
        })
    
    answered_count = sum(1 for q_id in subject_question_ids if str(q_id) in attempt.answers)
    progress = round((answered_count / total_subject_questions) * 100, 1) if total_subject_questions > 0 else 0
    
    years = request.session.get('bece_years', [])
    display_years = ", ".join(years) if years else "2026"
    type_display = " + ".join(exam_types) if len(exam_types) > 1 else exam_types[0]
    
    context = {
        'attempt': attempt,
        'question': question,
        'options': options,
        'current_position': current_position,
        'total_questions': total_subject_questions,
        'current_subject': current_subject,
        'subject_tabs': subject_tabs,
        'question_data': question_data,
        'selected_answer': selected_answer,
        'is_last': current_position == total_subject_questions - 1,
        'progress': progress,
        'answers_count': answered_count,
        'duration_minutes': duration_minutes,
        'remaining_seconds_total': int(remaining_seconds),
        'exam_types': exam_types,
        'type_display': type_display,
        'question_type': question_type,
        'question_text_before': question_text_before,
        'question_text_after': question_text_after,
        'num_subjects': num_subjects,
        'display_years': display_years,
        'selected_years': years,
    }
    return render(request, 'student_portal/take_bece_exam.html', context)


def save_bece_answer(request, attempt_id):
    """Save BECE answer via AJAX"""
    if request.method != 'POST':
        return JsonResponse({'error': 'Invalid request'}, status=400)
    
    session_id = get_session_id(request)
    attempt = get_object_or_404(StudentAttempt, id=attempt_id, session_id=session_id)
    question_id = request.POST.get('question_id')
    answer = request.POST.get('answer')
    theory_answer = request.POST.get('theory_answer')
    
    if question_id:
        if answer is not None:
            attempt.answers[question_id] = answer
        elif theory_answer is not None:
            attempt.answers[question_id] = theory_answer
        attempt.save()
        return JsonResponse({'success': True})
    
    return JsonResponse({'error': 'Missing data'}, status=400)


def save_bece_theory(request, attempt_id):
    """Save BECE theory answer via AJAX"""
    if request.method != 'POST':
        return JsonResponse({'error': 'Invalid request'}, status=400)
    
    session_id = get_session_id(request)
    attempt = get_object_or_404(StudentAttempt, id=attempt_id, session_id=session_id)
    question_id = request.POST.get('question_id')
    theory_answer = request.POST.get('theory_answer', '')
    
    if question_id:
        attempt.answers[question_id] = theory_answer
        attempt.save()
        return JsonResponse({'success': True})
    
    return JsonResponse({'error': 'Missing data'}, status=400)


def get_bece_progress(request, attempt_id):
    """Get BECE progress via AJAX"""
    session_id = get_session_id(request)
    attempt = get_object_or_404(StudentAttempt, id=attempt_id, session_id=session_id)
    return JsonResponse({
        'answered': len(attempt.answers),
        'total': attempt.total_questions,
        'unanswered': attempt.total_questions - len(attempt.answers)
    })


def submit_bece_answer(request, attempt_id):
    """Submit BECE answer and go to next question"""
    if request.method != 'POST':
        return JsonResponse({'error': 'Invalid request'}, status=400)
    
    session_id = get_session_id(request)
    attempt = get_object_or_404(StudentAttempt, id=attempt_id, session_id=session_id)
    question_id = request.POST.get('question_id')
    answer = request.POST.get('answer')
    theory_answer = request.POST.get('theory_answer')
    current_position = int(request.POST.get('current_position', 0))
    finish_flag = request.POST.get('finish', 'false')
    current_subject = request.POST.get('current_subject', '')
    
    if question_id:
        if answer is not None:
            attempt.answers[question_id] = answer
        elif theory_answer is not None:
            attempt.answers[question_id] = theory_answer
        attempt.save()
    
    if finish_flag == 'true':
        return redirect('student_portal:finish_bece_exam', attempt_id=attempt.id)
    
    next_position = current_position + 1
    subject_questions_map = request.session.get('bece_subject_questions', {})
    subject_question_ids = subject_questions_map.get(current_subject, [])
    total_subject_questions = len(subject_question_ids)
    
    if next_position >= total_subject_questions:
        subject_names = list(subject_questions_map.keys())
        current_index = subject_names.index(current_subject) if current_subject in subject_names else -1
        
        if current_index < len(subject_names) - 1:
            next_subject = subject_names[current_index + 1]
            return redirect(f"{reverse('student_portal:take_bece_exam_session', args=[attempt.id])}?subject={next_subject}&q=0")
        else:
            return redirect('student_portal:finish_bece_exam', attempt_id=attempt.id)
    
    return redirect(f"{reverse('student_portal:take_bece_exam_session', args=[attempt.id])}?subject={current_subject}&q={next_position}")


def submit_bece_theory(request, attempt_id):
    """Submit BECE theory exam (all questions at once)"""
    if request.method != 'POST':
        return JsonResponse({'error': 'Invalid request'}, status=400)
    
    session_id = get_session_id(request)
    attempt = get_object_or_404(StudentAttempt, id=attempt_id, session_id=session_id)
    finish_flag = request.POST.get('finish', 'false')
    
    for key, value in request.POST.items():
        if key.startswith('theory_answer_'):
            question_id = key.replace('theory_answer_', '')
            if value and value.strip():
                attempt.answers[question_id] = value.strip()
    
    attempt.save()
    
    if finish_flag == 'true':
        return redirect('student_portal:finish_bece_exam', attempt_id=attempt.id)
    
    return redirect('student_portal:take_bece_exam_session', attempt_id=attempt.id)


def finish_bece_exam(request, attempt_id):
    """Finish BECE exam"""
    session_id = get_session_id(request)
    attempt = get_object_or_404(StudentAttempt, id=attempt_id, session_id=session_id)
    
    if attempt.status == 'COMPLETED':
        return redirect('student_portal:view_result', attempt_id=attempt.id)
    
    question_ids = attempt.question_ids or request.session.get('bece_question_ids', [])
    
    score = 0
    total_questions = len(question_ids)
    
    for question_id in question_ids:
        selected_answer = attempt.answers.get(str(question_id))
        if selected_answer:
            try:
                question = Question.objects.get(id=int(question_id))
                if question.question_type == 'OBJECTIVE':
                    if selected_answer == question.correct_answer:
                        score += question.marks
            except Question.DoesNotExist:
                pass
    
    attempt.score = score
    attempt.total_questions = total_questions
    attempt.status = 'COMPLETED'
    attempt.submitted_at = timezone.now()
    attempt.save()
    
    for key in ['bece_attempt_id', 'bece_question_ids', 'bece_question_subject',
                'bece_total_questions', 'bece_subjects', 'bece_years',
                'bece_exam_types', 'bece_subject_questions', 'bece_duration_minutes',
                'bece_num_subjects', 'bece_objective_count', 'bece_theory_count',
                'bece_started_at']:
        request.session.pop(key, None)
    
    messages.success(request, f'✅ BECE completed! You scored {score}/{total_questions}')
    return redirect('student_portal:view_result', attempt_id=attempt.id)


def quit_bece_exam(request, attempt_id):
    """Quit BECE exam - marks as COMPLETED"""
    session_id = get_session_id(request)
    attempt = get_object_or_404(StudentAttempt, id=attempt_id, session_id=session_id)
    
    if attempt.status == 'COMPLETED':
        return redirect('student_portal:view_result', attempt_id=attempt.id)
    
    total_answered = len(attempt.answers)
    question_ids = attempt.question_ids or request.session.get('bece_question_ids', [])
    
    score = 0
    for question_id in question_ids:
        selected_answer = attempt.answers.get(str(question_id))
        if selected_answer:
            try:
                question = Question.objects.get(id=int(question_id))
                if question.question_type == 'OBJECTIVE':
                    if selected_answer == question.correct_answer:
                        score += question.marks
            except Question.DoesNotExist:
                pass
    
    attempt.score = score
    attempt.total_questions = len(question_ids)
    attempt.status = 'COMPLETED'
    attempt.submitted_at = timezone.now()
    attempt.save()
    
    for key in ['bece_attempt_id', 'bece_question_ids', 'bece_question_subject',
                'bece_total_questions', 'bece_subjects', 'bece_years',
                'bece_exam_types', 'bece_subject_questions', 'bece_duration_minutes',
                'bece_num_subjects', 'bece_objective_count', 'bece_theory_count',
                'bece_started_at']:
        request.session.pop(key, None)
    
    messages.info(request, f'BECE quit. You answered {total_answered}/{len(question_ids)} questions.')
    return redirect('student_portal:view_result', attempt_id=attempt.id)


# ============================================================
# MARK AS ABANDONED (via beacon)
# ============================================================
def mark_abandoned(request, attempt_id):
    """Mark exam attempt as abandoned (called via beacon when user leaves)"""
    if request.method != 'POST':
        return JsonResponse({'error': 'Invalid request'}, status=400)
    
    try:
        session_id = get_session_id(request)
        attempt = StudentAttempt.objects.get(id=attempt_id, session_id=session_id)
        
        if attempt.status == 'IN_PROGRESS':
            attempt.status = 'ABANDONED'
            attempt.submitted_at = timezone.now()
            attempt.save()
            return JsonResponse({'success': True, 'status': 'ABANDONED'})
        
        return JsonResponse({'success': True, 'status': attempt.status})
    except StudentAttempt.DoesNotExist:
        return JsonResponse({'error': 'Attempt not found'}, status=404)


# ============================================================
# CLEANUP VIEWS
# ============================================================

def cleanup_expired_results(request):
    """Delete all expired results for this session"""
    session_id = get_session_id(request)
    expired = StudentAttempt.objects.filter(session_id=session_id, status='COMPLETED')
    
    count = 0
    for attempt in expired:
        if attempt.is_result_expired():
            attempt.delete()
            count += 1
    
    if count > 0:
        messages.info(request, f'🗑️ {count} expired results have been cleaned up.')
    else:
        messages.info(request, 'ℹ️ No expired results found.')
    
    return redirect('student_portal:my_results')


def cleanup_stale_attempts(request):
    """Delete stale IN_PROGRESS and ABANDONED attempts"""
    stale_cutoff = timezone.now() - timedelta(hours=1)
    
    stale_in_progress = StudentAttempt.objects.filter(
        status='IN_PROGRESS', started_at__lt=stale_cutoff
    )
    stale_in_progress.update(status='ABANDONED', submitted_at=timezone.now())
    
    abandoned_cutoff = timezone.now() - timedelta(hours=24)
    old_abandoned = StudentAttempt.objects.filter(
        status='ABANDONED', started_at__lt=abandoned_cutoff
    )
    count = old_abandoned.count()
    old_abandoned.delete()
    
    if count > 0:
        messages.info(request, f'🗑️ {count} stale attempts have been cleaned up.')
    else:
        messages.info(request, 'ℹ️ No stale attempts found.')
    
    return redirect('student_portal:my_results')


# ============================================================
# SCHOOL EXAM VIEWS (NORMAL)
# ============================================================

def school_exams_dashboard(request):
    school_exams = Exam.objects.filter(
        category__iexact='NORMAL', is_active=True
    ).order_by('class_level', 'term')
    
    session_id = get_session_id(request)
    completed_exam_ids = StudentAttempt.objects.filter(
        session_id=session_id, status='COMPLETED'
    ).values_list('exam_id', flat=True)
    
    available_exams = school_exams.exclude(id__in=completed_exam_ids)
    
    grouped_exams = {}
    for exam in available_exams:
        level = exam.class_level or 'General'
        if level not in grouped_exams:
            grouped_exams[level] = []
        grouped_exams[level].append(exam)
    
    context = {
        'grouped_exams': grouped_exams,
        'total_exams': available_exams.count(),
    }
    return render(request, 'student_portal/school_exams_dashboard.html', context)


def start_school_exam(request, exam_id):
    exam = get_object_or_404(Exam, id=exam_id, is_active=True)
    session_id = get_session_id(request)
    
    existing_attempt = StudentAttempt.objects.filter(
        session_id=session_id, exam=exam, status='IN_PROGRESS'
    ).first()
    
    if existing_attempt:
        attempt = existing_attempt
    else:
        completed = StudentAttempt.objects.filter(
            session_id=session_id, exam=exam, status='COMPLETED'
        ).exists()
        
        if completed:
            messages.warning(request, 'You have already completed this exam.')
            return redirect('student_portal:school_exams_dashboard')
        
        attempt = StudentAttempt.objects.create(
            session_id=session_id,
            exam=exam,
            total_questions=exam.questions.count(),
            answers={},
            status='IN_PROGRESS'
        )
    
    return redirect('student_portal:take_exam', attempt_id=attempt.id)


def take_exam(request, attempt_id):
    session_id = get_session_id(request)
    attempt = get_object_or_404(StudentAttempt, id=attempt_id, session_id=session_id)
    exam = attempt.exam
    questions = exam.questions.all().order_by('question_number')
    
    total_questions = questions.count()
    current_position = int(request.GET.get('q', 0))
    
    if current_position >= total_questions:
        return redirect('student_portal:finish_exam', attempt_id=attempt.id)
    
    question = questions[current_position]
    selected_answer = attempt.answers.get(str(question.id), None)
    
    options = [
        {'label': 'A', 'text': question.option_a},
        {'label': 'B', 'text': question.option_b},
        {'label': 'C', 'text': question.option_c},
        {'label': 'D', 'text': question.option_d},
    ]
    
    questions_data = []
    for idx, q in enumerate(questions):
        answered = str(q.id) in attempt.answers
        questions_data.append({
            'position': idx,
            'number': idx + 1,
            'answered': answered,
            'question_id': q.id,
        })
    
    context = {
        'attempt': attempt,
        'exam': exam,
        'question': question,
        'options': options,
        'current_position': current_position,
        'total_questions': total_questions,
        'questions_data': questions_data,
        'selected_answer': selected_answer,
        'is_last': current_position == total_questions - 1,
        'progress': round(((current_position + 1) / total_questions) * 100, 1) if total_questions > 0 else 0,
        'answers_count': len(attempt.answers),
        'duration_minutes': exam.duration_minutes,
        'answers': json.dumps(attempt.answers),
    }
    return render(request, 'student_portal/take_exam.html', context)


def save_answer(request, attempt_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'Invalid request'}, status=400)
    
    session_id = get_session_id(request)
    attempt = get_object_or_404(StudentAttempt, id=attempt_id, session_id=session_id)
    question_id = request.POST.get('question_id')
    answer = request.POST.get('answer')
    
    if question_id and answer:
        attempt.answers[question_id] = answer
        attempt.save()
        return JsonResponse({'success': True})
    
    return JsonResponse({'error': 'Missing data'}, status=400)


def get_progress(request, attempt_id):
    session_id = get_session_id(request)
    attempt = get_object_or_404(StudentAttempt, id=attempt_id, session_id=session_id)
    return JsonResponse({
        'answered': len(attempt.answers),
        'total': attempt.total_questions,
        'unanswered': attempt.total_questions - len(attempt.answers)
    })


def submit_exam(request, attempt_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'Invalid request'}, status=400)
    
    session_id = get_session_id(request)
    attempt = get_object_or_404(StudentAttempt, id=attempt_id, session_id=session_id)
    question_id = request.POST.get('question_id')
    answer = request.POST.get('answer')
    current_position = int(request.POST.get('current_position', 0))
    finish_flag = request.POST.get('finish', 'false')
    
    if question_id and answer:
        attempt.answers[question_id] = answer
        attempt.save()
    
    if finish_flag == 'true':
        return redirect('student_portal:finish_exam', attempt_id=attempt.id)
    
    next_position = current_position + 1
    total_questions = attempt.total_questions
    
    if next_position >= total_questions:
        return redirect('student_portal:finish_exam', attempt_id=attempt.id)
    
    return redirect(f"{reverse('student_portal:take_exam', args=[attempt.id])}?q={next_position}")


def finish_exam(request, attempt_id):
    session_id = get_session_id(request)
    attempt = get_object_or_404(StudentAttempt, id=attempt_id, session_id=session_id)
    
    if request.method == 'POST':
        question_id = request.POST.get('question_id')
        answer = request.POST.get('answer')
        
        if question_id and answer:
            attempt.answers[question_id] = answer
            attempt.save()
    
    if attempt.status == 'COMPLETED':
        return redirect('student_portal:view_result', attempt_id=attempt.id)
    
    score = 0
    total_questions = attempt.total_questions
    
    for question_id, selected_answer in attempt.answers.items():
        try:
            question = Question.objects.get(id=int(question_id))
            if question.correct_answer == selected_answer:
                score += question.marks
        except Question.DoesNotExist:
            pass
    
    attempt.score = score
    attempt.status = 'COMPLETED'
    attempt.submitted_at = timezone.now()
    attempt.save()
    
    messages.success(request, f'✅ Exam completed! You scored {score}/{total_questions}')
    return redirect('student_portal:view_result', attempt_id=attempt.id)


def quit_exam(request, attempt_id):
    session_id = get_session_id(request)
    attempt = get_object_or_404(StudentAttempt, id=attempt_id, session_id=session_id)
    
    if attempt.status == 'COMPLETED':
        return redirect('student_portal:view_result', attempt_id=attempt.id)
    
    score = 0
    total_answered = len(attempt.answers)
    total_questions = attempt.total_questions
    
    for question_id, selected_answer in attempt.answers.items():
        try:
            question = Question.objects.get(id=int(question_id))
            if question.correct_answer == selected_answer:
                score += question.marks
        except Question.DoesNotExist:
            pass
    
    attempt.score = score
    attempt.status = 'COMPLETED'
    attempt.submitted_at = timezone.now()
    attempt.save()
    
    messages.info(request, f'Exam quit. You answered {total_answered}/{total_questions} questions.')
    return redirect('student_portal:view_result', attempt_id=attempt.id)