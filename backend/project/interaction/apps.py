from django.apps import AppConfig


class InteractionConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "interaction"
    verbose_name = "Interaction Tracking"

    def ready(self):
        """Import signals when app is ready"""
        import interaction.signals
