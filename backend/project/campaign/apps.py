from django.apps import AppConfig


class CampaignConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "campaign"
    verbose_name = "Campaign Management"

    def ready(self):
        """Import signals when app is ready"""
        import campaign.signals
