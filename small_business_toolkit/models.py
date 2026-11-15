from django.db import models
from django.utils import timezone
from datetime import timedelta
import uuid


# ============================================================
# INVOICE SYSTEM
# ============================================================
class Invoice(models.Model):
    """A business invoice"""
    session_id = models.CharField(max_length=100, db_index=True)
    invoice_number = models.CharField(max_length=50)

    business_name = models.CharField(max_length=200, blank=True, null=True)
    business_address = models.TextField(blank=True, null=True)
    business_phone = models.CharField(max_length=30, blank=True, null=True)
    business_email = models.EmailField(blank=True, null=True)

    customer_name = models.CharField(max_length=200)
    customer_address = models.TextField(blank=True, null=True)
    customer_phone = models.CharField(max_length=30, blank=True, null=True)
    customer_email = models.EmailField(blank=True, null=True)

    issue_date = models.DateField(default=timezone.now)
    due_date = models.DateField(blank=True, null=True)
    currency = models.CharField(max_length=10, default='₦')
    notes = models.TextField(blank=True, null=True)

    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    tax_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    status = models.CharField(
        max_length=20,
        choices=[
            ('DRAFT', 'Draft'),
            ('SENT', 'Sent'),
            ('PAID', 'Paid'),
            ('CANCELLED', 'Cancelled'),
        ],
        default='DRAFT'
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"INV-{self.invoice_number} - {self.customer_name}"

    def calculate_totals(self):
        items_total = sum(item.line_total for item in self.items.all())
        self.subtotal = items_total
        self.tax_amount = (self.subtotal * self.tax_rate) / 100
        self.total = self.subtotal + self.tax_amount - self.discount_amount
        return self.total

    @classmethod
    def generate_invoice_number(cls, session_id):
        last = cls.objects.filter(session_id=session_id).order_by('-id').first()
        if last and last.invoice_number.startswith('INV-'):
            try:
                num = int(last.invoice_number.split('-')[1]) + 1
            except (ValueError, IndexError):
                num = 1
        else:
            num = 1
        return f'INV-{num:04d}'


class InvoiceItem(models.Model):
    """A single line item on an invoice"""
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='items')
    description = models.CharField(max_length=300)
    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=1)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    line_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    def save(self, *args, **kwargs):
        self.line_total = self.quantity * self.unit_price
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.description} x{self.quantity} @ {self.unit_price}"


# ============================================================
# DOCUMENT STUDIO
# ============================================================
class Document(models.Model):
    """A scanned/edited document with overlays (signature, watermark, shapes)"""
    session_id = models.CharField(max_length=100, db_index=True)
    title = models.CharField(max_length=200, default='Untitled Document')

    base_image = models.TextField(help_text="Base64 data URL of the scanned/uploaded image")

    original_base_image = models.TextField(
        blank=True,
        null=True,
        help_text="Original unedited image, saved once on creation for Reset Crop"
    )

    size_bytes = models.BigIntegerField(
        default=0,
        help_text="Approximate size in bytes of base_image"
    )

    editor_state = models.JSONField(default=dict, blank=True)

    teacher_signature = models.TextField(blank=True, null=True)
    principal_signature = models.TextField(blank=True, null=True)

    notes = models.TextField(blank=True, null=True)

    doc_type = models.CharField(
        max_length=30,
        choices=[
            ('GENERAL', 'General Document'),
            ('RECEIPT', 'Receipt'),
            ('INVOICE', 'Invoice'),
            ('CONTRACT', 'Contract'),
            ('ID', 'ID / Certificate'),
            ('BUSINESS_CARD', 'Business Card'),
            ('FORM', 'Form'),
        ],
        default='GENERAL'
    )

    page_width = models.IntegerField(default=1000)
    page_height = models.IntegerField(default=1400)
    is_archived = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        verbose_name = 'Document'
        verbose_name_plural = 'Documents'

    def __str__(self):
        return f"{self.title} ({self.doc_type})"

    def has_teacher_signature(self):
        return bool(self.teacher_signature)

    def has_principal_signature(self):
        return bool(self.principal_signature)

    def overlay_count(self):
        try:
            return len(self.editor_state.get('overlays', []))
        except (AttributeError, TypeError):
            return 0

    def calculate_size(self):
        if not self.base_image:
            return 0
        return int(len(self.base_image) * 0.75)

    def save(self, *args, **kwargs):
        if self.base_image:
            self.size_bytes = self.calculate_size()
            if not self.original_base_image:
                self.original_base_image = self.base_image
        super().save(*args, **kwargs)

    @classmethod
    def get_session_storage(cls, session_id):
        from django.db.models import Sum
        result = cls.objects.filter(
            session_id=session_id, is_archived=False
        ).aggregate(total=Sum('size_bytes'))
        return result['total'] or 0


# ============================================================
# SAVED SIGNATURES — reusable across documents
# ============================================================
class SavedSignature(models.Model):
    """A user-saved signature that can be reused in any document."""
    session_id = models.CharField(max_length=100, db_index=True)
    name = models.CharField(max_length=100, default='My Signature')

    method = models.CharField(
        max_length=20,
        choices=[
            ('draw', 'Drawn'),
            ('type', 'Typed'),
            ('upload', 'Uploaded'),
        ],
        default='draw'
    )

    # The flattened PNG — always present (rendered once on save)
    image_data = models.TextField(help_text="Base64 PNG data URL of the signature")

    # Typed-signature metadata — kept so the signature can be re-edited
    text_content = models.CharField(max_length=200, blank=True, null=True)
    font_family = models.CharField(max_length=120, blank=True, null=True)
    font_size = models.IntegerField(default=72)
    font_color = models.CharField(max_length=20, default='#000000')

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        verbose_name = 'Saved Signature'
        verbose_name_plural = 'Saved Signatures'

    def __str__(self):
        return f"{self.name} ({self.method})"