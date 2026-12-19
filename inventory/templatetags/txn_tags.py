"""
Idempotency key for transactional forms.

Usage (inside a POST form, next to {% csrf_token %}):

    {% load txn_tags %}
    {% txn_id_input %}

Every render produces a new key. A double-click, browser retry or resubmitted
form re-sends the same key, and the sale service returns the original sale
instead of recording a second one.
"""
import uuid

from django import template
from django.utils.html import format_html

register = template.Library()


@register.simple_tag
def txn_id_input(name: str = "client_txn_id"):
    return format_html('<input type="hidden" name="{}" value="{}">', name, uuid.uuid4().hex)
