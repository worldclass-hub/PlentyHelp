from django import template
from django.utils.safestring import mark_safe

register = template.Library()

@register.filter
def get_item(dictionary, key):
    """Get an item from a dictionary using a string key"""
    if dictionary is None:
        return 'Not answered'
    return dictionary.get(str(key), 'Not answered')


@register.filter
def render_question(text):
    """
    Render question text with proper formatting:
    - Preserve <u> tags for underlining
    - Convert newlines to <br>
    - Escape other HTML for security
    """
    if not text:
        return ''
    
    # First escape all HTML to prevent XSS
    escaped = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    
    # Restore only <u> tags (for underlining)
    escaped = escaped.replace('&lt;u&gt;', '<u>').replace('&lt;/u&gt;', '</u>')
    
    # Also restore <br> tags if they exist in the text
    escaped = escaped.replace('&lt;br&gt;', '<br>').replace('&lt;br /&gt;', '<br>')
    
    # Convert newlines to <br> if there are any
    if '\n' in escaped and '<br>' not in escaped:
        escaped = escaped.replace('\n', '<br>')
    
    return mark_safe(escaped)


@register.filter
def underline_only(text):
    """
    More strict version - only allow <u> tags
    """
    if not text:
        return ''
    
    # Escape everything
    escaped = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    
    # Restore only <u> and </u> tags
    escaped = escaped.replace('&lt;u&gt;', '<u>').replace('&lt;/u&gt;', '</u>')
    
    # Convert newlines to <br>
    escaped = escaped.replace('\n', '<br>')
    
    return mark_safe(escaped)