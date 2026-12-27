"""utils/download_database.py con un finto ssh: nessun collegamento al server."""
import gzip
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

SCRIPT = Path(settings.BASE_DIR) / 'utils' / 'download_database.py'


class DownloadDatabaseTests(SimpleTestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        # Copia dello script: le cartelle predefinite restano dentro la prova.
        (self.folder / 'utils').mkdir()
        self.script = self.folder / 'utils' / SCRIPT.name
        self.script.write_text(SCRIPT.read_text(encoding='utf-8'), encoding='utf-8')
        self.target = self.folder / 'gruppo.sqlite3'
        self.payload = self.folder / 'risposta.gz'

    def server_sends(self, data, code=0):
        self.payload.write_bytes(data)
        ssh = self.folder / 'ssh'
        ssh.write_text(f'#!/bin/sh\ncat "{self.payload}"\nexit {code}\n')
        ssh.chmod(0o700)

    def database(self, users=2):
        path = self.folder / 'server.sqlite3'
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.execute('CREATE TABLE auth_user (id INTEGER)')
            conn.execute('CREATE TABLE game_prediction (id INTEGER)')
            conn.executemany('INSERT INTO auth_user VALUES (?)', [(n,) for n in range(users)])
        return path.read_bytes()

    def download(self):
        env = {**os.environ, 'PATH': f'{self.folder}{os.pathsep}{os.environ["PATH"]}'}
        return subprocess.run([sys.executable, str(self.script)], env=env, capture_output=True, text=True, timeout=60)

    def test_replaces_the_local_copy_and_keeps_the_previous_one(self):
        self.target.write_bytes(b'vecchio')
        data = self.database()
        self.server_sends(gzip.compress(data))
        result = self.download()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('2 utenti, 0 pronostici', result.stdout)
        self.assertEqual(self.target.read_bytes(), data)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o600)
        saved, = (self.folder / '.local' / 'database').iterdir()
        self.assertEqual(saved.read_bytes(), b'vecchio')
        self.assertEqual(list(self.folder.glob('.scarico-*')), [])

    def test_a_bad_copy_never_touches_the_local_one(self):
        good = gzip.compress(self.database())
        for data, code in ((good, 255), (b'', 0), (good[:-20], 0), (gzip.compress(b'altro' * 500), 0)):
            with self.subTest(code=code, size=len(data)):
                self.target.write_bytes(b'vecchio')
                self.server_sends(data, code)
                result = self.download()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Nessun file cambiato', result.stderr)
                self.assertEqual(self.target.read_bytes(), b'vecchio')

    def test_refuses_while_the_local_database_is_in_use(self):
        self.target.write_bytes(b'vecchio')
        (self.folder / 'gruppo.sqlite3-journal').touch()
        self.server_sends(gzip.compress(self.database()))
        result = self.download()
        self.assertIn('è in uso', result.stderr)
        self.assertEqual(self.target.read_bytes(), b'vecchio')
