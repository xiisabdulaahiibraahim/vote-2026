from .i18n import get_translations


def site_context(request):
    lang = getattr(request, 'ui_lang', 'so')
    return {
        'ui_lang': lang,
        't': get_translations(lang),
    }
