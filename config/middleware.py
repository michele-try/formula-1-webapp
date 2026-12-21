from django.conf import settings
from django.utils import translation
from django.utils.cache import patch_vary_headers
from django.utils.deprecation import MiddlewareMixin


class GameLocaleMiddleware(MiddlewareMixin):
    """La scelta esplicita vale anche dopo il logout. Prima scelta sempre italiana."""

    def process_request(self, request):
        language = request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME)
        if language not in dict(settings.LANGUAGES):
            language = settings.LANGUAGE_CODE
        translation.activate(language)
        request.LANGUAGE_CODE = language

    def process_response(self, request, response):
        patch_vary_headers(response, ('Cookie',))
        response.headers.setdefault('Content-Language', request.LANGUAGE_CODE)
        return response
