import json

from django.core.management.base import BaseCommand

from catalog.export import template_rows
from catalog.models import Template


class Command(BaseCommand):
    help = "Print catalog templates as JSON (stdout)."

    def add_arguments(self, parser):
        parser.add_argument("--department", default="")

    def handle(self, *a, **o):
        qs = Template.objects.all()
        if o["department"]:
            qs = qs.filter(department=o["department"])
        self.stdout.write(json.dumps(template_rows(qs), indent=1, ensure_ascii=False))
