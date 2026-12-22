import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.test import SimpleTestCase

PROJECT = Path(settings.BASE_DIR)
SCRIPT = PROJECT / 'scripts' / 'run_read_database.py'
PASSWORDS = {'anna': 'prova-anna-2026', 'berto': 'prova-berto-2026'}
CREATE = '''
import django
django.setup()
from django.contrib.auth import get_user_model
from django.core.management import call_command
from game.models import League, Membership
call_command('migrate', verbosity=0)
league = League.objects.create(name='Prova')
for name, password in %r.items():
    user = get_user_model().objects.create_user(name, password=password)
    Membership.objects.create(league=league, user=user)
''' % PASSWORDS


def run(folder, *command, **env):
    """Esegue Python a parte: i percorsi predefiniti puntano solo a ``folder``."""
    clean = {k: v for k, v in os.environ.items()
             if k not in ('PGDATABASE', 'F1_TUNNEL_HOST', 'F1_TUNNEL_STATE_DIR',
                          'DJANGO_SETTINGS_MODULE')}
    clean.update(F1_GRUPPO_DB=str(folder / 'esca.sqlite3'),
                 DEMO_SQLITE_PATH=str(folder / 'demo-esca.sqlite3'), PYTHONIOENCODING='utf-8')
    clean.update(env)
    return subprocess.run([sys.executable, *map(str, command)], cwd=PROJECT, env=clean,
                          stdin=subprocess.DEVNULL, capture_output=True, encoding='utf-8', timeout=60)


class ReadDatabaseTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        base = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.template = base / 'modello.sqlite3'
        result = run(base, '-c', CREATE, F1_GRUPPO_DB=str(cls.template),
                     DJANGO_SETTINGS_MODULE='config.settings_tunnel')
        if result.returncode:
            raise RuntimeError(result.stderr)

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.folder / 'partita.sqlite3'
        shutil.copy(self.template, self.db)
        self.saved = self.folder / 'credenziali.json'
        self.saved.write_text(json.dumps(PASSWORDS))
        self.before = self.db.read_bytes()

    def script(self, command, *args, db=None, **env):
        if command == 'recover_user_password':
            args = (*args, '--credenziali', self.saved)
        return run(self.folder, SCRIPT, command, db or self.db, *args, **env)

    def ok(self, *args, **kwargs):
        result = self.script(*args, **kwargs)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def refused(self, *args, message, **kwargs):
        result = self.script(*args, **kwargs)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(message, result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertEqual(result.stdout, '')

    def assert_untouched(self):
        self.assertEqual(self.db.read_bytes(), self.before)
        self.assertEqual({p.name for p in self.folder.iterdir()}, {self.db.name, self.saved.name})

    def users(self):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.row_factory = sqlite3.Row
            return {row['username']: dict(row) for row in conn.execute('SELECT * FROM auth_user')}

    def test_list_users(self):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE auth_user SET is_active = 0, last_login = '2026-03-08 14:05:59' "
                         "WHERE username = 'berto'")
        self.before = self.db.read_bytes()
        lines = self.ok('list_users').splitlines()
        self.assertEqual([line.split()[:2] for line in lines],
                         [['anna', 'attivo'], ['berto', 'disattivato']])
        self.assertTrue(lines[0].endswith('mai'))
        self.assertTrue(lines[1].endswith('2026-03-08 14:05'))
        self.assert_untouched()

    def test_read_database(self):
        output = self.ok('read_database', '--tabella', 'auth_user', '--righe', '1')
        self.assertIn("Tabella 'auth_user': 1 righe su 2", output)
        self.assertIn('anna', output)
        self.assertNotIn('berto', output)
        output = self.ok('read_database', '--senza-pausa', '--righe', '-1')
        self.assertIn("Tabella 'auth_user': 2 righe su 2", output)
        self.assertIn("Tabella 'game_membership': 2 righe su 2", output)
        self.refused('read_database', '--tabella', 'inesistente', message='non trovata')
        self.assert_untouched()

    def test_recover_prints_only_current_passwords(self):
        rows = [line.split() for line in self.ok('recover_user_password').splitlines()]
        self.assertEqual(rows, [['UTENTE', 'PASSWORD'], *map(list, PASSWORDS.items())])

        self.saved.write_text(json.dumps({'anna': PASSWORDS['anna'], 'berto': 'password-superata'}))
        output = self.ok('recover_user_password')
        self.assertIn(PASSWORDS['anna'], output)
        self.assertRegex(output, r'(?m)^berto +\(non recuperabile\)$')
        self.assertNotIn('password-superata', output)

        output = self.ok('recover_user_password', 'berto')
        self.assertNotIn('anna', output)
        self.refused('recover_user_password', 'carla', message='«carla» non trovato')
        self.assert_untouched()

    def test_recover_without_usable_credentials(self):
        self.saved.write_text('{non json')
        self.refused('recover_user_password', message='illeggibile')
        self.saved.write_text('[]')
        self.refused('recover_user_password', message='non valido')
        self.assert_untouched()
        self.saved.unlink()
        result = self.script('recover_user_password')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count('(non recuperabile)'), 2)
        self.assertIn('File credenziali non trovato', result.stderr)

    def test_reset_changes_only_that_user(self):
        before = self.users()
        output = self.ok('recover_user_password', 'anna', '--reset')
        password = re.search(r'Nuova password per anna .*: (\S+)', output).group(1)
        after = self.users()
        self.assertTrue(check_password(password, after['anna']['password']))
        self.assertFalse(check_password(PASSWORDS['anna'], after['anna']['password']))
        self.assertEqual(after['berto'], before['berto'])
        self.assertEqual({**after['anna'], 'password': None}, {**before['anna'], 'password': None})
        # Vale l'argomento, non F1_GRUPPO_DB; il file credenziali resta com'era.
        self.assertFalse((self.folder / 'esca.sqlite3').exists())
        self.assertEqual(json.loads(self.saved.read_text()), PASSWORDS)
        self.assertIn('(non recuperabile)', self.ok('recover_user_password', 'anna'))

    def test_reset_refusals_do_not_write(self):
        self.refused('recover_user_password', '--reset', message='richiede il nome UTENTE')
        self.refused('recover_user_password', 'carla', '--reset', message='non trovato')
        self.refused('recover_user_password', 'anna', '--reset', message='DEMO_SQLITE_PATH',
                     DEMO_SQLITE_PATH=str(self.db))
        self.assert_untouched()
        for name in ('demo.sqlite3', 'Demo-prova.sqlite3'):
            with self.subTest(db=name):
                demo = self.folder / name
                shutil.copy(self.db, demo)
                self.refused('recover_user_password', 'anna', '--reset', db=demo, message='demo')
                self.assertEqual(demo.read_bytes(), self.before)

    def test_missing_or_invalid_database(self):
        missing = self.folder / 'assente.sqlite3'
        for args in (['list_users'], ['read_database'], ['recover_user_password'],
                     ['recover_user_password', 'anna', '--reset']):
            with self.subTest(args=args):
                self.refused(*args, db=missing, message='database non trovato')
        self.assert_untouched()
        self.refused('list_users', db=self.saved, message='Errore SQLite')
