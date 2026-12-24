import importlib
import importlib.util
import json
import os
import re
import signal
import ssl
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, SimpleTestCase, TestCase, override_settings

from game.models import League, Membership, Season
from game.tunnel_login import MAX_ATTEMPTS, retry_after

HOST = 'prova-tunnel-finto.trycloudflare.com'
PROJECT = Path(settings.BASE_DIR)


def tunnel_settings(**env):
    """Importa config.settings_tunnel con le variabili date, senza toccare os.environ."""
    base = {'F1_TUNNEL_HOST': HOST, 'F1_GRUPPO_DB': '/tmp/gruppo-prova-non-creato.sqlite3'}
    base.update(env)
    clean = {k: v for k, v in os.environ.items()
             if k not in ('F1_TUNNEL_HOST', 'F1_GRUPPO_DB', 'F1_TUNNEL_STATE_DIR', 'DEMO_SQLITE_PATH')}
    clean.update({k: v for k, v in base.items() if v is not None})
    with mock.patch.dict(os.environ, clean, clear=True):
        import config.settings_tunnel as module
        return importlib.reload(module)


def load_run_tunnel():
    spec = importlib.util.spec_from_file_location(
        'run_tunnel', PROJECT / 'scripts' / 'run_tunnel.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SECURITY_NAMES = [
    'DEBUG', 'ALLOWED_HOSTS', 'CSRF_TRUSTED_ORIGINS', 'SECURE_PROXY_SSL_HEADER',
    'SECURE_SSL_REDIRECT', 'SESSION_COOKIE_SECURE', 'CSRF_COOKIE_SECURE',
    'SECURE_HSTS_SECONDS', 'SECURE_HSTS_INCLUDE_SUBDOMAINS',
    'LANGUAGE_COOKIE_SECURE', 'MIDDLEWARE',
]


class TunnelSettingsTests(TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.module = tunnel_settings(F1_TUNNEL_STATE_DIR=directory)
        self.secure = override_settings(
            TUNNEL_LOGIN_DB=self.module.TUNNEL_LOGIN_DB,
            **{name: getattr(self.module, name) for name in SECURITY_NAMES})
        self.secure.enable()
        self.addCleanup(self.secure.disable)

    def test_values(self):
        module = self.module
        self.assertFalse(module.DEBUG)
        self.assertEqual(module.ALLOWED_HOSTS, [HOST])
        self.assertEqual(module.CSRF_TRUSTED_ORIGINS, [f'https://{HOST}'])
        self.assertTrue(module.SESSION_COOKIE_SECURE and module.CSRF_COOKIE_SECURE)
        self.assertTrue(module.LANGUAGE_COOKIE_SECURE)
        self.assertTrue(module.SECURE_SSL_REDIRECT)
        self.assertEqual(module.SECURE_PROXY_SSL_HEADER, ('HTTP_X_FORWARDED_PROTO', 'https'))
        self.assertEqual(Path(module.DATABASES['default']['NAME']).name,
                         'gruppo-prova-non-creato.sqlite3')
        self.assertEqual(module.SECRET_KEY, settings.SECRET_KEY)

    def test_default_database_is_group_file(self):
        module = tunnel_settings(F1_GRUPPO_DB=None)
        self.assertEqual(module.DATABASES['default']['NAME'], PROJECT / 'gruppo.sqlite3')

    def test_pgdatabase_ignored(self):
        module = tunnel_settings(PGDATABASE='altro')
        self.assertEqual(module.DATABASES['default']['ENGINE'], 'django.db.backends.sqlite3')

    def test_no_host_accepts_nothing(self):
        module = tunnel_settings(F1_TUNNEL_HOST=None)
        self.assertEqual(module.ALLOWED_HOSTS, [])
        self.assertEqual(module.CSRF_TRUSTED_ORIGINS, [])

    def test_rejects_bad_host_and_demo_database(self):
        for host in ['https://x.trycloudflare.com', 'x.trycloudflare.com:443', '*', 'a b']:
            with self.subTest(host=host), self.assertRaises(ImproperlyConfigured):
                tunnel_settings(F1_TUNNEL_HOST=host)
        for name in ['demo.sqlite3', 'demo-prova-locale.sqlite3', 'Demo-1.sqlite3']:
            with self.subTest(db=name), self.assertRaises(ImproperlyConfigured):
                tunnel_settings(F1_GRUPPO_DB=str(PROJECT / name))
        with self.assertRaises(ImproperlyConfigured):
            tunnel_settings(F1_GRUPPO_DB='/tmp/qualsiasi.sqlite3',
                            DEMO_SQLITE_PATH='/tmp/qualsiasi.sqlite3')

    def test_foreign_host_rejected(self):
        client = Client()
        for host in ['evil.example.com', 'altro.trycloudflare.com', '127.0.0.1', 'localhost']:
            with self.subTest(host=host):
                response = client.get('/login/', HTTP_HOST=host, HTTP_X_FORWARDED_PROTO='https')
                self.assertEqual(response.status_code, 400)

    def test_tunnel_host_over_https(self):
        client = Client()
        response = client.get('/login/', HTTP_HOST=HOST)
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response['Location'], f'https://{HOST}/login/')
        response = client.get('/login/', HTTP_HOST=HOST, HTTP_X_FORWARDED_PROTO='https')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Strict-Transport-Security', response)
        self.assertTrue(response.cookies['csrftoken']['secure'])

    @mock.patch('game.tunnel_login.retry_after', return_value=30)
    def test_tunnel_respects_language_cookie_for_limit_message(self, limit):
        headers = {'HTTP_HOST': HOST, 'HTTP_X_FORWARDED_PROTO': 'https'}
        response = self.client.post('/lingua/', {'language': 'en', 'next': '/login/'}, **headers)
        self.assertTrue(response.cookies[settings.LANGUAGE_COOKIE_NAME]['secure'])
        limit.assert_not_called()
        response = self.client.post('/login/', **headers)
        self.assertContains(response, 'Too many sign-in attempts', status_code=429)

    def test_login_with_csrf_over_tunnel(self):
        user = get_user_model().objects.create_user('carla', password='una-password-lunga-9')
        Membership.objects.create(user=user, league=League.objects.create(name='G'))
        client = Client(enforce_csrf_checks=True)
        headers = {'HTTP_HOST': HOST, 'HTTP_X_FORWARDED_PROTO': 'https'}
        client.get('/login/', **headers)
        token = client.cookies['csrftoken'].value
        response = client.post('/login/', {
            'username': 'carla', 'password': 'una-password-lunga-9',
            'csrfmiddlewaretoken': token,
        }, HTTP_REFERER=f'https://{HOST}/login/', **headers)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.cookies['sessionid']['secure'])
        # Origine diversa dal tunnel: respinta dal controllo CSRF.
        other = Client(enforce_csrf_checks=True)
        other.get('/login/', **headers)
        response = other.post('/login/', {
            'username': 'carla', 'password': 'una-password-lunga-9',
            'csrfmiddlewaretoken': other.cookies['csrftoken'].value,
        }, HTTP_ORIGIN='https://evil.example.com', **headers)
        self.assertEqual(response.status_code, 403)

    @mock.patch('game.tunnel_login.time')
    def test_limit_is_shared_by_clients_at_same_ip_and_expires(self, clock):
        clock.return_value = 100
        headers = {'HTTP_HOST': HOST, 'HTTP_X_FORWARDED_PROTO': 'https',
                   'HTTP_CF_CONNECTING_IP': '192.0.2.4'}
        for _ in range(12):
            self.assertEqual(self.client.post('/login/', **headers).status_code, 200)
        clock.return_value = 115
        blocked = Client().post('/login/', HTTP_X_FORWARDED_FOR='192.0.2.8', **headers)
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked['Retry-After'], '45')
        self.assertIn('no-store', blocked['Cache-Control'])
        self.assertEqual(self.client.get('/login/', **headers).status_code, 200)
        other = {**headers, 'HTTP_CF_CONNECTING_IP': '192.0.2.9'}
        self.assertEqual(self.client.post('/login/', **other).status_code, 200)
        clock.return_value = 160
        self.assertEqual(self.client.post('/login/', **headers).status_code, 200)

    @mock.patch('game.tunnel_login.retry_after', return_value=0)
    def test_only_local_proxy_can_supply_client_ip(self, limit):
        headers = {'HTTP_HOST': HOST, 'HTTP_X_FORWARDED_PROTO': 'https'}
        for peer, header, expected in (
            ('127.0.0.1', '2001:0db8::1', '2001:db8::1'),
            ('127.0.0.1', 'invalid', '127.0.0.1'),
            ('192.0.2.5', '192.0.2.6', '192.0.2.5'),
        ):
            self.client.post('/login/', REMOTE_ADDR=peer, HTTP_CF_CONNECTING_IP=header, **headers)
            limit.assert_called_with(expected)

    def test_concurrent_requests_share_a_single_limit(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(retry_after, ['192.0.2.2'] * (MAX_ATTEMPTS + 8)))
        self.assertEqual(results.count(0), MAX_ATTEMPTS)
        self.assertNotIn(b'192.0.2.2', settings.TUNNEL_LOGIN_DB.read_bytes())

    def test_unavailable_limit_blocks_login_without_affecting_other_views(self):
        headers = {'HTTP_HOST': HOST, 'HTTP_X_FORWARDED_PROTO': 'https'}
        with self.settings(TUNNEL_LOGIN_DB=settings.TUNNEL_LOGIN_DB.parent):
            result = self.client.post('/login/', **headers)
            self.assertEqual(result.status_code, 503)
            self.assertIn('Retry-After', result)
            self.assertEqual(self.client.post('/logout/', **headers).status_code, 302)


class StaticFilesTests(SimpleTestCase):
    """L'involucro WSGI serve solo i file dell'elenco, all'host del tunnel e in HTTPS."""

    def setUp(self):
        module = tunnel_settings()
        self.secure = override_settings(
            **{name: getattr(module, name) for name in SECURITY_NAMES})
        self.secure.enable()
        self.addCleanup(self.secure.disable)
        with mock.patch.dict(os.environ, {'F1_TUNNEL_HOST': HOST}):
            import config.wsgi_tunnel as wsgi
        self.wsgi = wsgi
        self.fallback = mock.Mock(return_value=[b'django'])
        self.app = wsgi.StaticFiles(self.fallback, wsgi.static_catalogue())

    def call(self, path, host=HOST, proto='https', method='GET'):
        status = {}

        def start_response(code, headers):
            status['code'], status['headers'] = code, dict(headers)

        body = b''.join(self.app({
            'PATH_INFO': path, 'HTTP_HOST': host, 'REQUEST_METHOD': method,
            'HTTP_X_FORWARDED_PROTO': proto,
        }, start_response))
        return status, body

    def test_serves_known_file(self):
        status, body = self.call('/static/game/style.css')
        self.assertEqual(status['code'], '200 OK')
        self.assertTrue(status['headers']['Content-Type'].startswith('text/css'))
        self.assertEqual(status['headers']['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(body, (PROJECT / 'game/static/game/style.css').read_bytes())
        self.fallback.assert_not_called()

    def test_everything_else_goes_to_django(self):
        for path, host, proto in [
            ('/static/game/../../../config/settings.py', HOST, 'https'),
            ('/static/../.secret', HOST, 'https'),
            ('/static/game/inesistente.css', HOST, 'https'),
            ('/static/game/style.css', 'evil.example.com', 'https'),
            ('/static/game/style.css', HOST, 'http'),
        ]:
            with self.subTest(path=path, host=host, proto=proto):
                self.fallback.reset_mock()
                status, body = self.call(path, host, proto)
                self.assertEqual(body, b'django')
                self.fallback.assert_called_once()

    def test_only_get_and_head(self):
        status, body = self.call('/static/game/style.css', method='HEAD')
        self.assertEqual((status['code'], body), ('200 OK', b''))
        status, body = self.call('/static/game/style.css', method='POST')
        self.assertEqual(status['code'], '405 Method Not Allowed')


PASSWORD = re.compile(r'\(mostrata solo ora\): (\S+)')


class GiocatoriCommandTests(TestCase):
    def run_command(self, *args):
        out = StringIO()
        call_command('giocatori', *args, stdout=out)
        return out.getvalue()

    def password(self, output):
        match = PASSWORD.search(output)
        self.assertIsNotNone(match, output)
        return match[1]

    def test_add_creates_group_season_and_member(self):
        output = self.run_command('aggiungi', 'carla', '--stagione', '2027')
        password = self.password(output)
        self.assertGreaterEqual(len(password), 16)
        user = get_user_model().objects.get(username='carla')
        self.assertTrue(user.check_password(password))
        self.assertEqual(League.objects.get().name, 'Tra amici')
        self.assertEqual(list(Season.objects.values_list('year', flat=True)), [2027])
        member = Membership.objects.get(user=user)
        self.assertFalse(member.manager)
        self.assertTrue(member.active)
        # Il login dell'app accetta il nuovo iscritto.
        self.assertTrue(self.client.login(username='carla', password=password))

    def test_manager_and_existing_group(self):
        League.objects.create(name='Gruppo esistente')
        Season.objects.create(year=2026, archived=True)
        Season.objects.create(year=2027)
        self.run_command('aggiungi', 'dario', '--gestore')
        self.assertEqual(League.objects.count(), 1)
        self.assertEqual(Season.objects.count(), 2)
        member = Membership.objects.get(user__username='dario')
        self.assertTrue(member.manager)
        self.assertEqual(member.league.name, 'Gruppo esistente')
        output = self.run_command('aggiungi', 'dario', '--giocatore')
        self.assertNotIn('mostrata solo ora', output)
        member.refresh_from_db()
        self.assertFalse(member.manager)

    def test_passwords_unique_and_reset(self):
        first = self.password(self.run_command('aggiungi', 'carla'))
        second = self.password(self.run_command('aggiungi', 'dario'))
        self.assertNotEqual(first, second)
        again = self.run_command('aggiungi', 'carla')
        self.assertNotIn('mostrata solo ora', again)
        self.assertTrue(self.client.login(username='carla', password=first))
        new = self.password(self.run_command('reimposta', 'carla'))
        self.assertNotEqual(new, first)
        user = get_user_model().objects.get(username='carla')
        self.assertFalse(user.check_password(first))
        self.assertTrue(user.check_password(new))
        self.assertNotIn(new, user.password)
        self.assertNotIn(first, self.run_command('elenco'))
        self.assertNotIn(new, self.run_command('elenco'))
        self.assertRedirects(self.client.get('/account/'), '/login/?next=/account/')

    def test_list_without_passwords_and_deactivate(self):
        password = self.password(self.run_command('aggiungi', 'carla', '--gestore'))
        self.run_command('aggiungi', 'dario')
        self.run_command('disattiva', 'dario')
        output = self.run_command('elenco')
        self.assertIn('carla: gestore, attivo', output)
        self.assertIn('dario: giocatore, disattivato', output)
        self.assertNotIn(password, output)
        self.assertNotIn('pbkdf2', output)
        self.assertFalse(Membership.objects.get(user__username='dario').active)

    def test_never_creates_demo_accounts(self):
        self.run_command('aggiungi', 'carla')
        self.run_command('elenco')
        names = set(get_user_model().objects.values_list('username', flat=True))
        self.assertEqual(names, {'carla'})

    def test_historical_account_requires_explicit_activation(self):
        self.run_command('aggiungi', 'carla')
        user = get_user_model().objects.create_user('storico')
        member = Membership.objects.create(user=user, league=League.objects.get(), historical_only=True)
        self.assertIn('storico: giocatore, solo storico', self.run_command('elenco'))
        with self.assertRaises(CommandError):
            self.run_command('reimposta', 'storico')
        password = self.password(self.run_command('aggiungi', 'storico'))
        member.refresh_from_db()
        user.refresh_from_db()
        self.assertFalse(member.historical_only)
        self.assertTrue(user.check_password(password))

    def test_refuses_demo_database(self):
        call_command('demo', stdout=StringIO())
        with self.assertRaisesMessage(CommandError, 'Database demo rifiutato'):
            self.run_command('aggiungi', 'carla')
        self.assertFalse(get_user_model().objects.filter(username='carla').exists())

    def test_errors(self):
        with self.assertRaises(CommandError):
            self.run_command('reimposta', 'nessuno')
        with self.assertRaises(CommandError):
            self.run_command('aggiungi', 'nome con spazi')


class RunTunnelScriptTests(SimpleTestCase):
    def setUp(self):
        self.script = load_run_tunnel()

    def test_demo_database_names_refused(self):
        for name in ['demo.sqlite3', 'demo-prova-locale.sqlite3', 'demo-1766.sqlite3']:
            with self.subTest(name=name):
                self.assertIsNotNone(self.script.demo_reason(PROJECT / name))
        self.assertIsNone(self.script.demo_reason(PROJECT / 'gruppo.sqlite3'))
        with mock.patch.dict(os.environ, {'DEMO_SQLITE_PATH': '/tmp/x/partita.sqlite3'}):
            self.assertIsNotNone(self.script.demo_reason('/tmp/x/partita.sqlite3'))

    def test_main_refuses_demo_before_starting_anything(self):
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(self.script.subprocess, 'Popen') as popen, \
                mock.patch.object(self.script, 'prepare_database') as prepare, \
                mock.patch('sys.stderr', new_callable=StringIO) as err:
            code = self.script.main(['--db', str(Path(directory) / 'demo.sqlite3'),
                                     '--cloudflared', '/bin/true'])
        self.assertEqual(code, 2)
        self.assertIn('Database rifiutato', err.getvalue())
        popen.assert_not_called()
        prepare.assert_not_called()

    def test_tunnel_url_from_log(self):
        log = (
            'ERR failed to request quick Tunnel: Post "https://api.trycloudflare.com/tunnel"\n'
            '|  https://brave-lion-river-42.trycloudflare.com                              |\n'
        )
        self.assertEqual(self.script.tunnel_host(log), 'brave-lion-river-42.trycloudflare.com')
        self.assertIsNone(self.script.tunnel_host('https://api.trycloudflare.com/tunnel'))

    def test_waits_for_connection_after_url_and_accepts_pidfile_or_log(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        log, pidfile = work / 'log', work / 'pid'
        tunnel = mock.Mock()
        tunnel.poll.return_value = None
        log.write_text(f'https://{HOST}/')
        with self.assertRaisesRegex(RuntimeError, 'entro 0 secondi'):
            self.script.wait_for_tunnel(tunnel, log, pidfile, 0)
        with mock.patch.object(self.script.time, 'sleep', side_effect=lambda _: pidfile.touch()):
            self.assertEqual(self.script.wait_for_tunnel(tunnel, log, pidfile, 2), HOST)
        log.write_text(f'https://{HOST}/\nINF Registered tunnel connection')
        self.assertEqual(self.script.wait_for_tunnel(tunnel, log, work / 'missing', 0), HOST)

    def test_cloudflare_429_stops_tunnel_without_announcing_link(self):
        tunnel = mock.Mock()
        tunnel.poll.return_value = None

        def fake_cloudflared(command, *, stdout, **kwargs):
            stdout.write('ERR failed to request quick Tunnel: status code: 429\n')
            stdout.flush()
            return tunnel

        with mock.patch.object(self.script.socket, 'socket'), \
                mock.patch.object(self.script.subprocess, 'Popen', side_effect=fake_cloudflared) as popen, \
                mock.patch('sys.stderr', new_callable=StringIO) as err, \
                mock.patch('sys.stdout', new_callable=StringIO) as out:
            with mock.patch.object(self.script, 'rate_limit_seconds', return_value=None):
                code = self.script.run(self.script.parse_args([]), Path('prova.sqlite3'), 'fake')
        self.assertEqual(code, 2)
        self.assertIn('HTTP 429', err.getvalue())
        self.assertNotIn('Link di invito', out.getvalue())
        popen.assert_called_once()
        tunnel.terminate.assert_called_once()
        tunnel.wait.assert_called_once()

    def test_dns_check_is_bounded_and_recovers(self):
        with mock.patch.object(self.script.socket, 'getaddrinfo', side_effect=OSError):
            self.assertFalse(self.script.dns_ready(HOST, timeout=0.01))
        with mock.patch.object(self.script.socket, 'getaddrinfo', return_value=[mock.sentinel.address]):
            self.assertTrue(self.script.dns_ready(HOST, timeout=1))

    def test_pinned_https_preserves_hostname_and_certificate_validation(self):
        destination = '203.0.113.10'
        with mock.patch.object(self.script.socket, 'create_connection') as connect, \
                mock.patch.object(ssl.SSLContext, 'wrap_socket') as wrap:
            connection = self.script.PinnedHTTPSConnection(HOST, destination, timeout=2)
            self.assertEqual(connection.host, HOST)
            self.assertTrue(connection._context.check_hostname)
            self.assertEqual(connection._context.verify_mode, ssl.CERT_REQUIRED)
            connection.request('GET', '/login/')
        self.assertEqual(connect.call_args.args[0], (destination, 443))
        self.assertEqual(wrap.call_args.kwargs['server_hostname'], HOST)
        wire = b''.join(call.args[0] for call in wrap.return_value.sendall.call_args_list)
        self.assertIn(f'Host: {HOST}\r\n'.encode(), wire)
        self.assertIn(b'GET /login/ HTTP/1.1', wire)

    def test_https_requires_login_from_origin(self):
        login = b'<input id="id_username"><input id="id_password">'
        for status, body, expected in [
            (200, login, True),
            (200, b'<html>Cloudflare interstitial</html>', False),
            (302, login, False),
            (502, login, False),
            (530, login, False),
        ]:
            with self.subTest(status=status, body=body), \
                    mock.patch.object(self.script, 'PinnedHTTPSConnection') as constructor:
                connection = constructor.return_value
                response = connection.getresponse.return_value
                response.status = status
                response.read.return_value = body
                self.assertEqual(self.script.https_ready(HOST, ['203.0.113.10']), expected)
                self.assertEqual(connection.request.call_args.args[:2], ('GET', '/login/'))
                connection.close.assert_called_once()

    def test_https_rejects_bad_certificate_and_can_try_another_address(self):
        bad, good = mock.Mock(), mock.Mock()
        bad.request.side_effect = ssl.SSLCertVerificationError('hostname mismatch')
        good.getresponse.return_value.status = 200
        good.getresponse.return_value.read.return_value = (
            b'<input id="id_username"><input id="id_password">')
        with mock.patch.object(self.script, 'PinnedHTTPSConnection',
                               side_effect=[bad, good]) as constructor:
            self.assertTrue(self.script.https_ready(HOST, ['203.0.113.10', '203.0.113.11']))
        self.assertEqual(constructor.call_count, 2)
        bad.close.assert_called_once()
        good.close.assert_called_once()
        with mock.patch.object(self.script, 'PinnedHTTPSConnection', return_value=bad):
            self.assertFalse(self.script.https_ready(HOST, ['203.0.113.10']))

    def test_probe_uses_public_resolver_when_local_dns_is_stale(self):
        public = ['203.0.113.10']
        with mock.patch.object(self.script, 'local_addresses', return_value=[]), \
                mock.patch.object(self.script, 'public_addresses', return_value=public) as resolve, \
                mock.patch.object(self.script, 'https_ready',
                                  side_effect=lambda host, ips: bool(ips)) as https:
            self.assertEqual(self.script.probe_tunnel(HOST), 'public')
        resolve.assert_called_once_with(HOST)
        https.assert_any_call(HOST, public)

    def test_probe_prefers_working_local_dns_and_rejects_unreachable_public_dns(self):
        with mock.patch.object(self.script, 'local_addresses', return_value=['203.0.113.10']), \
                mock.patch.object(self.script, 'public_addresses', return_value=['203.0.113.11']) as resolve, \
                mock.patch.object(self.script, 'https_ready', return_value=True) as https:
            self.assertEqual(self.script.probe_tunnel(HOST), 'local')
            resolve.assert_not_called()
            https.return_value = False
            self.assertIsNone(self.script.probe_tunnel(HOST))
            resolve.assert_called_once_with(HOST)

    def test_dns_resolution_alone_does_not_make_http_502_invitable(self):
        with mock.patch.object(self.script, 'local_addresses', return_value=['104.16.0.1']), \
                mock.patch.object(self.script, 'public_addresses', return_value=['104.16.0.2']), \
                mock.patch.object(self.script, 'PinnedHTTPSConnection') as constructor:
            constructor.return_value.getresponse.return_value.status = 502
            status = self.script.probe_tunnel(HOST)
        self.assertIsNone(status)
        self.assertEqual(constructor.call_count, 2)
        with mock.patch('sys.stdout', new_callable=StringIO) as out:
            self.script.print_tunnel_status(HOST, status)
        self.assertIn('Link da verificare', out.getvalue())
        self.assertNotIn('Link di invito', out.getvalue())

    def test_public_dns_falls_back_to_second_resolver_and_filters_bad_answers(self):
        first, second = mock.Mock(), mock.Mock()
        first.getresponse.return_value.status = 200
        first.getresponse.return_value.read.return_value = b'{"Status":3}'
        second.getresponse.return_value.status = 200
        second.getresponse.return_value.read.return_value = json.dumps({
            'Status': 0,
            'Answer': [
                {'type': 5, 'data': 'edge.example.'},
                {'type': 1, 'data': '104.16.0.1'},
                {'type': 1, 'data': '127.0.0.1'},
                {'type': 1, 'data': 'invalid'},
                {'type': 1, 'data': '104.16.0.2'},
            ],
        }).encode()
        with mock.patch.object(self.script, 'PinnedHTTPSConnection',
                               side_effect=[first, second]) as constructor:
            self.assertEqual(self.script.public_addresses(HOST), ['104.16.0.1', '104.16.0.2'])
        self.assertEqual(constructor.call_count, 2)
        self.assertEqual(constructor.call_args_list[0].args[:2], ('cloudflare-dns.com', '1.1.1.1'))
        self.assertEqual(constructor.call_args_list[1].args[:2], ('dns.google', '8.8.8.8'))
        for connection in (first, second):
            self.assertIn(HOST, connection.request.call_args.args[1])
            connection.close.assert_called_once()

    def test_public_dns_does_not_accept_http_errors_or_malformed_json(self):
        first, second = mock.Mock(), mock.Mock()
        first.getresponse.return_value.status = 503
        first.getresponse.return_value.read.return_value = b'{"Status":0}'
        second.getresponse.return_value.status = 200
        second.getresponse.return_value.read.return_value = b'<!DOCTYPE html>'
        with mock.patch.object(self.script, 'PinnedHTTPSConnection', side_effect=[first, second]):
            self.assertEqual(self.script.public_addresses(HOST), [])
        first.close.assert_called_once()
        second.close.assert_called_once()

    def test_monitor_reports_recovery_without_restart_or_rotating_link(self):
        tunnel, server = mock.Mock(), mock.Mock()
        tunnel.poll.return_value = None
        server.poll.return_value = None
        elapsed = 0

        def sleep(seconds):
            nonlocal elapsed
            elapsed += seconds
            if elapsed > self.script.PROBE_INTERVAL * 2 + self.script.HEALTHY_PROBE_INTERVAL:
                raise self.script.Stop

        def instant_worker(*, target, daemon):
            worker = mock.Mock()
            worker.start.side_effect = target
            worker.is_alive.return_value = False
            return worker

        with mock.patch.object(self.script.socket, 'socket'), \
                mock.patch.object(self.script.subprocess, 'Popen',
                                  side_effect=[tunnel, server]) as popen, \
                mock.patch.object(self.script, 'wait_for_tunnel', return_value=HOST), \
                mock.patch.object(self.script, 'server_ready', return_value=True), \
                mock.patch.object(self.script, 'probe_tunnel',
                                  side_effect=[None, 'public', 'local', 'local', 'local']) as probe, \
                mock.patch.object(self.script.threading, 'Thread', side_effect=instant_worker), \
                mock.patch.object(self.script.time, 'monotonic', side_effect=lambda: elapsed), \
                mock.patch.object(self.script.time, 'sleep', side_effect=sleep), \
                mock.patch('sys.stdout', new_callable=StringIO) as out:
            with self.assertRaises(self.script.Stop):
                self.script.run(self.script.parse_args([]), Path('prova.sqlite3'), 'fake')
        self.assertEqual(popen.call_count, 2)
        self.assertGreaterEqual(probe.call_count, 3)
        self.assertTrue(all(call.args == (HOST,) for call in probe.call_args_list))
        self.assertIn('Link da verificare', out.getvalue())
        self.assertEqual(out.getvalue().count('Link di invito'), 2)
        self.assertIn(f'https://{HOST}/', out.getvalue())
        tunnel.terminate.assert_called_once()
        server.terminate.assert_called_once()

    def test_slow_probe_reports_pending_and_does_not_prevent_child_cleanup(self):
        tunnel, server = mock.Mock(), mock.Mock()
        server.poll.return_value = None
        worker = mock.Mock()
        worker.is_alive.return_value = True
        elapsed = 0

        def sleep(seconds):
            nonlocal elapsed
            elapsed += seconds

        def tunnel_poll():
            return 1 if elapsed > self.script.PROBE_DEADLINE + self.script.PROBE_INTERVAL * 2 else None

        tunnel.poll.side_effect = tunnel_poll
        with mock.patch.object(self.script.socket, 'socket'), \
                mock.patch.object(self.script.subprocess, 'Popen',
                                  side_effect=[tunnel, server]) as popen, \
                mock.patch.object(self.script, 'wait_for_tunnel', return_value=HOST), \
                mock.patch.object(self.script, 'server_ready', return_value=True), \
                mock.patch.object(self.script.threading, 'Thread', return_value=worker) as thread, \
                mock.patch.object(self.script.time, 'monotonic', side_effect=lambda: elapsed), \
                mock.patch.object(self.script.time, 'sleep', side_effect=sleep), \
                mock.patch('sys.stdout', new_callable=StringIO) as out, \
                mock.patch('sys.stderr', new_callable=StringIO) as err:
            self.assertEqual(self.script.run(self.script.parse_args([]), Path('prova.sqlite3'), 'fake'), 2)
        self.assertEqual(popen.call_count, 2)
        thread.assert_called_once()
        self.assertEqual(out.getvalue().count('Link da verificare'), 1)
        self.assertNotIn('Link di invito', out.getvalue())
        self.assertIn('Il tunnel si è chiuso', err.getvalue())
        tunnel.terminate.assert_not_called()
        server.terminate.assert_called_once()

    def simulate_run(self, probes, stop_at, hosts, options=()):
        """Esegue run() con orologio finto; probes(host, secondi) decide l'esito."""
        elapsed, events, children = 0, [], []

        def sleep(seconds):
            nonlocal elapsed
            elapsed += seconds
            events.append(('sleep', seconds))
            if elapsed >= stop_at:
                raise self.script.Stop

        def popen(command, **kwargs):
            child = mock.Mock()
            child.poll.return_value = None
            child.terminate.side_effect = lambda: events.append(('stop', command[0]))
            children.append(child)
            events.append(('start', command[0]))
            return child

        def instant_worker(*args, target, **kwargs):
            worker = mock.Mock()
            worker.start.side_effect = target
            worker.is_alive.return_value = False
            return worker

        with mock.patch.object(self.script.socket, 'socket'), \
                mock.patch.object(self.script.subprocess, 'Popen', side_effect=popen), \
                mock.patch.object(self.script, 'wait_for_tunnel', side_effect=hosts), \
                mock.patch.object(self.script, 'server_ready', return_value=True), \
                mock.patch.object(self.script, 'server_command', return_value=['server']), \
                mock.patch.object(self.script, 'probe_tunnel',
                                  side_effect=lambda host: probes(host, elapsed)), \
                mock.patch.object(self.script.threading, 'Thread', side_effect=instant_worker), \
                mock.patch.object(self.script.time, 'monotonic', side_effect=lambda: elapsed), \
                mock.patch.object(self.script.time, 'sleep', side_effect=sleep), \
                mock.patch('sys.stdout', new_callable=StringIO) as out:
            with self.assertRaises(self.script.Stop):
                self.script.run(self.script.parse_args(list(options)), Path('prova.sqlite3'), 'tunnel')
        for child in children:
            child.terminate.assert_called_once()
        return out.getvalue(), [event for event in events if event[0] != 'sleep'], events

    def test_unreachable_link_opens_new_tunnel_after_stopping_the_old_one(self):
        other = 'secondo-tunnel.trycloudflare.com'
        out, processes, events = self.simulate_run(
            lambda host, now: 'public' if host == other else None, 1000, [HOST, other])
        self.assertEqual(processes, [
            ('start', 'tunnel'), ('start', 'server'), ('stop', 'tunnel'), ('stop', 'server'),
        ] * 2)
        restart = events.index(('stop', 'server'))
        self.assertEqual(events[restart + 1], ('sleep', self.script.RETRY_PAUSE))
        self.assertNotIn(f'Link di invito per gli amici iscritti: https://{HOST}/', out)
        self.assertEqual(out.count(f'Link di invito per gli amici iscritti: https://{other}/'), 1)

    def test_verified_link_is_never_replaced_even_after_long_outage(self):
        out, processes, _ = self.simulate_run(
            lambda host, now: 'local' if now < 30 else None, 5000, [HOST])
        self.assertEqual(processes.count(('start', 'tunnel')), 1)
        self.assertIn('non risponde più', out)

    def test_link_found_near_the_end_of_trial_is_kept(self):
        _, processes, _ = self.simulate_run(
            lambda host, now: 'public' if now >= 65 else None, 1000, [HOST],
            ['--prova-link', '70'])
        self.assertEqual(processes.count(('start', 'tunnel')), 1)

    def finish_run(self, outcomes):
        """Esegue run() con un esito per tentativo; restituisce codice, avvii, pause, errori."""
        with mock.patch.object(self.script, 'serve_tunnel', side_effect=outcomes) as serve, \
                mock.patch.object(self.script, 'rate_limit_seconds', return_value=3111) as limit, \
                mock.patch.object(self.script.time, 'sleep') as sleep, \
                mock.patch('sys.stdout', new_callable=StringIO), \
                mock.patch('sys.stderr', new_callable=StringIO) as err:
            code = self.script.run(self.script.parse_args([]), Path('prova.sqlite3'), 'fake')
        self.limit_requests = limit.call_count
        return code, serve.call_count, [c.args[0] for c in sleep.call_args_list], err.getvalue()

    def test_stops_after_three_failed_links(self):
        code, starts, pauses, err = self.finish_run([self.script.LinkUnreachable] * 4)
        self.assertEqual((code, starts, pauses), (2, 3, [1, 1]))
        self.assertIn('Nessun link funzionante in 3 tentativi', err)

    def test_connection_failures_count_as_attempts(self):
        failed = self.script.TunnelFailed('i/o timeout')
        self.assertEqual(self.finish_run([self.script.LinkUnreachable, failed, failed, failed])[:3],
                         (2, 3, [1, 5]))
        self.assertEqual(self.finish_run([failed])[:3], (2, 1, []))

    def test_rate_limit_stops_at_once_and_tells_when_to_retry(self):
        limited = self.script.RateLimited('429')
        code, starts, _, err = self.finish_run([self.script.LinkUnreachable, limited])
        self.assertEqual((code, starts, self.limit_requests), (2, 2, 1))
        self.assertRegex(err, r'Riprova dopo le \d\d:\d\d')

    def test_rate_limit_message_time(self):
        message = self.script.rate_limit_message
        self.assertIn('dopo le 17:36;', message(3111, datetime(2026, 12, 23, 16, 43, 15)))
        self.assertIn('dopo le 00:21 del 24/12;', message(3600, datetime(2026, 12, 23, 23, 20)))
        self.assertIn('almeno un’ora', message(None, datetime(2026, 12, 23, 16, 43)))

    def test_rate_limit_seconds_reads_retry_after(self):
        for status, header, expected in [
            (429, '3111', 3111), (429, None, None), (429, 'domani', None), (200, '5', None),
        ]:
            with self.subTest(status=status, header=header), \
                    mock.patch.object(self.script.http.client, 'HTTPSConnection') as connection:
                response = connection.return_value.getresponse.return_value
                response.status, response.getheader.return_value = status, header
                self.assertEqual(self.script.rate_limit_seconds(), expected)
                connection.return_value.close.assert_called_once()
        with mock.patch.object(self.script.http.client, 'HTTPSConnection') as connection:
            connection.return_value.request.side_effect = OSError
            self.assertIsNone(self.script.rate_limit_seconds())

    def fixed_domain(self, host='esempio.com'):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, content in (('DOMAIN_FILE', {'host': host}), ('DOMAIN_CREDENTIALS', {'TunnelID': 'abc'})):
            path = directory / name
            path.write_text(json.dumps(content))
            self.enterContext(mock.patch.object(self.script, name, path))
        return directory

    def test_fixed_domain_exposes_only_the_configured_host(self):
        directory = self.fixed_domain()
        args = self.script.parse_args([])
        args.host = self.script.saved_domain()
        command = self.script.tunnel_command(args, 'cf', directory, directory / 'pid', 1234)
        self.assertEqual(command[-1], 'run')
        self.assertNotIn('--url', command)
        self.assertEqual(json.loads((directory / 'cloudflared.yml').read_text())['ingress'], [
            {'hostname': 'esempio.com', 'service': 'http://127.0.0.1:1234'},
            {'service': 'http_status:404'}])

    def test_fixed_domain_is_never_rotated_while_unreachable(self):
        self.fixed_domain()
        parse = self.script.parse_args

        def with_host(argv):
            args = parse(argv)
            args.host = 'esempio.com'
            return args

        with mock.patch.object(self.script, 'parse_args', side_effect=with_host), \
                mock.patch.object(self.script, 'tunnel_command', return_value=['tunnel']):
            out, processes, _ = self.simulate_run(
                lambda host, now: 'local' if now > 1000 else None, 2000, ['esempio.com'])
        self.assertEqual(processes.count(('start', 'tunnel')), 1)
        self.assertNotIn('sostituito', out)
        self.assertIn('https://esempio.com/', out)

    def test_configure_domain_never_overwrites_dns_and_saves_only_on_success(self):
        directory = self.fixed_domain()
        self.script.DOMAIN_FILE.unlink()
        for code in (1, 0):
            with mock.patch.object(self.script.Path, 'home', return_value=directory), \
                    mock.patch.object(self.script.subprocess, 'run') as run, \
                    mock.patch('sys.stdout', new_callable=StringIO), \
                    mock.patch('sys.stderr', new_callable=StringIO):
                run.side_effect = lambda command: mock.Mock(returncode=code if 'route' in command else 0)
                result = self.script.configure_domain('cf', 'Esempio.com')
            self.assertEqual(result, 2 if code else 0)
            self.assertEqual(run.call_args.args[0], ['cf', 'tunnel', 'route', 'dns', 'abc', 'esempio.com'])
            self.assertEqual(self.script.saved_domain(), None if code else 'esempio.com')
        with mock.patch('sys.stderr', new_callable=StringIO):
            self.assertEqual(self.script.configure_domain('cf', 'https://esempio.com'), 2)

    def with_stop_handlers(self):
        for signum in self.script.STOP_SIGNALS:
            self.addCleanup(signal.signal, signum, signal.signal(signum, self.script.on_signal))
        # Un thread vivo può ricevere il segnale al posto di quello principale.
        done = threading.Event()
        worker = threading.Thread(target=done.wait, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 5)
        self.addCleanup(done.set)

    def test_stop_signal_during_cleanup_waits_for_every_child(self):
        self.with_stop_handlers()
        first, second = mock.Mock(), mock.Mock()
        first.poll.return_value = second.poll.return_value = None
        first.terminate.side_effect = lambda: os.kill(os.getpid(), signal.SIGTERM)
        with self.assertRaises(self.script.Stop):
            self.script.stop_all([first, second])
        second.terminate.assert_called_once()

    def test_stop_signal_during_start_registers_child_first(self):
        self.with_stop_handlers()
        child, children = mock.Mock(), []

        def popen(command):
            os.kill(os.getpid(), signal.SIGHUP)
            return child

        with mock.patch.object(self.script.subprocess, 'Popen', side_effect=popen), \
                self.assertRaises(self.script.Stop):
            self.script.start_child(children, ['tunnel'])
        self.assertEqual(children, [child])

    def test_local_resolver_timeout_does_not_block_tunnel(self):
        done = threading.Event()

        def blocked(*args, **kwargs):
            done.wait(3)
            return [(2, 1, 6, '', ('104.16.0.1', 443))]

        try:
            with mock.patch.object(self.script.socket, 'getaddrinfo',
                                   side_effect=blocked) as resolve:
                self.assertEqual(self.script.local_addresses(HOST, timeout=0.01), [])
                self.assertEqual(self.script.local_addresses(HOST, timeout=0.01), [])
                resolve.assert_called_once()
                done.set()
                self.assertEqual(self.script.local_addresses(HOST, timeout=1), ['104.16.0.1'])
                resolve.return_value = [(2, 1, 6, '', ('104.16.0.2', 443))]
                resolve.side_effect = None
                self.assertEqual(self.script.local_addresses(HOST, timeout=1), ['104.16.0.2'])
                self.assertEqual(resolve.call_count, 2)
        finally:
            done.set()

    def test_server_listens_only_on_inherited_local_socket(self):
        command = self.script.server_command(7, 2)
        self.assertIn('fd://7', command)
        self.assertEqual(command[-1], 'config.wsgi_tunnel:application')
        env = self.script.server_env(HOST, Path('/tmp/g.sqlite3'), Path('/tmp/f1-session'))
        self.assertEqual(env['DJANGO_SETTINGS_MODULE'], 'config.settings_tunnel')
        self.assertEqual(env['F1_TUNNEL_HOST'], HOST)
        self.assertEqual(env['F1_TUNNEL_STATE_DIR'], '/tmp/f1-session')
