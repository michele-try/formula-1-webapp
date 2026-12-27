"""utils/download_results.py con risposte finte: nessuna richiesta in rete."""
import importlib.util
import json
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.test import SimpleTestCase

SCRIPT = Path(settings.BASE_DIR) / 'utils' / 'download_results.py'
NAMES = {1: 'Practice 1', 2: 'Practice 3', 3: 'Qualifying', 4: 'Race'}
RESULTS = {
    # CCC non ha un tempo: OpenF1 gli attribuisce quello del primo.
    1: [(1, 80.0, 0), (2, 81.5, 1.5), (3, 80.0, 0.0)],
    2: [(1, 79.0, 0), (2, 79.5, 0.5), (None, None, None)],
    3: [(1, [79.0, 78.0, 77.0], [0, 0, 0]), (2, [79.5, 78.5, None], [0.5, 0.5, None]), (3, [80.0, None, None], [1.0, None, None])],
    4: [(1, 5400.5, 0), (2, None, '+1 LAP'), (None, None, None)],
}


class DownloadResultsTests(SimpleTestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('download_results', SCRIPT)
        self.script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.script)
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.requests, self.jolpica = [], True
        for name, value in {'GAME_DB': self.folder / 'no.sqlite3', 'FP3_CACHE': self.folder / 'fp3.json',
                            'OPENF1_CACHE': self.folder, 'fetch': self.fetch}.items():
            self.enterContext(patch.object(self.script, name, value))
        self.conn = self.enterContext(closing(sqlite3.connect(':memory:')))
        self.conn.executescript(self.script.SCHEMA)

    def fetch(self, url):
        self.requests.append(url)
        parts = urlsplit(url)
        keys = [int(key) for key in parse_qs(parts.query).get('session_key', [])]
        if 'jolpi' in parts.netloc:
            rows = [{'grid': str(place), 'Driver': {'code': code}, 'FastestLap': {'Time': {'time': '1:20.500'}}}
                    for place, code in enumerate(('BBB', 'AAA'), 1)] + [{'grid': '0', 'Driver': {'code': 'CCC'}}]
            races = [{'date': '2026-05-03', 'Results': rows}] if self.jolpica else []
            return {'MRData': {'total': str(3 * len(races)), 'RaceTable': {'Races': races}}}
        if parts.path.endswith('sessions'):
            return [{'session_key': key, 'meeting_key': 7, 'session_name': name, 'year': 2026, 'is_cancelled': False,
                     'country_name': 'Prova', 'circuit_short_name': 'Pista', 'date_start': f'2026-05-0{min(key, 3)}T10:00:00+00:00',
                     'date_end': f'2026-05-0{min(key, 3)}T1{key}:00:00+00:00'} for key, name in NAMES.items()]
        if parts.path.endswith('drivers'):
            return [{'session_key': key, 'driver_number': n, 'name_acronym': code, 'full_name': code, 'team_name': 'Team'}
                    for key in keys for n, code in enumerate(('AAA', 'BBB', 'CCC'), 1)]
        return [{'session_key': key, 'driver_number': n, 'position': place, 'duration': duration, 'gap_to_leader': gap}
                for key in keys for n, (place, duration, gap) in enumerate(RESULTS[key], 1)]

    def download(self, now='2026-05-10', **options):
        self.requests.clear()
        self.script.download(self.conn, 2026, now=datetime.fromisoformat(now).replace(tzinfo=timezone.utc), **options)

    def rows(self, kind, columns):
        return self.conn.execute(f'SELECT {columns} FROM classifiche WHERE sessione = ? ORDER BY sigla', (kind,)).fetchall()

    def test_every_session_is_saved_with_its_times(self):
        self.download()
        self.assertEqual(self.rows('FP1', 'miglior_tempo, distacco'), [(80, 0), (81.5, 1.5), (None, None)])
        self.assertEqual(self.rows('Qualifica', 'miglior_tempo, q1, q3, distacco'),
                         [(77, 79, 77, 0), (78.5, 79.5, None, 0.5), (80, 80, None, 1)])
        self.assertEqual(self.rows('Gara', 'griglia, miglior_tempo, tempo_totale, giri_distacco'),
                         [(2, 80.5, 5400.5, None), (1, 80.5, None, 1), (None, None, None, None)])

    def test_a_second_run_downloads_only_what_is_missing(self):
        self.jolpica = False
        self.download(now='2026-05-03T13:20:00')  # la gara finisce alle 14: non c'è ancora
        self.assertEqual(self.rows('Gara', '*'), [])
        self.download()
        self.assertTrue(all('session_key=4' in url for url in self.requests if 'session_result' in url))
        self.jolpica = True  # i giri veloci arrivano dopo
        self.download()
        self.assertEqual(self.rows('Gara', 'miglior_tempo'), [(80.5,), (80.5,), (None,)])
        self.download()
        self.assertEqual([urlsplit(url).path for url in self.requests], ['/v1/sessions'])

    def test_saved_fp3_is_copied_and_its_times_only_on_request(self):
        self.script.FP3_CACHE.write_text(json.dumps(
            {'2026-05-03': {'sprint': False, 'piloti': {'AAA': [1, 0], 'BBB': [2, 0.4], 'CCC': [None, None]}}}))
        self.download()
        self.assertFalse(any('session_key=2' in url for url in self.requests if 'session_result' in url))
        self.assertEqual(self.rows('FP3', 'posizione, distacco, miglior_tempo'), [(1, 0, None), (2, 0.4, None), (None, None, None)])
        self.download(fp3_times=True)
        self.assertEqual(self.rows('FP3', 'distacco, miglior_tempo'), [(0, 79), (0.5, 79.5), (None, None)])
        self.assertEqual(len([url for url in self.requests if 'session_result' in url]), 1)
