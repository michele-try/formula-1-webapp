"""Limita gli invii al login del tunnel, anche con più processi Gunicorn."""
import math
import sqlite3
from contextlib import closing
from ipaddress import ip_address
from time import time

from django.conf import settings
from django.http import HttpResponse
from django.utils.crypto import salted_hmac
from django.utils.deprecation import MiddlewareMixin
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache

MAX_ATTEMPTS = 12
WINDOW_SECONDS = 60


def client_address(request):
    peer = request.META.get('REMOTE_ADDR', '')
    # Solo cloudflared su loopback inoltra l'IP. Ignora X-Forwarded-For.
    if peer in ('127.0.0.1', '::1'):
        try:
            return str(ip_address(request.headers.get('CF-Connecting-IP', '')))
        except ValueError:
            pass
    return peer


def retry_after(address):
    # File separato nella cartella privata del tunnel. Nessun IP in chiaro,
    # nome utente o password. La prima scrittura serializza i processi.
    key = salted_hmac('f1.tunnel.login', address, algorithm='sha256').digest()
    with closing(sqlite3.connect(settings.TUNNEL_LOGIN_DB, timeout=1)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS attempts (client BLOB, at REAL)')
        db.execute('BEGIN IMMEDIATE')
        now = time()
        db.execute('DELETE FROM attempts WHERE at <= ?', (now - WINDOW_SECONDS,))
        count, oldest = db.execute(
            'SELECT COUNT(*), MIN(at) FROM attempts WHERE client = ?', (key,)
        ).fetchone()
        if count >= MAX_ATTEMPTS:
            return max(1, math.ceil(oldest + WINDOW_SECONDS - now))
        db.execute('INSERT INTO attempts VALUES (?, ?)', (key, now))
        return 0


@never_cache
def unavailable(request, message, status, seconds):
    return HttpResponse(message, status=status, headers={'Retry-After': str(seconds)},
                        content_type='text/plain; charset=utf-8')


class TunnelLoginLimit(MiddlewareMixin):
    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.method != 'POST' or request.resolver_match.url_name != 'login':
            return None
        try:
            seconds = retry_after(client_address(request))
        except sqlite3.Error:
            return unavailable(request, _('Accesso temporaneamente non disponibile. Riprova tra poco.'), 503, 5)
        if seconds:
            return unavailable(request, _('Troppi tentativi di accesso. Riprova tra un minuto.'), 429, seconds)
        return None
