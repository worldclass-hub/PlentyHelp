from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse, HttpResponse, FileResponse
from django.views.decorators.http import require_POST, require_GET
from django.contrib import messages
from django.utils import timezone
from django.db import transaction
from django.db.models import Sum
from decimal import Decimal, InvalidOperation
import uuid
import json
import re
import logging

from .models import Invoice, InvoiceItem, Document, SavedSignature


logger = logging.getLogger(__name__)


# ============================================================
# CONFIG
# ============================================================
STORAGE_LIMIT_BYTES = 200 * 1024 * 1024  # 200 MB total
SIGNATURE_LIMIT_PER_SESSION = 50          # Max saved signatures per session
SIGNATURE_MAX_BYTES = 1 * 1024 * 1024     # 1 MB per signature max


# ============================================================
# HELPERS
# ============================================================
def get_session_id(request):
    if 'toolkit_session_id' not in request.session:
        request.session['toolkit_session_id'] = str(uuid.uuid4())
    return request.session['toolkit_session_id']


def _to_decimal(value, default='0'):
    try:
        return Decimal(str(value or default))
    except (InvalidOperation, ValueError):
        return Decimal(default)


def _format_bytes(num_bytes):
    if not num_bytes:
        return '0 B'
    for unit in ['B', 'KB', 'MB', 'GB']:
        if num_bytes < 1024:
            return f'{num_bytes:.1f} {unit}'
        num_bytes /= 1024
    return f'{num_bytes:.2f} TB'


def _decode_unicode_escapes(text):
    if not text:
        return text
    try:
        return re.sub(r'\\u([0-9a-fA-F]{4})', lambda m: chr(int(m.group(1), 16)), text)
    except Exception:
        return text


def _storage_context(session_id=None):
    result = Document.objects.filter(is_archived=False).aggregate(
        total=Sum('size_bytes')
    )
    used_bytes = result['total'] or 0

    limit_bytes = STORAGE_LIMIT_BYTES
    remaining_bytes = max(0, limit_bytes - used_bytes)
    percent = min(100, round((used_bytes / limit_bytes) * 100, 1)) if limit_bytes else 0

    if percent >= 85:
        level = 'danger'
        color = '#dc2626'
    elif percent >= 60:
        level = 'warning'
        color = '#d97706'
    else:
        level = 'ok'
        color = '#059669'

    return {
        'storage_used': used_bytes,
        'storage_used_display': _format_bytes(used_bytes),
        'storage_limit': limit_bytes,
        'storage_limit_display': _format_bytes(limit_bytes),
        'storage_remaining': remaining_bytes,
        'storage_remaining_display': _format_bytes(remaining_bytes),
        'storage_percent': percent,
        'storage_level': level,
        'storage_color': color,
        'storage_full': used_bytes >= limit_bytes,
    }


# ============================================================
# TOOLKIT HOME
# ============================================================
def toolkit_home(request):
    session_id = get_session_id(request)
    invoices = Invoice.objects.filter(session_id=session_id)[:5]
    total_invoices = Invoice.objects.filter(session_id=session_id).count()
    total_paid = Invoice.objects.filter(session_id=session_id, status='PAID').count()
    total_documents = Document.objects.filter(is_archived=False).count()

    context = {
        'recent_invoices': invoices,
        'total_invoices': total_invoices,
        'total_paid': total_paid,
        'total_documents': total_documents,
    }
    context.update(_storage_context(session_id))
    return render(request, 'small_business_toolkit/home.html', context)


# ============================================================
# INVOICE LIST
# ============================================================
def invoice_list(request):
    session_id = get_session_id(request)
    invoices = Invoice.objects.filter(session_id=session_id)
    context = {'invoices': invoices, 'total': invoices.count()}
    return render(request, 'small_business_toolkit/invoice_list.html', context)


# ============================================================
# CREATE INVOICE
# ============================================================
def invoice_create(request):
    session_id = get_session_id(request)

    if request.method == 'POST':
        try:
            with transaction.atomic():
                invoice = Invoice.objects.create(
                    session_id=session_id,
                    invoice_number=Invoice.generate_invoice_number(session_id),
                    business_name=request.POST.get('business_name', '').strip() or None,
                    business_address=request.POST.get('business_address', '').strip() or None,
                    business_phone=request.POST.get('business_phone', '').strip() or None,
                    business_email=request.POST.get('business_email', '').strip() or None,
                    customer_name=request.POST.get('customer_name', 'Walk-in Customer').strip(),
                    customer_address=request.POST.get('customer_address', '').strip() or None,
                    customer_phone=request.POST.get('customer_phone', '').strip() or None,
                    customer_email=request.POST.get('customer_email', '').strip() or None,
                    issue_date=request.POST.get('issue_date') or timezone.now().date(),
                    due_date=request.POST.get('due_date') or None,
                    currency=request.POST.get('currency', '₦'),
                    notes=request.POST.get('notes', '').strip() or None,
                    tax_rate=_to_decimal(request.POST.get('tax_rate', 0)),
                    discount_amount=_to_decimal(request.POST.get('discount_amount', 0)),
                )

                descriptions = request.POST.getlist('item_description')
                quantities = request.POST.getlist('item_quantity')
                prices = request.POST.getlist('item_price')

                for desc, qty, price in zip(descriptions, quantities, prices):
                    desc = (desc or '').strip()
                    if not desc:
                        continue
                    InvoiceItem.objects.create(
                        invoice=invoice,
                        description=desc,
                        quantity=_to_decimal(qty, '1'),
                        unit_price=_to_decimal(price, '0'),
                    )

                invoice.calculate_totals()
                invoice.save()

            messages.success(request, f'✅ Invoice {invoice.invoice_number} created!')
            return redirect('small_business_toolkit:invoice_view', invoice_id=invoice.id)

        except Exception as e:
            logger.exception('Invoice creation failed')
            messages.error(request, f'Error creating invoice: {str(e)[:100]}')
            return redirect('small_business_toolkit:invoice_create')

    context = {
        'next_number': Invoice.generate_invoice_number(session_id),
        'today': timezone.now().date().isoformat(),
    }
    return render(request, 'small_business_toolkit/invoice_create.html', context)


# ============================================================
# VIEW INVOICE
# ============================================================
def invoice_view(request, invoice_id):
    session_id = get_session_id(request)
    invoice = get_object_or_404(Invoice, id=invoice_id, session_id=session_id)
    items = invoice.items.all()
    context = {'invoice': invoice, 'items': items}
    return render(request, 'small_business_toolkit/invoice_view.html', context)


# ============================================================
# DELETE INVOICE
# ============================================================
@require_POST
def invoice_delete(request, invoice_id):
    session_id = get_session_id(request)
    invoice = get_object_or_404(Invoice, id=invoice_id, session_id=session_id)
    number = invoice.invoice_number
    invoice.delete()
    messages.success(request, f'🗑️ Invoice {number} deleted.')
    return redirect('small_business_toolkit:invoice_list')


# ============================================================
# UPDATE INVOICE STATUS
# ============================================================
@require_POST
def invoice_update_status(request, invoice_id):
    session_id = get_session_id(request)
    invoice = get_object_or_404(Invoice, id=invoice_id, session_id=session_id)
    new_status = request.POST.get('status', '')
    if new_status in dict(Invoice._meta.get_field('status').choices):
        invoice.status = new_status
        invoice.save()
        messages.success(request, f'✅ Status updated to {new_status}.')
    return redirect('small_business_toolkit:invoice_view', invoice_id=invoice.id)


# ============================================================
# DOCUMENT STUDIO — HOME
# ============================================================
def studio_home(request):
    session_id = get_session_id(request)
    recent = Document.objects.filter(is_archived=False)[:6]
    total = Document.objects.filter(is_archived=False).count()
    context = {'recent_documents': recent, 'total_documents': total}
    context.update(_storage_context(session_id))
    return render(request, 'small_business_toolkit/studio_home.html', context)


# ============================================================
# DOCUMENT STUDIO — LIST
# ============================================================
def studio_list(request):
    session_id = get_session_id(request)
    documents = Document.objects.filter(is_archived=False)
    context = {'documents': documents, 'total': documents.count()}
    context.update(_storage_context(session_id))
    return render(request, 'small_business_toolkit/studio_list.html', context)


# ============================================================
# DOCUMENT STUDIO — CAPTURE
# ============================================================
def studio_capture(request):
    session_id = get_session_id(request)
    context = {}
    context.update(_storage_context(session_id))
    return render(request, 'small_business_toolkit/studio_capture.html', context)


# ============================================================
# DOCUMENT STUDIO — CREATE
# ============================================================
@require_POST
def studio_create(request):
    session_id = get_session_id(request)

    used_bytes = Document.objects.filter(is_archived=False).aggregate(
        total=Sum('size_bytes')
    )['total'] or 0

    if used_bytes >= STORAGE_LIMIT_BYTES:
        return JsonResponse({
            'success': False,
            'error': 'Storage full! Please delete some documents first.',
            'storage_full': True,
        }, status=413)

    image_data = request.POST.get('image_data', '').strip()
    title = request.POST.get('title', '').strip() or 'Untitled Document'
    doc_type = request.POST.get('doc_type', 'GENERAL').strip()
    title = _decode_unicode_escapes(title)

    if not image_data:
        return JsonResponse({'success': False, 'error': 'No image data provided'}, status=400)
    if not image_data.startswith('data:image/'):
        return JsonResponse({'success': False, 'error': 'Invalid image format'}, status=400)
    if len(image_data) > 8 * 1024 * 1024:
        return JsonResponse({'success': False, 'error': 'Image too large (max 6MB)'}, status=400)

    estimated_bytes = int(len(image_data) * 0.75)
    if used_bytes + estimated_bytes > STORAGE_LIMIT_BYTES:
        return JsonResponse({
            'success': False,
            'error': 'Not enough storage. This file would exceed your limit.',
            'storage_full': True,
        }, status=413)

    valid_types = [t[0] for t in Document._meta.get_field('doc_type').choices]
    if doc_type not in valid_types:
        doc_type = 'GENERAL'

    doc = Document.objects.create(
        session_id=session_id,
        title=title[:200],
        base_image=image_data,
        original_base_image=image_data,
        doc_type=doc_type,
        editor_state={'overlays': []},
    )

    return JsonResponse({
        'success': True,
        'document_id': doc.id,
        'redirect_url': f'/toolkit/studio/editor/{doc.id}/',
    })


# ============================================================
# DOCUMENT STUDIO — EDITOR
# ============================================================
def studio_editor(request, document_id):
    session_id = get_session_id(request)
    doc = get_object_or_404(Document, id=document_id)

    state = doc.editor_state
    if not isinstance(state, dict):
        state = {'overlays': []}
    state.setdefault('overlays', [])
    if not isinstance(state['overlays'], list):
        state['overlays'] = []

    print(f"🔎 studio_editor: doc.id={doc.id} overlays={len(state['overlays'])}")

    context = {
        'document': doc,
        'document_id': doc.id,
        'editor_state': state,
    }
    return render(request, 'small_business_toolkit/studio_editor.html', context)


# ============================================================
# DOCUMENT STUDIO — SAVE
# ============================================================
@require_POST
def studio_save(request, document_id):
    session_id = get_session_id(request)
    doc = get_object_or_404(Document, id=document_id)

    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': 'Invalid JSON'}, status=400)

    if 'editor_state' in data:
        incoming = data['editor_state']
        if not isinstance(incoming, dict):
            incoming = {'overlays': []}
        incoming.setdefault('overlays', [])
        if not isinstance(incoming['overlays'], list):
            incoming['overlays'] = []
        doc.editor_state = incoming
        print(f"💾 studio_save: doc.id={doc.id} overlays={len(incoming['overlays'])}")

    if 'title' in data and data['title']:
        doc.title = _decode_unicode_escapes(str(data['title']))[:200]

    if 'notes' in data:
        doc.notes = data['notes']

    if 'teacher_signature' in data:
        doc.teacher_signature = data['teacher_signature'] or None
    if 'principal_signature' in data:
        doc.principal_signature = data['principal_signature'] or None

    doc.save()

    return JsonResponse({
        'success': True,
        'saved_at': doc.updated_at.isoformat(),
    })


# ============================================================
# DOCUMENT STUDIO — UPDATE BASE IMAGE
# ============================================================
@require_POST
def studio_update_base_image(request, document_id):
    session_id = get_session_id(request)
    doc = get_object_or_404(Document, id=document_id)

    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': 'Invalid JSON'}, status=400)

    new_image = (data.get('base_image') or '').strip()
    if not new_image:
        return JsonResponse({'success': False, 'error': 'No image data provided'}, status=400)
    if not new_image.startswith('data:image/'):
        return JsonResponse({'success': False, 'error': 'Invalid image format'}, status=400)
    if len(new_image) > 8 * 1024 * 1024:
        return JsonResponse({'success': False, 'error': 'Image too large'}, status=400)

    if not doc.original_base_image:
        doc.original_base_image = doc.base_image

    doc.base_image = new_image

    if 'canvas_width' in data:
        try:
            doc.page_width = int(data['canvas_width'])
        except (TypeError, ValueError):
            pass
    if 'canvas_height' in data:
        try:
            doc.page_height = int(data['canvas_height'])
        except (TypeError, ValueError):
            pass

    doc.save()

    print(f"🖼️  studio_update_base_image: doc.id={doc.id} bytes={len(new_image)}")
    return JsonResponse({'success': True, 'updated_at': doc.updated_at.isoformat()})


# ============================================================
# DOCUMENT STUDIO — REVERT TO ORIGINAL
# ============================================================
@require_POST
def studio_revert_base_image(request, document_id):
    session_id = get_session_id(request)
    doc = get_object_or_404(Document, id=document_id)

    if not doc.original_base_image:
        return JsonResponse({
            'success': False,
            'error': 'No original image available for this document'
        }, status=400)

    doc.base_image = doc.original_base_image
    doc.save()

    print(f"↩️  studio_revert_base_image: doc.id={doc.id}")
    return JsonResponse({
        'success': True,
        'base_image': doc.base_image,
        'updated_at': doc.updated_at.isoformat(),
    })


# ============================================================
# DOCUMENT STUDIO — DELETE
# ============================================================
@require_POST
def studio_delete(request, document_id):
    session_id = get_session_id(request)
    doc = get_object_or_404(Document, id=document_id)
    doc.delete()
    messages.success(request, '🗑️ Document deleted.')
    return redirect('small_business_toolkit:studio_list')


# ============================================================
# DOCUMENT STUDIO — RENAME
# ============================================================
@require_POST
def studio_rename(request, document_id):
    session_id = get_session_id(request)
    doc = get_object_or_404(Document, id=document_id)

    new_title = request.POST.get('title', '').strip()
    if new_title:
        doc.title = _decode_unicode_escapes(new_title)[:200]
        doc.save()
        messages.success(request, f'✅ Renamed to "{doc.title}"')
    else:
        messages.error(request, 'Title cannot be empty.')

    return redirect('small_business_toolkit:studio_list')


# ============================================================
# SAVED SIGNATURES — LIST
# ============================================================
@require_GET
def signature_list(request):
    session_id = get_session_id(request)
    sigs = SavedSignature.objects.filter(session_id=session_id)

    return JsonResponse({
        'success': True,
        'signatures': [
            {
                'id': s.id,
                'name': s.name,
                'method': s.method,
                'image_data': s.image_data,
                'text_content': s.text_content,
                'font_family': s.font_family,
                'font_size': s.font_size,
                'font_color': s.font_color,
                'created_at': s.created_at.isoformat(),
            }
            for s in sigs
        ],
    })


# ============================================================
# SAVED SIGNATURES — CREATE
# ============================================================
@require_POST
def signature_save(request):
    session_id = get_session_id(request)

    # Limit check
    existing = SavedSignature.objects.filter(session_id=session_id).count()
    if existing >= SIGNATURE_LIMIT_PER_SESSION:
        return JsonResponse({
            'success': False,
            'error': f'Signature library full (max {SIGNATURE_LIMIT_PER_SESSION}). Delete some first.'
        }, status=400)

    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': 'Invalid JSON'}, status=400)

    image_data = (data.get('image_data') or '').strip()
    if not image_data or not image_data.startswith('data:image/'):
        return JsonResponse({'success': False, 'error': 'Invalid signature image'}, status=400)

    if len(image_data) > SIGNATURE_MAX_BYTES:
        return JsonResponse({'success': False, 'error': 'Signature too large'}, status=400)

    name = (data.get('name') or 'My Signature').strip()[:100]
    method = data.get('method', 'draw')
    if method not in ['draw', 'type', 'upload']:
        method = 'draw'

    sig = SavedSignature.objects.create(
        session_id=session_id,
        name=name,
        method=method,
        image_data=image_data,
        text_content=(data.get('text_content') or '')[:200] or None,
        font_family=(data.get('font_family') or '')[:120] or None,
        font_size=int(data.get('font_size') or 72),
        font_color=(data.get('font_color') or '#000000')[:20],
    )

    print(f"💾 signature_save: id={sig.id} method={method} name={name!r}")

    return JsonResponse({
        'success': True,
        'signature': {
            'id': sig.id,
            'name': sig.name,
            'method': sig.method,
            'image_data': sig.image_data,
            'text_content': sig.text_content,
            'font_family': sig.font_family,
            'font_size': sig.font_size,
            'font_color': sig.font_color,
        },
    })


# ============================================================
# SAVED SIGNATURES — DELETE
# ============================================================
@require_POST
def signature_delete(request, signature_id):
    session_id = get_session_id(request)
    sig = get_object_or_404(SavedSignature, id=signature_id, session_id=session_id)
    sig.delete()
    print(f"🗑️  signature_delete: id={signature_id}")
    return JsonResponse({'success': True})


# ============================================================
# SAVED SIGNATURES — RENAME
# ============================================================
@require_POST
def signature_rename(request, signature_id):
    session_id = get_session_id(request)
    sig = get_object_or_404(SavedSignature, id=signature_id, session_id=session_id)

    try:
        data = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'success': False, 'error': 'Invalid JSON'}, status=400)

    new_name = (data.get('name') or '').strip()[:100]
    if not new_name:
        return JsonResponse({'success': False, 'error': 'Name cannot be empty'}, status=400)

    sig.name = new_name
    sig.save()
    print(f"✏️  signature_rename: id={signature_id} → {new_name!r}")
    return JsonResponse({'success': True, 'name': sig.name})


# ============================================================
# SAVED SIGNATURES — EXPORT (.phsig file)
# ============================================================
@require_GET
def signature_export(request, signature_id):
    """
    Export a saved signature as a portable .phsig JSON file.
    The file contains the image + all metadata so it can be
    imported on any other device.
    """
    session_id = get_session_id(request)
    sig = get_object_or_404(SavedSignature, id=signature_id, session_id=session_id)

    payload = {
        'format': 'plentyhelp-signature',
        'version': 1,
        'name': sig.name,
        'method': sig.method,
        'image_data': sig.image_data,
        'text_content': sig.text_content,
        'font_family': sig.font_family,
        'font_size': sig.font_size,
        'font_color': sig.font_color,
        'exported_at': timezone.now().isoformat(),
    }

    safe_name = re.sub(r'[^A-Za-z0-9_\-]+', '_', sig.name)[:60] or 'signature'
    filename = f"{safe_name}.phsig"

    response = HttpResponse(
        json.dumps(payload, indent=2),
        content_type='application/json'
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    print(f"📤 signature_export: id={signature_id} → {filename}")
    return response


# ============================================================
# SAVED SIGNATURES — IMPORT (.phsig file)
# ============================================================
@require_POST
def signature_import(request):
    """
    Import a .phsig file. Accepts either:
      - multipart/form-data with a 'file' field (a .phsig file), OR
      - JSON body with the .phsig contents already parsed.
    """
    session_id = get_session_id(request)

    # Limit check
    existing = SavedSignature.objects.filter(session_id=session_id).count()
    if existing >= SIGNATURE_LIMIT_PER_SESSION:
        return JsonResponse({
            'success': False,
            'error': f'Signature library full (max {SIGNATURE_LIMIT_PER_SESSION}).'
        }, status=400)

    # --- Parse the incoming payload ---
    payload = None

    if 'file' in request.FILES:
        f = request.FILES['file']
        if f.size > 2 * 1024 * 1024:
            return JsonResponse({'success': False, 'error': 'File too large (max 2MB)'}, status=400)
        try:
            payload = json.loads(f.read().decode('utf-8'))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({'success': False, 'error': 'Invalid .phsig file'}, status=400)
    else:
        try:
            payload = json.loads(request.body or '{}')
        except json.JSONDecodeError:
            return JsonResponse({'success': False, 'error': 'Invalid JSON'}, status=400)

    # --- Validate format ---
    if not isinstance(payload, dict) or payload.get('format') != 'plentyhelp-signature':
        return JsonResponse({'success': False, 'error': 'Not a valid PlentyHelp signature file'}, status=400)

    image_data = (payload.get('image_data') or '').strip()
    if not image_data.startswith('data:image/'):
        return JsonResponse({'success': False, 'error': 'Signature image missing or invalid'}, status=400)
    if len(image_data) > SIGNATURE_MAX_BYTES:
        return JsonResponse({'success': False, 'error': 'Signature too large'}, status=400)

    method = payload.get('method', 'draw')
    if method not in ['draw', 'type', 'upload']:
        method = 'draw'

    name = (payload.get('name') or 'Imported Signature').strip()[:100]

    sig = SavedSignature.objects.create(
        session_id=session_id,
        name=name,
        method=method,
        image_data=image_data,
        text_content=(payload.get('text_content') or '')[:200] or None,
        font_family=(payload.get('font_family') or '')[:120] or None,
        font_size=int(payload.get('font_size') or 72),
        font_color=(payload.get('font_color') or '#000000')[:20],
    )

    print(f"📥 signature_import: id={sig.id} name={name!r}")

    return JsonResponse({
        'success': True,
        'signature': {
            'id': sig.id,
            'name': sig.name,
            'method': sig.method,
            'image_data': sig.image_data,
            'text_content': sig.text_content,
            'font_family': sig.font_family,
            'font_size': sig.font_size,
            'font_color': sig.font_color,
        },
    })