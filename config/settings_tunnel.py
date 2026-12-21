"""Impostazioni per servire la partita del gruppo agli amici tramite tunnel.

Il server WSGI ascolta solo su 127.0.0.1; l'unico ingresso dall'esterno è il
tunnel Cloudflare, che termina HTTPS e inoltra con ``X-Forwarded-Proto``.

Variabili d'ambiente:

- ``F1_TUNNEL_HOST``: nome host pubblico del tunnel, ad esempio
  ``abc-def.trycloudflare.com``. È l'unico host accettato; se manca nessun
  host è accettato (utile per ``migrate`` e ``giocatori``), e il server WSGI
  del tunnel (``config.wsgi_tunnel``) rifiuta di partire.
- ``F1_GRUPPO_DB`` (facoltativa): percorso del database SQLite del gruppo,
  predefinito ``gruppo.sqlite3`` nella radice del progetto. I database demo
  sono rifiutati.

La chiave segreta resta quella del file ``.secret`` (fuori da Git) gestita da
``config.settings``. ``PGDATABASE`` e ``DEMO_SQLITE_PATH`` sono ignorate.
"""

import os
import re
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from config.settings import *  # noqa: F401,F403
from config.settings import BASE_DIR, MIDDLEWARE

DEFAULT_GROUP_DB = BASE_DIR / 'gruppo.sqlite3'
_HOSTNAME = re.compile(r'^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$')


def tunnel_host(value):
    host = (value or '').strip().lower().rstrip('.')
    if not _HOSTNAME.match(host):
        raise ImproperlyConfigured(
            'F1_TUNNEL_HOST deve essere il solo nome host del tunnel, '
            'ad esempio abc-def.trycloudflare.com (senza https:// né porta).'
        )
    return host


def demo_path_reason(path):
    """Motivo per cui ``path`` è un database demo, oppure ``None``."""
    path = Path(path).expanduser().resolve()
    if path.name.lower().startswith('demo'):
        return f'il nome {path.name} è riservato ai database demo'
    demo_env = os.environ.get('DEMO_SQLITE_PATH')
    if demo_env and Path(demo_env).expanduser().resolve() == path:
        return 'coincide con DEMO_SQLITE_PATH'
    return None


def group_db_path(value=None):
    path = Path(value or DEFAULT_GROUP_DB).expanduser().resolve()
    reason = demo_path_reason(path)
    if reason:
        raise ImproperlyConfigured(f'Database del gruppo rifiutato: {reason}.')
    return path


# Senza F1_TUNNEL_HOST (ad esempio per migrate o per il comando giocatori)
# nessun host è accettato: con DEBUG spento ogni richiesta web riceve 400.
TUNNEL_HOST = tunnel_host(os.environ['F1_TUNNEL_HOST']) if os.environ.get('F1_TUNNEL_HOST') else None
GROUP_DB = group_db_path(os.environ.get('F1_GRUPPO_DB'))

# run_tunnel crea una cartella temporanea privata condivisa dai worker.
# Per un avvio manuale i contatori restano separati dalla partita.
TUNNEL_LOGIN_DB = Path(os.environ.get('F1_TUNNEL_STATE_DIR') or GROUP_DB.parent) / (
    f'.{GROUP_DB.name}.login.sqlite3'
)
MIDDLEWARE = [*MIDDLEWARE, 'game.tunnel_login.TunnelLoginLimit']

DEBUG = False
ALLOWED_HOSTS = [TUNNEL_HOST] if TUNNEL_HOST else []
CSRF_TRUSTED_ORIGINS = [f'https://{TUNNEL_HOST}'] if TUNNEL_HOST else []

DATABASES = {'default': {
    'ENGINE': 'django.db.backends.sqlite3',
    'NAME': GROUP_DB,
    'OPTIONS': {'transaction_mode': 'IMMEDIATE', 'timeout': 20},
}}

# HTTPS è terminato da Cloudflare; cloudflared si collega in locale e invia
# X-Forwarded-Proto. Il server ascolta solo su 127.0.0.1, quindi l'intestazione
# può arrivare soltanto da processi locali.
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
LANGUAGE_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
# L'host cambia a ogni avvio: HSTS vale solo per quel sottodominio casuale.
SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = False
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'DENY'

# Con DEBUG spento Django non stampa gli errori: li mandiamo al terminale
# (stderr del server), senza dati dei moduli né password.
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {'console': {'class': 'logging.StreamHandler'}},
    'loggers': {
        'django.request': {'handlers': ['console'], 'level': 'ERROR'},
        'django.security': {'handlers': ['console'], 'level': 'WARNING'},
    },
}
