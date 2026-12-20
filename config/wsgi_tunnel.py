"""Applicazione WSGI per il tunnel: Django più file statici in sola lettura.

Con DEBUG spento Django non serve i file statici. Questo involucro li serve
da un elenco chiuso costruito all'avvio con i finder di ``staticfiles`` (gli
stessi file che ``collectstatic`` copierebbe): un percorso che non è
nell'elenco passa a Django e riceve 404, quindi non c'è modo di risalire
le cartelle. Valgono solo GET e HEAD, l'host deve essere quello del tunnel
e le richieste non HTTPS passano a Django, che le reindirizza.
"""

import mimetypes
import os
from posixpath import join as urljoin

from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings_tunnel')

django_application = get_wsgi_application()

from django.conf import settings  # noqa: E402
from django.contrib.staticfiles import finders  # noqa: E402
from django.core.exceptions import ImproperlyConfigured  # noqa: E402
from django.http.request import split_domain_port, validate_host  # noqa: E402

if settings.DEBUG or not settings.ALLOWED_HOSTS:
    raise ImproperlyConfigured(
        'Il server del tunnel richiede DEBUG spento e F1_TUNNEL_HOST impostata.')

IGNORE_PATTERNS = ['CVS', '.*', '*~']


def static_catalogue():
    files = {}
    for finder in finders.get_finders():
        for path, storage in finder.list(IGNORE_PATTERNS):
            url = urljoin(settings.STATIC_URL, path.replace(os.sep, '/'))
            files.setdefault(url, storage.path(path))
    return files


class StaticFiles:
    def __init__(self, application, files):
        self.application = application
        self.files = files

    def secure(self, environ):
        header, value = settings.SECURE_PROXY_SSL_HEADER
        return environ.get(header, '').split(',')[0].strip().lower() == value

    def allowed_host(self, environ):
        domain, _ = split_domain_port(environ.get('HTTP_HOST', ''))
        return bool(domain) and validate_host(domain, settings.ALLOWED_HOSTS)

    def __call__(self, environ, start_response):
        path = environ.get('PATH_INFO', '')
        file_path = self.files.get(path)
        if file_path is None or not self.allowed_host(environ) or not self.secure(environ):
            return self.application(environ, start_response)
        headers = [
            ('X-Content-Type-Options', 'nosniff'),
            ('Cache-Control', 'public, max-age=3600'),
        ]
        method = environ.get('REQUEST_METHOD')
        if method not in ('GET', 'HEAD'):
            start_response('405 Method Not Allowed', headers + [
                ('Allow', 'GET, HEAD'), ('Content-Length', '0'),
            ])
            return [b'']
        with open(file_path, 'rb') as handle:
            body = handle.read()
        content_type, encoding = mimetypes.guess_type(file_path)
        if content_type and content_type.startswith('text/'):
            content_type += '; charset=utf-8'
        headers += [
            ('Content-Type', content_type or 'application/octet-stream'),
            ('Content-Length', str(len(body))),
        ]
        if encoding:
            headers.append(('Content-Encoding', encoding))
        start_response('200 OK', headers)
        return [b'' if method == 'HEAD' else body]


application = StaticFiles(django_application, static_catalogue())
