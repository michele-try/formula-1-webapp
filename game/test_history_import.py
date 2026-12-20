"""Storico 2026 su un workbook sintetico: giocatori e pronostici inventati.

Calendario, piloti e squadre sono quelli pubblici di `roster_2026`; nessun dato
del foglio privato del gruppo compare qui.
"""
import json
import os
import stat
import tempfile
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook

from .analytics import report
from .history_import import refusal
from .models import (
    League, Membership, Prediction, Season, Session, SessionEntry, Team, Weekend,
)
from .roster_2026 import DRIVERS, GRID, TEAMS

PLAYERS = ['zeno', 'yara', 'wilma']
EVENTS = [
    # data, evento, risultato (pole, P1, P2, P3), scelte per giocatore, punti attesi
    ('6-8 mar', 'GP Australia Albert Park Circuit.', ['Russell', 'Russell', 'Antonelli', 'Leclerc'], {
        'zeno': ['Russell', 'Russell', 'Antonelli', 'Leclerc'],   # 5 + 9 + 6 + 5
        'yara': ['Leclerc', 'Russell', 'Leclerc', 'Antonelli'],   # solo P1: 2
        'wilma': [None] * 4,
    }, [25, 2, 0]),
    # Annullato per OpenF1 e vuoto nel foglio.
    ('17-19 aprile', 'GP Arabia Saudita – Jeddah Corniche Circuit', [None] * 4,
     {p: [None] * 4 for p in PLAYERS}, [0, 0, 0]),
    ('5-7 giugno', 'GP Monaco – Circuit de Monaco', ['Leclerc', 'Leclerc', 'Piastri', 'Norris'], {
        'zeno': ['Leclerc', 'Norris', 'Piastri', 'Leclerc'],      # 5 + P2 3
        'yara': ['Norris', 'Leclerc', 'Piastri', 'Norris'],       # 9 + 6, pole sbagliata
        'wilma': ['Leclerc', None, None, None],                   # solo pole
    }, [8, 15, 5]),
    # Olanda: Hadjar non corre, Lawson passa alla Red Bull.
    ('21-23 agosto', 'GP Olanda – Circuit Zandvoort', ['Verstappen', 'Verstappen', 'Lawson', 'Norris'], {
        'zeno': ['Hadjar', 'Verstappen', 'Verstappen', 'Norris'],  # doppione storico: 2 + 4
        'yara': ['Verstappen', 'Verstappen', 'Lawson', 'Norris'],  # 25
        'wilma': [None] * 4,
    }, [6, 25, 0]),
    # Regolare per OpenF1 ma vuoto nel foglio: non disputato, quindi annullato.
    ('4-6 dicembre', 'GP Abu Dhabi – Yas Marina Circuit', [None] * 4,
     {p: [None] * 4 for p in PLAYERS}, [None, None, None]),
]
TOTALS = [39, 42, 5]
# Annullato per OpenF1 ma con il risultato nel foglio: si importa dal foglio.
BAHRAIN = ('10-12 aprile', 'GP Bahrain – Bahrain International Circuit',
           ['Russell', 'Russell', 'Antonelli', 'Leclerc'], {
               'zeno': ['Russell', None, None, None],                  # 5
               'yara': [None] * 4,
               'wilma': [None] * 4,
           }, [5, 0, 0])


def build_workbook(folder, totals=TOTALS, events=EVENTS):
    book = Workbook()
    results = book.active
    results.title = 'Risultati'
    votes = book.create_sheet('Pronostici')
    points = book.create_sheet('Punteggi_UPD_Tabella')
    drivers = book.create_sheet('Piloti e parametri')
    results.append([None] * 6)
    results.append(['Data evento', 'Evento', 'POLEMAN', '1°', '2°', '3°'])
    header = [None, None]
    for name in PLAYERS:
        header += [name.upper(), None, None, None]
    votes.append(header)
    votes.append(['Data evento', 'Evento'] + ['POLEMAN', '1°', '2°', '3°'] * len(PLAYERS))
    points.append([None, None, None, *totals])
    points.append([None, None, None, *[n.upper() for n in PLAYERS]])
    points.append(['Data evento', 'Evento', 'Nr_evento', *['-'] * len(PLAYERS)])
    for number, (day, label, result, ballots, scores) in enumerate(events, 1):
        results.append([day, label, *result])
        row = [day, label]
        for name in PLAYERS:
            row += ballots[name]
        votes.append(row)
        points.append([day, label, number, *scores])
    drivers.append(['PILOTA', None, None, 'Punteggio', 'P.ti'])
    for code in sorted(GRID):
        drivers.append([DRIVERS[code][1]])
    path = Path(folder) / 'sintetico.xlsx'
    book.save(path)
    return path


class HistoryBase(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.credentials = self.folder / 'credenziali.json'

    def run_import(self, workbook, *, guard=None):
        out = StringIO()
        with patch('game.management.commands.storico_2026.target_refusal', return_value=guard):
            call_command('storico_2026', str(workbook), '--credenziali', str(self.credentials),
                         stdout=out)
        return out.getvalue()


class HistoryImportTests(HistoryBase):
    def setUp(self):
        super().setUp()
        self.output = self.run_import(build_workbook(self.folder))
        self.season = Season.objects.get(year=2026)
        self.ada = Membership.objects.get(user__username='ada')

    def test_accounts_and_credentials(self):
        self.assertEqual(set(get_user_model().objects.values_list('username', flat=True)),
                         {'ada', *PLAYERS})
        self.assertTrue(self.ada.manager)
        self.assertTrue(self.ada.user.check_password('monza25'))
        self.assertFalse(Membership.objects.filter(manager=True).exclude(pk=self.ada.pk).exists())
        self.assertEqual(stat.S_IMODE(os.stat(self.credentials).st_mode), 0o600)
        saved = json.loads(self.credentials.read_text())
        self.assertEqual(set(saved), set(PLAYERS))
        for name, password in saved.items():
            self.assertTrue(get_user_model().objects.get(username=name).check_password(password))
            self.assertIn(f'{name}: {password}', self.output)

    def test_ada_never_voted(self):
        self.assertFalse(Prediction.objects.filter(member=self.ada).exists())
        data = report(self.ada, self.season)
        # In classifica con 0 punti, ma fuori dai grafici; wilma ha votato e resta.
        self.assertEqual([r['total'] for r in data['ranking'] if r['name'] == 'ada'], [0])
        self.assertEqual([p['name'] for p in data['profiles']], sorted(PLAYERS))
        self.assertFalse(data['voted'])

    def test_calendar_closed_and_current(self):
        self.assertFalse(self.season.archived)
        self.assertEqual(Season.objects.filter(archived=False).order_by('-year').first(), self.season)
        self.assertEqual(Weekend.objects.count(), len(EVENTS))
        now = timezone.now()
        sessions = Session.objects.select_related('window', 'weekend')
        self.assertEqual(sessions.count(), 2 * len(EVENTS))
        for session in sessions:
            self.assertLess(session.window.opens_at, session.window.deadline)
            self.assertLessEqual(session.window.deadline, now)
        # Chiusure OpenF1: inizio qualifica per la pole, inizio gara per il podio.
        australia = sessions.filter(weekend__round_no=1)
        self.assertEqual({s.kind: s.window.closes_at.isoformat() for s in australia},
                         {'pole': '2026-03-07T05:00:00+00:00', 'race': '2026-03-08T04:00:00+00:00'})
        monaco = sessions.filter(weekend__name='Monaco')
        self.assertEqual(len({s.window_id for s in monaco}), 1)
        self.assertEqual(sorted(sessions.filter(cancelled=True).values_list('weekend__round_no', flat=True)),
                         [2, 2, 5, 5])

    def test_sheet_decides_calendar_nothing_pending(self):
        data = report(self.ada, self.season)
        self.assertEqual((data['pending'], data['official_count'], data['cancelled_count']), (0, 6, 4))
        abu_dhabi = Session.objects.filter(weekend__name='Abu Dhabi')
        self.assertEqual([s.cancelled for s in abu_dhabi], [True, True])
        self.assertIn('in attesa 0', self.output)
        self.assertIn('non disputate): R5 pole, R5 race.', self.output)
        rows = {gp['weekend'].round_no: gp['rows'] for gp in data['breakdown']}
        self.assertEqual({(r['pole'], r['race']) for r in rows[5]}, {('Annullata', 'Annullata')})

    def test_grid_teams_and_substitutions(self):
        self.assertEqual(Team.objects.count(), 11)
        for name in ('Audi', 'Cadillac', 'Alpine'):
            self.assertEqual(Team.objects.get(name=name).color, TEAMS[name])
        race = Session.objects.get(weekend__round_no=4, kind='race')
        active = race.entries.filter(status=SessionEntry.ACTIVE)
        self.assertEqual(active.count(), 22)
        self.assertEqual(active.get(driver__code='LAW').team.name, 'Red Bull Racing')
        self.assertTrue(active.filter(driver__code='TSU').exists())
        pole = Session.objects.get(weekend__round_no=4, kind='pole')
        hadjar = pole.entries.get(driver__code='HAD')
        self.assertEqual(hadjar.status, SessionEntry.WITHDRAWN)

    def test_totals_match_sheet(self):
        self.assertIn('confronti, nessuna differenza', self.output)
        data = report(self.ada, self.season)
        self.assertEqual({r['name']: r['total'] for r in data['ranking']},
                         {'ada': 0, **dict(zip(PLAYERS, TOTALS))})
        by_round = {gp['weekend'].round_no: gp for gp in data['breakdown']}
        for number, event in enumerate(EVENTS, 1):
            self.assertEqual({r['name']: r['total'] for r in by_round[number]['rows'] if r['name'] != 'ada'},
                             {n: v or 0 for n, v in zip(PLAYERS, event[4])})
        self.assertEqual(sum(p['points'] for p in data['productive']), sum(TOTALS))
        # Hadjar non correva: la pole di zeno in Olanda è un errore valutato.
        zeno = Membership.objects.get(user__username='zeno')
        pole = report(zeno, self.season)['accuracy'][0]
        self.assertEqual((pole['hits'], pole['played'], pole['chances']), (2, 3, 3))

    def test_vote_lead_has_no_data(self):
        data = report(self.ada, self.season)
        self.assertEqual(data['timed'], 0)
        self.assertGreater(data['sent'], 0)
        self.client.force_login(get_user_model().objects.get(username='zeno'))
        html = self.client.get(reverse('dashboard')).content.decode()
        lead = html[html.index('<h2>Anticipo del voto</h2>'):]
        lead = lead[:lead.index('</section>')]
        self.assertIn('Nessun dato.', lead)
        self.assertNotIn('<svg', lead)
        self.assertNotIn('(tu)', html)
        self.assertIn('<b class="plot-me">zeno</b>', html)

    def test_pages_render_for_manager(self):
        self.client.force_login(self.ada.user)
        for name in ('home', 'standings', 'dashboard', 'my_drivers'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        for weekend in Weekend.objects.all():
            page = self.client.get(reverse('weekend', args=[weekend.pk]))
            self.assertEqual(page.status_code, 200, weekend.name)


class HistoryRefusalTests(HistoryBase):
    def test_refuses_non_empty_database(self):
        call_command('demo', stdout=StringIO())
        with self.assertRaisesMessage(CommandError, 'Database già inizializzato'):
            self.run_import(build_workbook(self.folder))
        self.assertFalse(Season.objects.filter(year=2026).exists())
        self.assertFalse(self.credentials.exists())

    def test_wrong_totals_roll_back(self):
        workbook = build_workbook(self.folder, totals=[39, 41, 5])
        with self.assertRaisesMessage(CommandError, 'differenze su'):
            self.run_import(workbook)
        self.assertFalse(League.objects.exists())
        self.assertFalse(get_user_model().objects.exists())
        self.assertFalse(self.credentials.exists())

    def test_command_refuses_group_database(self):
        target = str(self.folder / 'gruppo.sqlite3')
        with patch.dict(os.environ, DEMO_SQLITE_PATH=target), \
                patch.dict(connection.settings_dict, NAME=target):
            with self.assertRaisesMessage(CommandError, 'gruppo.sqlite3'):
                call_command('storico_2026', str(build_workbook(self.folder)), stdout=StringIO())
        self.assertFalse(get_user_model().objects.exists())

    def test_refusal_rules(self):
        base = self.folder
        ok = str(base / 'storico-2026.sqlite3')
        self.assertIsNone(refusal('sqlite', ok, ok, base))
        self.assertIn('DEMO_SQLITE_PATH', refusal('sqlite', ok, None, base))
        self.assertIn('DEMO_SQLITE_PATH', refusal('sqlite', str(base / 'demo.sqlite3'), ok, base))
        self.assertIn('gruppo', refusal('sqlite', str(base / 'gruppo.sqlite3'),
                                        str(base / 'gruppo.sqlite3'), base))
        self.assertIn('demo', refusal('sqlite', str(base / 'demo.sqlite3'),
                                      str(base / 'demo.sqlite3'), base))
        self.assertIn('SQLite', refusal('postgresql', 'gioco', ok, base))


class HistorySheetRulesTests(HistoryBase):
    def test_openf1_cancelled_with_sheet_data_is_imported(self):
        output = self.run_import(build_workbook(self.folder, totals=[30, 2, 0],
                                                events=[EVENTS[0], BAHRAIN]))
        bahrain = Session.objects.filter(weekend__name='Bahrain')
        self.assertEqual([s.cancelled for s in bahrain], [False, False])
        self.assertIn('ma con dati nel foglio (importate dal foglio): R2 pole, R2 race.', output)
        data = report(Membership.objects.get(user__username='ada'), Season.objects.get())
        self.assertEqual((data['pending'], data['official_count']), (0, 4))

    def test_votes_without_result_refused(self):
        day, label, _, ballots, _ = EVENTS[0]
        workbook = build_workbook(self.folder, totals=[0, 0, 0],
                                  events=[(day, label, [None] * 4, ballots, [0, 0, 0])])
        with self.assertRaisesMessage(CommandError, 'R1: voti pole senza risultato'):
            self.run_import(workbook)
        self.assertFalse(League.objects.exists())


class HistoryCredentialsTests(HistoryBase):
    def test_reuses_saved_passwords_for_same_players(self):
        saved = {name: f'vecchia-{name}' for name in PLAYERS}
        self.credentials.write_text(json.dumps(saved))
        os.chmod(self.credentials, 0o644)
        before = self.credentials.read_bytes()
        output = self.run_import(build_workbook(self.folder))
        for name, password in saved.items():
            self.assertTrue(get_user_model().objects.get(username=name).check_password(password))
            self.assertNotIn(password, output)
        self.assertIn('riutilizzate', output)
        self.assertEqual(self.credentials.read_bytes(), before)
        self.assertEqual(stat.S_IMODE(os.stat(self.credentials).st_mode), 0o600)

    def test_new_passwords_when_players_differ(self):
        self.credentials.write_text(json.dumps({'zeno': 'vecchia', 'altro': 'x'}))
        output = self.run_import(build_workbook(self.folder))
        saved = json.loads(self.credentials.read_text())
        self.assertEqual(set(saved), set(PLAYERS))
        self.assertNotEqual(saved['zeno'], 'vecchia')
        self.assertFalse(get_user_model().objects.get(username='zeno').check_password('vecchia'))
        self.assertIn(f"zeno: {saved['zeno']}", output)
