from django.apps import AppConfig


class CapabilitiesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "capabilities"
    verbose_name = "Business capabilities"

    def ready(self):
        from .registry import validate_registry

        validate_registry()
