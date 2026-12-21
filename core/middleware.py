class LanguageMiddleware:
    """Persist Somali (default) or English UI language selection in session."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        lang = request.GET.get('lang')
        if lang in ('so', 'en'):
            request.session['ui_lang'] = lang
        request.ui_lang = request.session.get('ui_lang', 'so')
        return self.get_response(request)
