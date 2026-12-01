from django.conf import settings
from django.core.checks import Error, register


@register()
def check_card_settings(app_configs, **kwargs):
    if min(settings.CARD_MAX_VIRTUAL, settings.CARD_MAX_PHYSICAL) < 1 or not 1 <= settings.CARD_VALIDITY_YEARS <= 10:
        return [Error("Card quotas must be positive and validity must be between one and ten years.", id="cards.E001")]
    return []
