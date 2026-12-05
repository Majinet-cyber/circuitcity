"""Every notification email template must load: a missing {% load %} broke sale emails in production."""
from pathlib import Path

import pytest
from django.template.loader import get_template

pytestmark = pytest.mark.critical

EMAIL_DIR = Path(__file__).resolve().parents[2] / "notifications" / "templates" / "notifications" / "emails"
TEMPLATES = sorted(p.name for p in EMAIL_DIR.iterdir() if p.suffix in (".html", ".txt"))


def test_email_templates_found():
    assert "sale_instant.html" in TEMPLATES and "agent_commission.txt" in TEMPLATES


@pytest.mark.parametrize("name", TEMPLATES)
def test_email_template_compiles(name):
    get_template(f"notifications/emails/{name}")  # raises TemplateSyntaxError on an unknown filter or tag
