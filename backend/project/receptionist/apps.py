from django.apps import AppConfig


class ReceptionistConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "receptionist"

    def ready(self):
        from .customers import signals  # noqa: F401 - links captured leads to customer profiles
