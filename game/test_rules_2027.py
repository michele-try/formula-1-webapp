"""Regolamento 2027: guadagni dalla griglia, penalità, bonus podio con quota del poleman."""
from io import StringIO

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from . import grid, services
from .analytics import report
from .models import GridPosition, Season, SessionScore
from .scoring import RULES, position_gain, score_session
from .test_grid import CODES, GridSetup, race

RULE = RULES['2027']


class PureRulesTests(SimpleTestCase):
    def test_gain_has_no_cap_ignores_losses_and_halves_only_after_a_drop(self):
        for start, finish, qualifying, expected in (
                (4, 2, 4, 2), (22, 1, 22, 21), (1, 3, 1, 0), (2, 2, 2, 0), (4, 2, None, 2),
                (6, 1, 3, 2),    # +5 dopo una penalità: 2,5 per difetto
                (3, 2, 2, 0),    # +1 dopo una penalità: 0,5 per difetto
                (4, 1, 6, 3)):   # avanzato per le penalità altrui: intero
            with self.subTest(start=start, finish=finish, qualifying=qualifying):
                self.assertEqual(position_gain(start, finish, qualifying), expected)

    def test_owner_example_and_every_podium_combination(self):
        gains = {'P1': 1, 'P2': 2, 'P3': 0}
        self.assertEqual(score_session(RULE, {'P2'}, 'race', gains=gains).points, 5)  # Antonelli da P4 a P2
        for hits, points in (((), 0), (('P1',), 3), (('P3',), 5), (('P1', 'P2'), 8), (('P1', 'P2', 'P3'), 18)):
            for pole_hit in (False, True):  # la pole sbagliata non toglie il bonus podio
                self.assertEqual(score_session(RULE, set(hits), 'race', pole_hit, gains).points, points)
        self.assertEqual(score_session(RULE, {'pole'}, 'pole', gains=gains).points, 5)
        self.assertEqual((RULE.perfect_podium, RULE.perfect_weekend, RULE.podium_share), (15, 20, 1))

    def test_older_rules_ignore_gains(self):
        for code in ('2025', '2026'):
            score = score_session(RULES[code], {'P1'}, 'race', gains={'P1': 9})
            self.assertEqual((score.points, score.gain), (RULES[code].points['P1'], 0))


class Rules2027Tests(GridSetup, TestCase):
    """Podio AAA, BBB, CCC; griglia AAA 2, BBB 5, CCC 3; pole DDD."""

    def setUp(self):
        super().setUp()
        self.season.scoring_rules = '2027'
        self.season.save()
        self.web.races = [race(places=[('AAA', 2), ('BBB', 5), ('CCC', 3), ('DDD', 1), ('EEE', 4)])]
        self.web.qualifying = {'1': ['DDD', 'BBB', 'AAA', 'CCC', 'EEE']}  # BBB: da 2° a 5°, penalizzato
        self.pole.window.__class__.objects.update(closes_at=timezone.now() + timezone.timedelta(days=1))
        self.pole.refresh_from_db(), self.race.refresh_from_db()
        self.vote(self.ada, self.pole, 'E'), self.vote(self.ada, self.race, 'ABC')
        self.vote(self.bruno, self.pole, 'D'), self.vote(self.bruno, self.race, 'ACB')
        self.pole.window.__class__.objects.update(closes_at=timezone.now() - timezone.timedelta(days=1))
        # Voti spediti prima della chiusura.
        from .models import Revision
        Revision.objects.update(submitted_at=timezone.now() - timezone.timedelta(days=1, hours=2))
        self.pole.refresh_from_db(), self.race.refresh_from_db()

    def ballot(self, session, letters):
        entries = {entry.driver.code: entry.pk for entry in session.entries.select_related('driver')}
        return {slot: str(entries[letter * 3]) for slot, letter in zip(services.SLOTS[session.kind], letters)}

    def vote(self, member, session, letters):
        services.vote(member, type(session.window).objects.get(pk=session.window_id), self.ballot(session, letters))

    def publish(self):
        services.publish(self.ada, self.pole, self.ballot(self.pole, 'D'))
        services.publish(self.ada, self.race, self.ballot(self.race, 'ABC'))

    def scores(self):
        return {(s.prediction.member_id, s.prediction.session.kind): (s.base, s.podium_bonus, s.combined_bonus, s.gain)
                for s in SessionScore.objects.select_related('prediction__session')}

    def expected(self, ada_gain, bruno_gain):
        return {(self.ada.pk, 'pole'): (0, 0, 0, 0), (self.ada.pk, 'race'): (10, 5, 0, ada_gain),
                (self.bruno.pk, 'pole'): (5, 0, 0, 0), (self.bruno.pk, 'race'): (2, 0, 0, bruno_gain)}

    def page(self, query=''):
        self.client.force_login(self.ada.user)
        return self.client.get(reverse('weekend', args=[self.weekend.pk]) + query)

    def test_grid_downloaded_after_the_result_adds_gains_and_can_be_corrected(self):
        self.publish()
        self.assertEqual(self.scores(), self.expected(0, 0))
        self.assertContains(self.page(), 'Posizioni in griglia mancanti')
        grid.download(self.ada, self.race)
        # AAA 2→1 = 1; BBB 5→2 = 3, dimezzato a 1; CCC 3→3 = 0.
        self.assertEqual(self.scores(), self.expected(2, 1))
        response = self.page()
        self.assertNotContains(response, 'Posizioni in griglia mancanti')
        self.assertContains(response, 'di cui 2 di guadagno')
        self.assertContains(response, 'BBB (+1)')
        self.web.qualifying = {'1': ['DDD', 'AAA', 'CCC', 'EEE', 'BBB']}  # nessuna penalità
        grid.download(self.ada, self.race)
        self.assertEqual(self.scores(), self.expected(4, 1))

    def test_result_published_after_the_grid(self):
        grid.download(self.ada, self.race)
        self.publish()
        self.assertEqual(self.scores(), self.expected(2, 1))

    def test_missing_qualifying_keeps_the_saved_one(self):
        grid.download(self.ada, self.race)
        self.web.qualifying = {}
        self.assertNotIn('non disponibili', grid.download(self.ada, self.race))
        self.assertEqual(GridPosition.objects.get(entry__driver__code='BBB').qualifying, 2)
        GridPosition.objects.all().delete()
        self.assertIn('Posizioni di qualifica non disponibili', grid.download(self.ada, self.race))

    def test_openf1_gives_the_qualifying_order(self):
        self.web.races = []
        self.web.openf1(order=['DDD', 'AAA', 'CCC', 'EEE', 'BBB'])
        self.web.results = [{'driver_number': CODES.index(code) + 1, 'position': i}
                            for i, code in enumerate(['DDD', 'BBB', 'AAA', 'CCC'], 1)]
        self.web.results.append({'driver_number': 5, 'position': None})
        grid.download(self.ada, self.race)
        self.assertEqual(
            dict(GridPosition.objects.values_list('entry__driver__code', 'qualifying')),
            {'DDD': 1, 'BBB': 2, 'AAA': 3, 'CCC': 4, 'EEE': None})

    def test_command_loads_the_qualifying_and_recalculates(self):
        self.publish()
        call_command('griglia', anno=[2027], stdout=StringIO())
        self.assertEqual(self.scores(), self.expected(2, 1))

    def test_report_matches_official_points_and_driver_shares_add_up(self):
        self.publish()
        grid.download(self.ada, self.race)
        data = report(self.ada, self.season)
        totals = {row['name']: row['total'] for row in data['ranking']}
        self.assertEqual(totals, {'ada': 17, 'bruno': 8})
        self.assertEqual(sum(s.points for s in SessionScore.objects.all()), 25)
        self.assertEqual(sum(row['points'] for row in data['productive']), 25)
        mine = {row['code']: (row['votes'], row['base'], row['bonus'], row['ticks']) for row in data['my_drivers']}
        # La quota di 2 va al poleman vero (DDD), mai scelto da ada; EEE era la sua pole.
        self.assertEqual(mine, {'AAA': (1, 2, 2, 2), 'BBB': (1, 3, 2, 2), 'CCC': (1, 5, 1, 2),
                                'DDD': (0, 0, 2, 0), 'EEE': (1, 0, 0, 0)})
        self.assertEqual(data['my_totals']['points'], 17)
        for page in ('standings', 'dashboard', 'my_drivers'):
            self.client.force_login(self.ada.user)
            self.assertEqual(self.client.get(reverse(page)).status_code, 200)

    def test_cancelled_qualifying_gives_the_pole_share_to_the_winner(self):
        self.publish()
        services.cancel_session(self.ada, self.pole)
        data = report(self.ada, self.season)
        self.assertEqual(data['my_totals']['points'], 15)
        self.assertEqual({row['code']: row['bonus'] for row in data['my_drivers']}, {'AAA': 3, 'BBB': 1, 'CCC': 1})

    def test_comparison_uses_gains_without_changing_official_points(self):
        self.season.scoring_rules = '2026'
        self.season.save()
        self.publish()
        grid.download(self.ada, self.race)
        stored = self.scores()
        self.assertEqual(stored[self.ada.pk, 'race'], (9, 6, 0, 0))
        response = self.page('?regole=2027')
        self.assertContains(response, 'di cui 2 di guadagno')
        rows = {row['name']: row['total'] for row in response.context['league']['rows']}
        self.assertEqual(rows, {'ada': 17, 'bruno': 8})
        self.assertNotContains(self.page(), 'guadagno')
        self.assertEqual(self.scores(), stored)


class Season2027CommandTests(TestCase):
    def test_new_season_uses_the_2027_rules(self):
        call_command('stagione_2027', stdout=StringIO())
        self.assertEqual(Season.objects.get(year=2027).scoring_rules, '2027')
