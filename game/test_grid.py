"""Griglia di partenza: fonti, salvataggio, permessi, riquadro e comando. Rete sempre finta."""
import io
import json
from datetime import date, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core.exceptions import PermissionDenied
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from . import grid, services
from .models import (
    Driver, GridPosition, League, Membership, Season, SeasonMembership, Session, SessionEntry, SessionScore, Team,
    VotingWindow, Weekend,
)

CODES = ['AAA', 'BBB', 'CCC', 'DDD', 'EEE']
DAY = date(2027, 5, 2)
NO_RESULTS = {'detail': 'No results found.'}


def race(day=DAY, places=None, round_no=1, name='Test Grand Prix'):
    if places is None:
        places = list(zip(CODES, [2, 1, 3, 4, 5]))
    return {'round': str(round_no), 'raceName': name, 'date': str(day), 'Results': [
        {'grid': str(position), 'Driver': {'code': code}} for code, position in places
    ]}


class FakeWeb:
    """Risponde al posto di urlopen; Jolpica è paginata per righe come quella vera."""

    def __init__(self, races=(), page=100):
        self.races, self.page = list(races), page
        self.sessions, self.grid, self.results = NO_RESULTS, NO_RESULTS, NO_RESULTS
        self.qualifying = {}  # round di Jolpica: sigle in ordine di qualifica
        self.drivers = [{'driver_number': i, 'name_acronym': c} for i, c in enumerate(CODES, 1)]
        self.down, self.raw, self.requests, self.on_request = set(), {}, [], None

    def openf1(self, order=CODES, day=DAY, **race_fields):
        self.sessions = [
            {'session_name': 'Practice 1', 'session_key': 8, 'meeting_key': 1, 'date_start': f'{day}T10:00:00+00:00',
             'is_cancelled': False},
            {'session_name': 'Qualifying', 'session_key': 9, 'meeting_key': 1,
             'date_start': f'{day - timedelta(days=1)}T14:00:00+00:00', 'is_cancelled': False},
            {'session_name': 'Race', 'session_key': 10, 'meeting_key': 1, 'date_start': f'{day}T13:00:00+00:00',
             'is_cancelled': False, **race_fields},
        ]
        self.grid = [{'position': i, 'driver_number': CODES.index(c) + 1} for i, c in enumerate(order, 1)]
        return self

    def __call__(self, request, timeout):
        assert 0 < timeout <= 10
        self.requests.append(request)
        if self.on_request:
            self.on_request()
        url = urlsplit(request.full_url)
        source = 'jolpica' if 'jolpi' in url.netloc else 'openf1'
        if source in self.down:
            raise URLError('irraggiungibile')
        if source in self.raw:
            return io.BytesIO(self.raw[source])
        query = {key: int(value) for key, [value] in parse_qs(url.query).items()}
        if source == 'jolpica':
            return io.BytesIO(json.dumps(self.jolpica(url.path, query['offset'])).encode())
        data = getattr(self, {'sessions': 'sessions', 'starting_grid': 'grid', 'drivers': 'drivers',
            'session_result': 'results'}[
            url.path.rsplit('/', 1)[1]])
        body = io.BytesIO(json.dumps(data).encode())
        if data == NO_RESULTS:
            raise HTTPError(request.full_url, 404, 'Not Found', {}, body)
        return body

    def jolpica(self, path, offset):
        key, rows = 'Results', [(item, result) for item in self.races for result in item['Results']]
        if 'qualifying' in path:
            wanted = path.split('/')[-2]  # l'anno oppure il round
            key, rows = 'QualifyingResults', [
                (item, {'position': str(i), 'Driver': {'code': code}}) for item in self.races
                if len(wanted) == 4 or item['round'] == wanted
                for i, code in enumerate(self.qualifying.get(item['round'], ()), 1)]
        page = {}
        for item, result in rows[offset:offset + self.page]:
            page.setdefault(item['round'], {**{k: v for k, v in item.items() if k != 'Results'}, key: []})[key].append(result)
        return {'MRData': {'total': str(len(rows)), 'RaceTable': {'Races': list(page.values())}}}


class GridSetup:
    def setUp(self):
        super().setUp()
        self.league = League.objects.create(name='Lega griglia')
        User = get_user_model()
        self.ada = Membership.objects.create(user=User.objects.create_user('ada'), league=self.league, manager=True)
        self.bruno = Membership.objects.create(user=User.objects.create_user('bruno'), league=self.league)
        self.season = Season.objects.create(year=2027)
        for member in (self.ada, self.bruno):
            SeasonMembership.objects.create(season=self.season, member=member)
        self.team = Team.objects.create(name='Scuderia', color='#123456')
        self.drivers = [Driver.objects.create(code=code, name=f'Pilota {code}') for code in CODES]
        self.weekend, self.pole, self.race = self.make_weekend()
        self.web = FakeWeb([race()])
        for target, value in ((f'{grid.__name__}.urlopen', self.web), (f'{grid.__name__}.PAUSE', 0)):
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def window(self, closed):
        now = timezone.now()
        return VotingWindow.objects.create(
            opens_at=now - timedelta(days=2), closes_at=now + timedelta(days=-1 if closed else 1))

    def make_weekend(self, season=None, round_no=1, day=DAY, closed=True, joint=False):
        weekend = Weekend.objects.create(
            season=season or self.season, round_no=round_no, name='Prova', circuit='C', event_date=day)
        first = self.window(closed)
        sessions = [
            Session.objects.create(weekend=weekend, kind=kind, window=window)
            for kind, window in (('pole', first), ('race', first if joint else self.window(False)))
        ]
        for session in sessions:
            for number, driver in enumerate(self.drivers, 1):
                SessionEntry.objects.create(session=session, driver=driver, team=self.team, number=number)
        return weekend, *sessions

    def places(self, session=None):
        return dict((session or self.race).grid_positions.values_list('entry__driver__code', 'position'))

    def fails(self, fragment, session=None):
        with self.assertRaises(grid.GridError) as caught:
            grid.download(self.ada, session or Session.objects.get(pk=self.race.pk))
        self.assertIn(fragment, ' '.join(caught.exception.messages))

    def download(self):
        return grid.download(self.ada, Session.objects.get(pk=self.race.pk))


class DownloadTests(GridSetup, TestCase):
    JOLPICA = {'AAA': 2, 'BBB': 1, 'CCC': 3, 'DDD': 4, 'EEE': 5}

    def test_jolpica_and_generic_requests(self):
        self.assertEqual(self.download(), 'Griglia salvata: 5 posizioni da Jolpica.')
        self.assertEqual(self.places(), self.JOLPICA)
        request = self.web.requests[0]
        self.assertEqual(request.full_url, 'https://api.jolpi.ca/ergast/f1/2027/results.json?limit=100&offset=0')
        self.assertEqual(request.headers, {'User-agent': 'python-client/1.0', 'Accept': 'application/json'})

    def test_race_split_between_pages(self):
        self.web.races = [race(DAY - timedelta(days=14), round_no=1), race(round_no=2)]
        self.web.page = 7
        self.download()
        # Due pagine di risultati, poi la qualifica della sola gara trovata.
        self.assertEqual(len(self.web.requests), 3)
        self.assertIn('/2027/2/qualifying.json', self.web.requests[-1].full_url)
        self.assertEqual(self.places(), self.JOLPICA)

    def test_repeating_changes_nothing_and_corrections_replace_everything(self):
        self.download()
        before = list(GridPosition.objects.values_list('pk', flat=True))
        self.assertIn('già aggiornata', self.download())
        self.assertEqual(list(GridPosition.objects.values_list('pk', flat=True)), before)
        self.web.races = [race(places=[('AAA', 1), ('BBB', 2), ('CCC', 23), ('DDD', 0)])]
        self.assertIn('Senza posizione: DDD, EEE.', self.download())
        self.assertEqual(self.places(), {'AAA': 1, 'BBB': 2, 'CCC': 23})

    def test_openf1_before_the_race(self):
        self.web.races = []
        self.web.openf1(['CCC', 'AAA', 'BBB', 'EEE', 'DDD'])
        message = self.download()
        self.assertIn('5 posizioni da OpenF1. Dopo la gara scaricala di nuovo', message)
        self.assertEqual(self.places(), {'CCC': 1, 'AAA': 2, 'BBB': 3, 'EEE': 4, 'DDD': 5})
        self.web.races = [race()]
        self.assertIn('Jolpica', self.download())
        self.assertEqual(self.places(), self.JOLPICA)

    def test_jolpica_down(self):
        self.web.openf1(['CCC', 'AAA', 'BBB', 'EEE', 'DDD'])
        self.web.down = {'jolpica'}
        self.assertIn('OpenF1', self.download())
        saved = self.places()
        self.web.grid.reverse()
        self.fails('la griglia già salvata resta invariata')
        self.assertEqual(self.places(), saved)

    def test_both_sources_down(self):
        self.web.down = {'jolpica', 'openf1'}
        self.fails('OpenF1 non risponde')
        self.assertFalse(self.places())

    def test_malformed_answers(self):
        good = json.dumps(self.web.jolpica('results', 0)).encode()
        for body in (b'<html>', b'\xff', b'[]', b'{}', b'null', good.replace(b'"5"', b'"-5"'), good.replace(b'"AAA"', b'null'),
                     good.replace(str(DAY).encode(), b'ieri'), good.replace(b'"total": "5"', b'"total": "9"')):
            with self.subTest(body=body):
                self.web.raw = {'jolpica': body}
                self.fails('Jolpica non risponde')
        self.web.raw = {}
        self.web.races = []
        for body in (b'<html>', b'{"detail": "altro"}', b'[1]', b'[{}]'):
            with self.subTest(body=body):
                self.web.raw = {'openf1': body}
                self.web.down = set()
                self.fails('OpenF1 non risponde')
        self.assertFalse(GridPosition.objects.exists())

    def test_incoherent_grids_leave_the_saved_one(self):
        self.download()
        for places in ([('AAA', 1), ('BBB', 1)], [('AAA', 1), ('AAA', 2)], [('AAA', 0)], [('AAA', 100)]):
            with self.subTest(places=places):
                self.web.races = [race(places=places)]
                self.fails('vuota o incoerente')
                self.assertEqual(self.places(), self.JOLPICA)

    def test_partial_answer_does_not_replace_a_complete_grid(self):
        self.download()
        before = self.places()
        self.web.races = [race(places=[('AAA', 1), ('BBB', 2)])]
        self.fails('incoerente')
        self.assertEqual(self.places(), before)

    def test_total_time_is_limited(self):
        clock = [100.0]

        class Drip(io.BytesIO):
            def read1(self, size=-1):
                clock[0] += 4
                return super().read(1)

        with patch(f'{grid.__name__}.time.monotonic', lambda: clock[0]), patch(
            f'{grid.__name__}.urlopen', lambda request, timeout: Drip(b'[' * 100)):
            self.fails('non risponde')
        self.assertLessEqual(clock[0] - 100, grid.BUDGET + 4)
        self.assertEqual(self.places(), {})

    def test_timeout_never_exceeds_the_limit_by_rounding(self):
        # Vicino alle potenze di due (now + 10) - now può valere 10.000000000000028.
        now = next(x for x in (504 + i / 7 for i in range(50)) if (x + grid.TIMEOUT) - x > grid.TIMEOUT)
        with patch(f'{grid.__name__}.time.monotonic', lambda: now):
            self.download()
        self.assertEqual(self.places(), self.JOLPICA)

    def test_unknown_code_is_named_even_without_a_position(self):
        self.download()
        for position in (6, 0):
            self.web.races = [race(places=[('AAA', 1), ('ZZZ', position)])]
            self.fails('non tra i partecipanti alla gara: ZZZ. Aggiorna i partecipanti')
            self.assertEqual(self.places(), self.JOLPICA)

    def test_not_published_not_found_ambiguous_and_cancelled(self):
        self.web.races = []
        self.fails('Nessuna gara trovata')
        self.web.openf1().grid = NO_RESULTS
        self.fails('non è ancora pubblicata')
        self.web.openf1(is_cancelled=True)
        self.fails('Nessuna gara trovata')
        self.web.races = [race(DAY, round_no=1), race(DAY + timedelta(days=1), round_no=2)]
        self.fails('Più gare')

    def test_date_tolerance_ignores_round_numbers(self):
        self.web.races = [race(DAY - timedelta(days=2), [('EEE', 1)], round_no=1),
                          race(DAY + timedelta(days=1), round_no=7)]
        self.download()
        self.assertEqual(self.places(), self.JOLPICA)

    def test_substitute_and_replaced_driver_keep_their_own_place(self):
        entry = self.race.entries.get(driver__code='EEE')
        services.replace_entry(self.ada, entry, {'code': 'NEW', 'name': 'Riserva'})
        self.download()  # la fonte indica ancora il pilota che ha ottenuto il posto
        self.assertEqual(self.places()['EEE'], 5)
        self.web.races = [race(places=[('AAA', 1), ('BBB', 2), ('NEW', 5)])]
        self.download()
        self.assertEqual(self.places(), {'AAA': 1, 'BBB': 2, 'NEW': 5})
        services.undo_replacement(self.ada, SessionEntry.objects.get(pk=entry.pk))
        self.assertEqual(self.places(), {'AAA': 1, 'BBB': 2})

    def test_rules_checked_before_the_network(self):
        with self.assertRaises(PermissionDenied):
            grid.download(self.bruno, self.race)
        self.fails('non prevista', self.pole)
        _, _, still_open = self.make_weekend(round_no=2, closed=False)
        self.fails('dopo la chiusura della pole', still_open)
        _, _, undated = self.make_weekend(round_no=3, day=None)
        self.fails('non ha una data', undated)
        _, _, trial = self.make_weekend(Season.objects.create(key='prova'))
        self.fails('non prevista', trial)
        self.race.cancelled = True
        self.race.save()
        self.fails('annullata')
        self.assertEqual(self.web.requests, [])

    def test_state_checked_again_after_the_network(self):
        self.web.on_request = lambda: Session.objects.filter(pk=self.race.pk).update(cancelled=True)
        self.fails('annullata')
        self.assertFalse(self.places())

    def test_database_constraints(self):
        first, second = self.race.entries.all()[:2]
        GridPosition.objects.create(session=self.race, entry=first, position=1)
        for entry, position in ((second, 1), (first, 2), (second, 0)):
            with self.assertRaises(IntegrityError), transaction.atomic():
                GridPosition.objects.create(session=self.race, entry=entry, position=position)


class NetworkOutsideTransactionTests(GridSetup, TransactionTestCase):
    def test_no_transaction_open_while_waiting_for_the_network(self):
        seen = []
        self.web.on_request = lambda: seen.append(connection.in_atomic_block)
        self.client.force_login(self.ada.user)
        self.client.post(reverse('publish', args=[self.race.pk]), {'operazione': 'griglia'})
        self.assertEqual(seen, [False, False])
        self.assertEqual(len(self.places()), 5)


class GridPageTests(GridSetup, TestCase):
    def page(self, weekend=None, member=None):
        self.client.force_login((member or self.bruno).user)
        response = self.client.get(reverse('weekend', args=[(weekend or self.weekend).pk]))
        self.assertEqual(response.status_code, 200)
        return response.context

    def post(self, session=None, member=None):
        self.client.force_login((member or self.ada).user)
        return self.client.post(reverse('publish', args=[(session or self.race).pk]), {'operazione': 'griglia'})

    def test_manager_downloads_from_the_page(self):
        response = self.post()
        self.assertRedirects(response, reverse('weekend', args=[self.weekend.pk]))
        self.assertEqual([str(m) for m in get_messages(response.wsgi_request)],
                         ['Griglia salvata: 5 posizioni da Jolpica.'])
        shown = self.page()['grid']
        self.assertEqual([(p['position'], p['column'], p['back'], p['entry'].driver.code) for p in shown['places']],
                         [(1, 1, False, 'BBB'), (2, 1, True, 'AAA'), (3, 2, False, 'CCC'), (4, 2, True, 'DDD'),
                          (5, 3, False, 'EEE')])
        self.assertEqual(shown['columns'], 3)

    def test_permissions_and_method(self):
        self.assertEqual(self.post(member=self.bruno).status_code, 403)
        self.client.force_login(self.ada.user)
        self.assertEqual(self.client.get(reverse('publish', args=[self.race.pk])).status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.post(reverse('publish', args=[self.race.pk]), {'operazione': 'griglia'}).status_code, 302)
        Season.objects.update(archived=True)
        self.assertEqual(self.post().status_code, 404)
        self.assertEqual(self.web.requests, [])
        self.assertFalse(self.places())

    def test_error_is_shown_and_grid_kept(self):
        self.post()
        self.web.down = {'jolpica'}
        response = self.post()
        self.assertContains(response, 'la griglia già salvata resta invariata', status_code=400)
        self.assertEqual(len(response.context['grid']['places']), 5)

    def test_only_the_manager_gets_the_button(self):
        self.assertIsNone(self.page()['grid_session'])
        context = self.page(member=self.ada)
        self.assertEqual(context['grid_session'], self.race)
        self.assertEqual(context['grid'], {'places': [], 'columns': 0})

    def test_hidden_until_the_pole_closes(self):
        for number, joint in ((2, False), (3, True)):
            weekend, pole, session = self.make_weekend(round_no=number, closed=False, joint=joint)
            GridPosition.objects.create(session=session, entry=session.entries.first(), position=1)
            context = self.page(weekend, self.ada)
            self.assertIsNone(context['grid'])
            self.assertIsNone(context['grid_session'])
            VotingWindow.objects.filter(pk=pole.window_id).update(closed_at=timezone.now())
            context = self.page(weekend, self.ada)
            self.assertEqual(len(context['grid']['places']), 1)
            self.assertEqual(context['grid_session'], session)

    def test_race_window_does_not_count(self):
        weekend, _, session = self.make_weekend(round_no=2, closed=False)
        VotingWindow.objects.filter(pk=session.window_id).update(closed_at=timezone.now())
        self.assertIsNone(self.page(weekend)['grid'])

    def test_hidden_for_trial_and_cancelled(self):
        weekend, *_ = self.make_weekend(Season.objects.create(key='prova'))
        self.assertIsNone(self.page(weekend, self.ada)['grid'])
        Session.objects.filter(pk=self.race.pk).update(cancelled=True)
        context = self.page(member=self.ada)
        self.assertIsNone(context['grid'])
        self.assertIsNone(context['grid_session'])

    def test_archived_season_shows_only_existing_data(self):
        Season.objects.update(archived=True)
        self.assertIsNone(self.page(member=self.ada)['grid'])
        GridPosition.objects.create(session=self.race, entry=self.race.entries.first(), position=1)
        context = self.page(member=self.ada)
        self.assertEqual(len(context['grid']['places']), 1)
        self.assertIsNone(context['grid_session'])

    def test_one_query_whatever_the_number_of_places(self):
        self.download()
        weekend = Weekend.objects.select_related('season').prefetch_related('sessions__window').get(pk=self.weekend.pk)
        with CaptureQueriesContext(connection) as queries:
            for place in grid.weekend_context(self.bruno, weekend)['grid']['places']:
                (place['entry'].driver.code, place['entry'].driver.short_name, place['entry'].color)
        self.assertEqual(len(queries), 1)

    def test_scores_unchanged(self):
        window = VotingWindow.objects.get(pk=self.pole.window_id)
        VotingWindow.objects.filter(pk=window.pk).update(closes_at=timezone.now() + timedelta(days=1))
        window.refresh_from_db()
        entry = self.pole.entries.get(driver__code='AAA')
        services.vote(self.bruno, window, {'pole': entry.pk})
        services.close_window(self.ada, window)
        services.publish(self.ada, self.pole, {'pole': entry.pk})
        before = list(SessionScore.objects.values())
        self.assertEqual(before[0]['base'], 5)
        self.post()
        self.assertEqual(self.places()['BBB'], 1)
        self.assertEqual(list(SessionScore.objects.values()), before)


class GridCommandTests(GridSetup, TestCase):
    def setUp(self):
        super().setUp()
        self.season.archived = True
        self.season.save()

    def run_command(self, *args):
        out = io.StringIO()
        try:
            call_command('griglia', '--anno', '2027', *args, stdout=out)
            error = ''
        except CommandError as caught:
            error = str(caught)
        return out.getvalue(), error

    def test_history_in_archived_season(self):
        self.make_weekend(round_no=2, day=DAY + timedelta(days=30))
        _, _, cancelled = self.make_weekend(round_no=3, day=DAY + timedelta(days=60))
        Session.objects.filter(pk=cancelled.pk).update(cancelled=True)
        self.web.races = [race(), race(DAY + timedelta(days=60), round_no=2),
                          race(DAY + timedelta(days=90), round_no=3, name='Altrove Grand Prix')]
        out, error = self.run_command('--dry-run')
        self.assertIn('2027 01 Prova: nuova, 5 posizioni.', out)
        self.assertFalse(GridPosition.objects.exists())
        out, error = self.run_command()
        self.assertEqual(error, '')
        self.assertIn('2027 02 Prova: saltata, nessuna gara di Jolpica intorno al 2027-06-01.', out)
        self.assertIn('2027 03 Prova: saltata, gara annullata nel database.', out)
        self.assertIn('senza GP corrispondente: 2027-07-31 Altrove Grand Prix.', out)
        self.assertEqual(out.count('senza GP corrispondente'), 1)
        self.assertEqual(GridPosition.objects.count(), 5)
        self.assertIn('2027 01 Prova: invariata, 5 posizioni.', self.run_command()[0])

    def test_one_failure_does_not_stop_the_others(self):
        self.make_weekend(round_no=2, day=DAY + timedelta(days=30))
        self.web.races = [race(places=[('ZZZ', 1)]), race(DAY + timedelta(days=30), round_no=2)]
        out, error = self.run_command()
        self.assertIn('2027 01 Prova: NON CARICATA. Piloti in griglia ma non tra i partecipanti alla gara: ZZZ.', out)
        self.assertIn('2027 02 Prova: nuova', out)
        self.assertEqual(error, 'Non caricati: 2027 01 Prova.')

    def test_source_down_and_unknown_season(self):
        self.web.down = {'jolpica'}
        self.assertEqual(self.run_command()[1], 'Non caricati: 2027.')
        with self.assertRaisesMessage(CommandError, 'Stagioni assenti: 1999'):
            call_command('griglia', '--anno', '1999', stdout=io.StringIO())
