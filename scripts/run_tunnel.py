#!/usr/bin/env python
"""Apre la partita del gruppo agli amici tramite un tunnel rapido Cloudflare.

Avvio dalla radice del progetto:

    poetry run python scripts/run_tunnel.py

Il comando applica le migrazioni al database del gruppo, avvia gunicorn su
127.0.0.1 (porta libera), apre ``cloudflared tunnel --url`` verso quella
porta, stampa l'indirizzo https://….trycloudflare.com da mandare agli amici e
resta attivo finché non si preme Ctrl+C (o arriva SIGTERM): allora ferma
tunnel e server. Se il link non diventa raggiungibile entro il tempo di prova,
chiude il tunnel e ne apre uno nuovo, al massimo tre in tutto; un link già
verificato non viene mai sostituito.

Con un dominio proprio l'indirizzo è fisso. Si collega una volta sola con

    poetry run python scripts/run_tunnel.py --configura-dominio esempio.com

e da allora il comando normale usa quel dominio (``--rapido`` per il tunnel
temporaneo). Le credenziali restano in ``.local/``, fuori da Git. Non stampa password e rifiuta i database demo.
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
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

PROJECT = Path(__file__).resolve().parent.parent
DEFAULT_DB = PROJECT / 'gruppo.sqlite3'
BUNDLED_CLOUDFLARED = PROJECT / '.local' / 'cloudflared-phone'
DOMAIN_FILE = PROJECT / '.local' / 'dominio.json'
DOMAIN_CREDENTIALS = PROJECT / '.local' / 'dominio-credenziali.json'
DOMAIN_TUNNEL = 'f1-tra-amici'
HOSTNAME = re.compile(r'(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}')
SETTINGS = 'config.settings_tunnel'
URL_PATTERN = re.compile(r'https://([a-z0-9-]+\.trycloudflare\.com)\b')
PROBE_INTERVAL = 15
HEALTHY_PROBE_INTERVAL = 60
PROBE_TIMEOUT = 4
PROBE_DEADLINE = 45
# I resolver ricordano per 60 secondi un nome ancora inesistente: una prova più
# breve scarterebbe anche tunnel sul punto di funzionare.
LINK_TRIAL = 90
RETRY_PAUSE = 1
FAILURE_PAUSE = 5
# Troppi tunnel in poco tempo fanno scattare il blocco di Cloudflare (HTTP 429).
MAX_ATTEMPTS = 3
QUICK_TUNNEL_API = 'api.trycloudflare.com'
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
PUBLIC_RESOLVERS = (
    ('cloudflare-dns.com', '1.1.1.1', '/dns-query'),
    ('dns.google', '8.8.8.8', '/resolve'),
)
LOCAL_DNS_QUERIES = {}
LOCAL_DNS_LOCK = threading.Lock()


class Stop(Exception):
    """Richiesta di arresto (Ctrl+C o SIGTERM)."""


class LinkUnreachable(Exception):
    """Il link non è mai stato raggiungibile durante il tempo di prova."""


class TunnelFailed(RuntimeError):
    """cloudflared non si è connesso o si è chiuso."""


class RateLimited(TunnelFailed):
    """Cloudflare rifiuta temporaneamente di creare altri tunnel."""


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
        if match[1] != QUICK_TUNNEL_API:
            return match[1]
    return None


def saved_domain():
    """Dominio collegato con --configura-dominio, o None."""
    if not (DOMAIN_FILE.is_file() and DOMAIN_CREDENTIALS.is_file()):
        return None
    return json.loads(DOMAIN_FILE.read_text())['host']


def configure_domain(cloudflared, host):
    """Collega una volta sola il dominio a un tunnel con nome. Ripetibile."""
    host = host.strip().lower().rstrip('.')
    if not HOSTNAME.fullmatch(host):
        return fail('Indica solo il dominio, ad esempio esempio.com (senza https://).')
    DOMAIN_FILE.parent.mkdir(exist_ok=True)
    steps = []
    if not (Path.home() / '.cloudflared' / 'cert.pem').is_file():
        steps.append(('Apri il link qui sotto, accedi a Cloudflare e autorizza il dominio.',
                      ['tunnel', 'login']))
    if not DOMAIN_CREDENTIALS.is_file():
        steps.append(('Creo il tunnel.', ['tunnel', 'create', '--credentials-file',
                                          str(DOMAIN_CREDENTIALS), DOMAIN_TUNNEL]))
    for message, command in steps:
        print(f'\n{message}', flush=True)
        if subprocess.run([cloudflared, *command]).returncode:
            return fail('Configurazione interrotta: vedi il messaggio qui sopra.')
    print(f'\nCollego {host} al tunnel.', flush=True)
    tunnel_id = json.loads(DOMAIN_CREDENTIALS.read_text())['TunnelID']
    # Senza --overwrite-dns: un sito già presente sul dominio non viene toccato.
    if subprocess.run([cloudflared, 'tunnel', 'route', 'dns', tunnel_id, host]).returncode:
        return fail('Dominio non collegato: vedi il messaggio qui sopra.')
    DOMAIN_FILE.write_text(json.dumps({'host': host}))
    print(f'\nFatto. Avvia il sito con: poetry run python scripts/run_tunnel.py\n'
          f'Indirizzo fisso: https://{host}/', flush=True)
    return 0


def tunnel_command(args, cloudflared, workdir, pidfile, port):
    origin = f'http://127.0.0.1:{port}'
    common = [cloudflared, 'tunnel', '--no-autoupdate', '--protocol', args.protocollo,
              '--pidfile', str(pidfile)]
    if not args.host:
        return [*common, '--url', origin]
    # JSON è YAML valido. Solo il dominio configurato raggiunge Django.
    config = workdir / 'cloudflared.yml'
    config.write_text(json.dumps({
        'tunnel': json.loads(DOMAIN_CREDENTIALS.read_text())['TunnelID'],
        'credentials-file': str(DOMAIN_CREDENTIALS),
        'ingress': [{'hostname': args.host, 'service': origin}, {'service': 'http_status:404'}],
    }))
    return [*common, '--config', str(config), 'run']


def wait_for_tunnel(tunnel, log_path, pidfile, timeout, fixed_host=None):
    """L'URL può comparire prima che Cloudflare registri la connessione."""
    deadline = time.monotonic() + timeout
    while True:
        log = log_path.read_text(errors='replace')
        if not fixed_host and re.search(r'Too Many Requests|(?:HTTP[\d/.]*|status(?: code)?)\D{0,6}429\b', log, re.I):
            raise RateLimited('Cloudflare ha limitato le richieste (HTTP 429). '
                              'Attendi prima di riaprire il tunnel.')
        if tunnel.poll() is not None:
            raise TunnelFailed(f'cloudflared si è fermato prima della connessione.\n{log[-1500:]}')
        host = fixed_host or tunnel_host(log)
        # cloudflared crea --pidfile dopo la prima connessione riuscita.
        if host and (pidfile.exists() or 'Registered tunnel connection' in log):
            return host
        if time.monotonic() >= deadline:
            raise TunnelFailed(f'Cloudflare non ha confermato il tunnel entro {timeout} secondi. '
                               'Controlla la rete o aumenta --attesa.')
        time.sleep(0.5)


def rate_limit_seconds():
    """Secondi di blocco dichiarati da Cloudflare, o None se non li indica.

    cloudflared non riporta Retry-After nel log: serve una richiesta diretta.
    """
    connection = http.client.HTTPSConnection(QUICK_TUNNEL_API, timeout=10)
    try:
        connection.request('POST', '/tunnel', headers={'Content-Type': 'application/json'})
        response = connection.getresponse()
        value = response.getheader('Retry-After') or ''
        if response.status == 429 and value.isascii() and value.isdigit():
            return int(value)
    except (OSError, http.client.HTTPException):
        pass
    finally:
        connection.close()
    return None


def rate_limit_message(seconds, now):
    if seconds is None:
        return ('Cloudflare ha bloccato temporaneamente i nuovi tunnel (HTTP 429) senza '
                'indicare la durata. Aspetta almeno un’ora prima di riprovare.')
    # Arrotonda al minuto successivo, così l'ora mostrata non è mai troppo presto.
    retry = (now + timedelta(seconds=seconds)).replace(second=0, microsecond=0) + timedelta(minutes=1)
    when = retry.strftime('%H:%M' if retry.date() == now.date() else '%H:%M del %d/%m')
    return ('Cloudflare ha bloccato temporaneamente i nuovi tunnel (HTTP 429). '
            f'Riprova dopo le {when}; prima è inutile rilanciare lo script.')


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


def print_tunnel_status(host, status, verified=False, fixed=False):
    if status == 'local':
        print(f'\nLink di invito per gli amici iscritti: https://{host}/', flush=True)
        print('Pagina di accesso verificata via HTTPS con il DNS locale.', flush=True)
    elif status == 'public':
        print(f'\nLink di invito per gli amici iscritti: https://{host}/', flush=True)
        print('Pagina di accesso verificata via HTTPS tramite DNS pubblico. '
              'Il DNS o la connessione locale possono essere ancora in ritardo. '
              'Prova il link dal telefono; il controllo continuerà.', flush=True)
    elif verified:
        print('\nIl link non risponde più via HTTPS. Il tunnel resta acceso con lo stesso '
              f'indirizzo e il controllo continua: https://{host}/', flush=True)
    elif fixed:
        print(f'\nhttps://{host}/ non è ancora raggiungibile: continuo a provare. '
              'La prima volta DNS e certificato possono richiedere un po’ di tempo.', flush=True)
    else:
        print('\nIl link non è ancora raggiungibile via HTTPS: continuo a provare. '
              'Non condividerlo ancora, potrebbe essere sostituito.', flush=True)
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
    parser.add_argument(
        '--prova-link', type=int, default=LINK_TRIAL, metavar='SECONDI',
        help='Secondi concessi al link per diventare raggiungibile prima di aprire un '
             'tunnel nuovo (predefinito: %(default)s).')
    parser.add_argument(
        '--configura-dominio', metavar='DOMINIO',
        help='Collega una volta sola un dominio gestito da Cloudflare ed esce.')
    parser.add_argument(
        '--rapido', action='store_true',
        help='Usa un indirizzo temporaneo anche se è stato configurato un dominio.')
    args = parser.parse_args(argv)
    args.host = None
    if args.prova_link < 10:
        parser.error('--prova-link deve essere almeno 10')
    return args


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
    members = active_members().values('user').distinct().count()  # chi è in più leghe conta una volta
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


@contextmanager
def deferred_stop():
    """Rimanda Ctrl+C e simili alla fine del blocco.

    Non basta una maschera dei segnali: il kernel li consegnerebbe a un altro
    thread, e i processi avviati nel blocco la erediterebbero.
    """
    received = []
    previous = {sig: signal.signal(sig, lambda signum, frame: received.append(signum))
                for sig in STOP_SIGNALS}
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        if received:
            signal.raise_signal(received[0])


def start_child(children, *args, **kwargs):
    """Avvia e registra il processo senza che un arresto possa perderlo."""
    with deferred_stop():
        child = subprocess.Popen(*args, **kwargs)
        children.append(child)
    return child


def stop_all(children):
    with deferred_stop():
        while children:  # ordine di avvio: prima il tunnel, poi il server
            stop_process(children[0])
            children.pop(0)


def on_signal(signum, frame):
    # Un secondo Ctrl+C non deve interrompere l'arresto ordinato dei figli.
    for sig in STOP_SIGNALS:
        signal.signal(sig, signal.SIG_IGN)
    raise Stop


def fail(message):
    print(message, file=sys.stderr, flush=True)
    return 2


def run(args, db, cloudflared):
    """Apre tunnel finché un link funziona, poi serve su quello fino all'arresto."""
    children = []
    try:
        return keep_trying(args, db, cloudflared, children)
    finally:
        stop_all(children)  # rete di sicurezza se l'arresto arriva durante un cambio


def keep_trying(args, db, cloudflared, children):
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return serve_tunnel(args, db, cloudflared, children)
        except RateLimited:
            return fail('\n' + rate_limit_message(rate_limit_seconds(), datetime.now()))
        except LinkUnreachable:
            pause = RETRY_PAUSE
            print('\nIl link non è mai stato raggiungibile nel tempo di prova: tunnel chiuso.',
                  flush=True)
        except TunnelFailed as error:
            # Al primo avvio un errore va mostrato subito (per esempio rete assente).
            if attempt == 1:
                return fail(str(error))
            pause = FAILURE_PAUSE
            print(f'\n{error}', flush=True)
        if attempt < MAX_ATTEMPTS:
            print(f'Apro un tunnel nuovo tra {pause} s '
                  f'(tentativo {attempt + 1} di {MAX_ATTEMPTS}).', flush=True)
            time.sleep(pause)
    return fail(f'\nNessun link funzionante in {MAX_ATTEMPTS} tentativi: mi fermo, perché insistere '
                'può far scattare il blocco di Cloudflare. Riprova più tardi.')


def serve_tunnel(args, db, cloudflared, children):
    """Un solo tunnel: solleva LinkUnreachable se il link non funziona mai."""
    with ExitStack() as cleanup:
        workdir = Path(cleanup.enter_context(tempfile.TemporaryDirectory(prefix='f1-tunnel-')))
        listener = cleanup.enter_context(socket.socket())
        listener.bind(('127.0.0.1', 0))
        listener.listen(64)
        port = listener.getsockname()[1]
        log_path = workdir / 'cloudflared.log'
        pidfile = workdir / 'cloudflared.pid'
        log = cleanup.enter_context(log_path.open('w'))
        cleanup.callback(stop_all, children)

        print('Apro il tunnel…', flush=True)
        # Sessione separata: Ctrl+C arriva solo a questo script, che ferma
        # i figli nell'ordine giusto (prima il tunnel, poi il server).
        tunnel = start_child(
            children, tunnel_command(args, cloudflared, workdir, pidfile, port),
            stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
        )
        host = wait_for_tunnel(tunnel, log_path, pidfile, args.attesa, args.host)

        server = start_child(
            children, server_command(listener.fileno(), args.workers), pass_fds=(listener.fileno(),),
            env=server_env(host, db, workdir), cwd=PROJECT, start_new_session=True,
        )
        listener.close()
        if not server_ready(port, host, server):
            return fail('Il server non risponde: vedi i messaggi di gunicorn qui sopra.')

        print(f'\nVerifico il link HTTPS: https://{host}/', flush=True)
        print('Comunica le credenziali a ciascun amico in privato, separatamente.', flush=True)
        print(f'Database del gruppo: {db}', flush=True)
        print(("L'indirizzo è sempre lo stesso." if args.host else
               "L'indirizzo cambia a ogni nuovo tunnel.")
              + ' Ctrl+C per fermare tunnel e server.\n', flush=True)
        last_status = object()
        verified = False
        next_probe = time.monotonic()
        # Un dominio fisso non si sostituisce: si continua a provare.
        trial_end = float('inf') if args.host else next_probe + args.prova_link
        probe_worker = None
        probe_result = []

        def check_link():
            probe_result.append(probe_tunnel(host))

        while True:
            if server.poll() is not None:
                return fail('Il server si è fermato: chiudo il tunnel.')
            if tunnel.poll() is not None:
                tail = log_path.read_text(errors='replace')[-1500:]
                message = f'Il tunnel si è chiuso: fermo il server.\n{tail}'
                if not verified:
                    raise TunnelFailed(message)
                return fail(message)
            now = time.monotonic()
            if probe_worker is None and now >= next_probe:
                probe_result.clear()
                probe_worker = threading.Thread(target=check_link, daemon=True)
                probe_started, probe_deadline = now, now + PROBE_DEADLINE
                probe_worker.start()
            if probe_worker is not None and not probe_worker.is_alive():
                status = probe_result[0] if probe_result else None
                if status != last_status:
                    print_tunnel_status(host, status, verified, bool(args.host))
                    last_status = status
                verified = verified or status is not None
                interval = HEALTHY_PROBE_INTERVAL if status == 'local' else PROBE_INTERVAL
                next_probe = now + interval
                if not verified:
                    # L'ultimo controllo parte sempre alla scadenza della prova.
                    next_probe = min(next_probe, max(now, trial_end))
                probe_worker = None
            elif probe_worker is not None and now >= probe_deadline and last_status is not None:
                # Nessun secondo worker durante un controllo lento. Il monitor
                # dei figli e Ctrl+C restano reattivi anche in questo caso.
                print_tunnel_status(host, None, verified, bool(args.host))
                last_status = None
            # Un controllo in corso può ancora riuscire: si aspetta il suo esito,
            # ma non oltre PROBE_DEADLINE. Dopo la verifica il link non cambia più.
            if not verified and now >= trial_end and (
                    probe_started >= trial_end if probe_worker is None else now >= probe_deadline):
                raise LinkUnreachable
            time.sleep(1)


def main(argv=None):
    args = parse_args(argv)
    if args.configura_dominio:
        os.umask(0o077)
        cloudflared = find_cloudflared(args.cloudflared)
        if not cloudflared:
            return fail('cloudflared non trovato: indica il percorso con --cloudflared.')
        return configure_domain(cloudflared, args.configura_dominio)
    args.host = None if args.rapido else saved_domain()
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

    # Con nohup SIGHUP è già ignorato e deve restarlo.
    previous = {sig: signal.signal(sig, on_signal) for sig in STOP_SIGNALS
                if signal.getsignal(sig) != signal.SIG_IGN}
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
