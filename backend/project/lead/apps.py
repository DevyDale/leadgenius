from django.apps import AppConfig


class LeadConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "lead"
    verbose_name = "Lead Management"

    def ready(self):
        """Import signals when app is ready"""
        import lead.signals
