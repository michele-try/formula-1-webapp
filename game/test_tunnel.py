import importlib
import importlib.util
import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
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

    def test_server_listens_only_on_inherited_local_socket(self):
        command = self.script.server_command(7, 2)
        self.assertIn('fd://7', command)
        self.assertEqual(command[-1], 'config.wsgi_tunnel:application')
        env = self.script.server_env(HOST, Path('/tmp/g.sqlite3'), Path('/tmp/f1-session'))
        self.assertEqual(env['DJANGO_SETTINGS_MODULE'], 'config.settings_tunnel')
        self.assertEqual(env['F1_TUNNEL_HOST'], HOST)
        self.assertEqual(env['F1_TUNNEL_STATE_DIR'], '/tmp/f1-session')
