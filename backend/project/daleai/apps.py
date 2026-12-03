from django.apps import AppConfig


class DaleaiConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'daleai'
    verbose_name = 'Dale AI Assistant'

    def ready(self):
        """Import signals when app is ready"""
        import daleai.signals
