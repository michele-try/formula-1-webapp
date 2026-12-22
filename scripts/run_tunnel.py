#!/usr/bin/env python
"""Apre la partita del gruppo agli amici tramite un tunnel rapido Cloudflare.

Avvio dalla radice del progetto:

    poetry run python scripts/run_tunnel.py

Il comando applica le migrazioni al database del gruppo, avvia gunicorn su
127.0.0.1 (porta libera), apre ``cloudflared tunnel --url`` verso quella
porta, stampa l'indirizzo https://….trycloudflare.com da mandare agli amici e
resta attivo finché non si preme Ctrl+C (o arriva SIGTERM): allora ferma
tunnel e server. Non stampa password e rifiuta i database demo.
"""

import argparse
import http.client
import importlib.util
import ipaddress
import json
import os
import re
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlencode

PROJECT = Path(__file__).resolve().parent.parent
DEFAULT_DB = PROJECT / 'gruppo.sqlite3'
BUNDLED_CLOUDFLARED = PROJECT / '.local' / 'cloudflared-phone'
SETTINGS = 'config.settings_tunnel'
URL_PATTERN = re.compile(r'https://([a-z0-9-]+\.trycloudflare\.com)\b')
PROBE_INTERVAL = 15
HEALTHY_PROBE_INTERVAL = 60
PROBE_TIMEOUT = 4
PROBE_DEADLINE = 45
PUBLIC_RESOLVERS = (
    ('cloudflare-dns.com', '1.1.1.1', '/dns-query'),
    ('dns.google', '8.8.8.8', '/resolve'),
)
LOCAL_DNS_QUERIES = {}
LOCAL_DNS_LOCK = threading.Lock()


class Stop(Exception):
    """Richiesta di arresto (Ctrl+C o SIGTERM)."""


def demo_reason(path):
    """Motivo per cui ``path`` va rifiutato come database demo, oppure ``None``.

    Stessa regola di ``config.settings_tunnel``: nomi ``demo*`` o il percorso
    di ``DEMO_SQLITE_PATH``. Il contenuto (account dimostrativi con password
    pubblica) è controllato dopo, con Django configurato.
    """
    path = Path(path).expanduser().resolve()
    if path.name.lower().startswith('demo'):
        return f'il nome {path.name} è riservato ai database demo'
    demo_env = os.environ.get('DEMO_SQLITE_PATH')
    if demo_env and Path(demo_env).expanduser().resolve() == path:
        return 'coincide con DEMO_SQLITE_PATH'
    if path.is_dir():
        return 'è una cartella'
    return None


def tunnel_host(log_text):
    """Ricava l'host del tunnel rapido dal log di cloudflared."""
    for match in URL_PATTERN.finditer(log_text):
        if match[1] != 'api.trycloudflare.com':
            return match[1]
    return None


def wait_for_tunnel(tunnel, log_path, pidfile, timeout):
    """L'URL può comparire prima che Cloudflare registri la connessione."""
    deadline = time.monotonic() + timeout
    while True:
        log = log_path.read_text(errors='replace')
        if re.search(r'Too Many Requests|(?:HTTP[\d/.]*|status(?: code)?)\D{0,6}429\b', log, re.I):
            raise RuntimeError('Cloudflare ha limitato le richieste (HTTP 429). '
                               'Attendi prima di riaprire il tunnel.')
        if tunnel.poll() is not None:
            raise RuntimeError(f'cloudflared si è fermato prima della connessione.\n{log[-1500:]}')
        host = tunnel_host(log)
        # cloudflared crea --pidfile dopo la prima connessione riuscita.
        if host and (pidfile.exists() or 'Registered tunnel connection' in log):
            return host
        if time.monotonic() >= deadline:
            raise RuntimeError(f'Cloudflare non ha confermato il tunnel entro {timeout} secondi. '
                               'Controlla la rete o aumenta --attesa.')
        time.sleep(0.5)


def local_records(host, timeout):
    """Il resolver del sistema può bloccarsi oltre il timeout del controllo."""
    with LOCAL_DNS_LOCK:
        if host not in LOCAL_DNS_QUERIES:
            ready = threading.Event()
            records = []

            def resolve():
                try:
                    records.extend(socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM))
                except OSError:
                    pass
                finally:
                    ready.set()

            LOCAL_DNS_QUERIES[host] = (ready, records)
            threading.Thread(target=resolve, daemon=True).start()
        else:
            ready, records = LOCAL_DNS_QUERIES[host]

    if not ready.wait(timeout):
        # Riusa la stessa richiesta al prossimo tentativo, anche se il DNS
        # di sistema rimane bloccato molto più a lungo del nostro timeout.
        return []
    with LOCAL_DNS_LOCK:
        if LOCAL_DNS_QUERIES.get(host, (None,))[0] is ready:
            del LOCAL_DNS_QUERIES[host]
    return records


def dns_ready(host, timeout=10):
    """Compatibilità con il controllo del resolver locale."""
    return bool(local_records(host, timeout))


def local_addresses(host, timeout=2):
    records = local_records(host, timeout)
    return list(dict.fromkeys(record[4][0] for record in records))


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Usa un IP esplicito, conservando nome TLS, certificato e header Host."""

    def __init__(self, host, address, timeout=PROBE_TIMEOUT):
        super().__init__(host, timeout=timeout, context=ssl.create_default_context())
        self._create_connection = lambda target, *args, **kwargs: socket.create_connection(
            (address, target[1]), *args, **kwargs
        )


def public_addresses(host):
    """Prova DNS-over-HTTPS senza dipendere dalla cache DNS del sistema."""
    query = urlencode({'name': host, 'type': 'A'})
    for resolver, address, path in PUBLIC_RESOLVERS:
        connection = PinnedHTTPSConnection(resolver, address)
        try:
            connection.request('GET', f'{path}?{query}', headers={'Accept': 'application/dns-json'})
            response = connection.getresponse()
            if response.status != 200:
                continue
            data = json.loads(response.read(65536))
            if not isinstance(data, dict) or data.get('Status') != 0:
                continue
            answers = data.get('Answer', [])
            if not isinstance(answers, list):
                continue
            addresses = []
            for record in answers:
                if not isinstance(record, dict) or record.get('type') != 1:
                    continue
                value = record.get('data')
                if not isinstance(value, str):
                    continue
                try:
                    ip = ipaddress.IPv4Address(value)
                except ValueError:
                    continue
                if ip.is_global and not ip.is_multicast:
                    addresses.append(str(ip))
            if addresses:
                return list(dict.fromkeys(addresses))
        except (OSError, http.client.HTTPException, ValueError):
            continue
        finally:
            connection.close()
    return []


def https_ready(host, addresses):
    """Un DNS funzionante da solo non garantisce di raggiungere Django."""
    for address in addresses[:4]:
        connection = PinnedHTTPSConnection(host, address)
        try:
            connection.request('GET', '/login/')
            response = connection.getresponse()
            if response.status == 200:
                body = response.read(65536)
                if b'id="id_username"' in body and b'id="id_password"' in body:
                    return True
        except (OSError, http.client.HTTPException):
            pass
        finally:
            connection.close()
    return False


def probe_tunnel(host):
    """Restituisce il percorso HTTPS verificato, o None se non raggiungibile."""
    if https_ready(host, local_addresses(host)):
        return 'local'
    if https_ready(host, public_addresses(host)):
        return 'public'
    return None


def print_tunnel_status(host, status):
    if status == 'local':
        print(f'\nLink di invito per gli amici iscritti: https://{host}/', flush=True)
        print('Pagina di accesso verificata via HTTPS con il DNS locale.', flush=True)
    elif status == 'public':
        print(f'\nLink di invito per gli amici iscritti: https://{host}/', flush=True)
        print('Pagina di accesso verificata via HTTPS tramite DNS pubblico. '
              'Il DNS o la connessione locale possono essere ancora in ritardo. '
              'Prova il link dal telefono; il controllo continuerà.', flush=True)
    else:
        print('\nIl link non è ancora raggiungibile via HTTPS. '
              'Il tunnel resta acceso e riproverà automaticamente con lo stesso indirizzo.',
              flush=True)
        print(f'Link da verificare: https://{host}/', flush=True)


def find_cloudflared(option):
    if option:
        path = shutil.which(option) or (option if Path(option).is_file() else None)
        return str(Path(path).resolve()) if path else None
    if BUNDLED_CLOUDFLARED.is_file() and os.access(BUNDLED_CLOUDFLARED, os.X_OK):
        return str(BUNDLED_CLOUDFLARED)
    return shutil.which('cloudflared')


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description='Pubblica la partita del gruppo con un tunnel rapido Cloudflare '
                    '(indirizzo nuovo a ogni avvio, attivo finché il comando gira).')
    parser.add_argument(
        '--db', default=os.environ.get('F1_GRUPPO_DB') or str(DEFAULT_DB),
        help='Database SQLite del gruppo (predefinito: F1_GRUPPO_DB oppure gruppo.sqlite3 '
             'nella radice). I database demo sono rifiutati.')
    parser.add_argument(
        '--cloudflared', default=None,
        help='Eseguibile di cloudflared (predefinito: .local/cloudflared-phone se esiste, '
             'altrimenti cloudflared nel PATH).')
    parser.add_argument(
        '--workers', type=int, default=2, choices=range(1, 9), metavar='N',
        help='Processi gunicorn, da 1 a 8 (predefinito: %(default)s).')
    parser.add_argument(
        '--protocollo', default='http2', choices=['http2', 'quic', 'auto'],
        help='Protocollo fra cloudflared e Cloudflare; http2 passa anche dove UDP è '
             'bloccato (predefinito: %(default)s).')
    parser.add_argument(
        '--attesa', type=int, default=60, metavar='SECONDI',
        help="Secondi massimi per l'indirizzo e la connessione del tunnel (predefinito: %(default)s).")
    return parser.parse_args(argv)


def prepare_database(db):
    """Configura Django sul database del gruppo, lo controlla e lo migra."""
    os.environ['DJANGO_SETTINGS_MODULE'] = SETTINGS
    os.environ['F1_GRUPPO_DB'] = str(db)
    os.environ.pop('F1_TUNNEL_HOST', None)  # nessuna richiesta web in questo processo
    sys.path.insert(0, str(PROJECT))
    import django
    django.setup()
    from django.core.management import call_command
    from django.db import connections

    from game.management.commands.giocatori import demo_database_reason
    from game.views import active_members

    reason = demo_database_reason()
    if reason:
        raise SystemExit(f'Database rifiutato: {reason}.')
    call_command('migrate', interactive=False, verbosity=0)
    members = active_members().count()
    connections.close_all()
    return members


def server_command(fd, workers):
    return [
        sys.executable, '-m', 'gunicorn', '--bind', f'fd://{fd}',
        '--workers', str(workers), '--chdir', str(PROJECT),
        '--forwarded-allow-ips', '127.0.0.1,::1', '--graceful-timeout', '10',
        # gunicorn 27 apre di default un socket di controllo in /run/user: non serve.
        '--no-control-socket',
        'config.wsgi_tunnel:application',
    ]


def server_env(host, db, workdir):
    env = dict(os.environ)
    env.update(DJANGO_SETTINGS_MODULE=SETTINGS, F1_TUNNEL_HOST=host, F1_GRUPPO_DB=str(db),
               F1_TUNNEL_STATE_DIR=str(workdir))
    return env


def server_ready(port, host, server, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if server.poll() is not None:
            return False
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
        try:
            connection.request('GET', '/login/', headers={
                'Host': host, 'X-Forwarded-Proto': 'https'})
            if connection.getresponse().status == 200:
                return True
        except OSError:
            pass
        finally:
            connection.close()
        time.sleep(0.5)
    return False


def stop_process(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=15)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def stop_all(children):
    for child in children:  # ordine di avvio: prima il tunnel, poi il server
        stop_process(child)


def on_signal(signum, frame):
    # Un secondo Ctrl+C non deve interrompere l'arresto ordinato dei figli.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise Stop


def fail(message):
    print(message, file=sys.stderr, flush=True)
    return 2


def run(args, db, cloudflared):
    with ExitStack() as cleanup:
        workdir = Path(cleanup.enter_context(tempfile.TemporaryDirectory(prefix='f1-tunnel-')))
        listener = cleanup.enter_context(socket.socket())
        listener.bind(('127.0.0.1', 0))
        listener.listen(64)
        port = listener.getsockname()[1]
        log_path = workdir / 'cloudflared.log'
        pidfile = workdir / 'cloudflared.pid'
        log = cleanup.enter_context(log_path.open('w'))
        children = []
        cleanup.callback(stop_all, children)

        print('Apro il tunnel…', flush=True)
        # Sessione separata: Ctrl+C arriva solo a questo script, che ferma
        # i figli nell'ordine giusto (prima il tunnel, poi il server).
        tunnel = subprocess.Popen(
            [cloudflared, 'tunnel', '--no-autoupdate', '--protocol', args.protocollo,
             '--pidfile', str(pidfile), '--url', f'http://127.0.0.1:{port}'],
            stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
        )
        children.append(tunnel)
        try:
            host = wait_for_tunnel(tunnel, log_path, pidfile, args.attesa)
        except RuntimeError as error:
            return fail(str(error))

        server = subprocess.Popen(
            server_command(listener.fileno(), args.workers), pass_fds=(listener.fileno(),),
            env=server_env(host, db, workdir), cwd=PROJECT, start_new_session=True,
        )
        children.append(server)
        listener.close()
        if not server_ready(port, host, server):
            return fail('Il server non risponde: vedi i messaggi di gunicorn qui sopra.')

        print(f'\nVerifico il link HTTPS: https://{host}/', flush=True)
        print('Comunica le credenziali a ciascun amico in privato, separatamente.', flush=True)
        print(f'Database del gruppo: {db}', flush=True)
        print("L'indirizzo cambia a ogni avvio. Ctrl+C per fermare tunnel e server.\n",
              flush=True)
        last_status = object()
        next_probe = time.monotonic()
        probe_worker = None
        probe_result = []

        def check_link():
            probe_result.append(probe_tunnel(host))

        while True:
            if server.poll() is not None:
                return fail('Il server si è fermato: chiudo il tunnel.')
            if tunnel.poll() is not None:
                tail = log_path.read_text(errors='replace')[-1500:]
                return fail(f'Il tunnel si è chiuso: fermo il server.\n{tail}')
            now = time.monotonic()
            if probe_worker is None and now >= next_probe:
                probe_result.clear()
                probe_worker = threading.Thread(target=check_link, daemon=True)
                probe_deadline = now + PROBE_DEADLINE
                probe_worker.start()
            if probe_worker is not None and not probe_worker.is_alive():
                status = probe_result[0] if probe_result else None
                if status != last_status:
                    print_tunnel_status(host, status)
                    last_status = status
                interval = HEALTHY_PROBE_INTERVAL if status == 'local' else PROBE_INTERVAL
                next_probe = now + interval
                probe_worker = None
            elif probe_worker is not None and now >= probe_deadline and last_status is not None:
                # Nessun secondo worker durante un controllo lento. Il monitor
                # dei figli e Ctrl+C restano reattivi anche in questo caso.
                print_tunnel_status(host, None)
                last_status = None
            time.sleep(1)


def main(argv=None):
    args = parse_args(argv)
    db = Path(args.db).expanduser().resolve()
    reason = demo_reason(db)
    if reason:
        return fail(f'Database rifiutato: {reason}. Usa il database del gruppo, '
                    f'ad esempio {DEFAULT_DB}.')
    if not db.parent.is_dir():
        return fail(f'La cartella {db.parent} non esiste.')
    cloudflared = find_cloudflared(args.cloudflared)
    if not cloudflared:
        return fail('cloudflared non trovato: indica il percorso con --cloudflared.')
    if importlib.util.find_spec('gunicorn') is None:
        return fail('gunicorn non installato: esegui «poetry install».')

    os.umask(0o077)  # database e log nuovi leggibili solo dal proprietario
    members = prepare_database(db)
    if not members:
        prefix = '' if db == DEFAULT_DB else f'F1_GRUPPO_DB={db} '
        print('Attenzione: nessun iscritto attivo. Aggiungili con\n'
              f'  {prefix}poetry run python manage.py giocatori '
              '--settings=config.settings_tunnel aggiungi NOME', flush=True)

    previous = {sig: signal.signal(sig, on_signal) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        return run(args, db, cloudflared)
    except Stop:
        print('\nTunnel e server fermati.', flush=True)
        return 0
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


if __name__ == '__main__':
    sys.exit(main())
