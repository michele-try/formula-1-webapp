"""Regolamenti 2027 e 27bis: guadagni, penalità, massimo, migliori punteggi."""
from dataclasses import replace
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from . import grid, services
from .analytics import report
from .models import GridPosition, League, Membership, Revision, Season, SeasonMembership, SessionScore, VotingWindow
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

    def test_27bis_caps_each_driver_and_never_halves(self):
        for start, finish, qualifying, capped in (
                (11, 1, None, 10), (12, 1, None, 10), (22, 3, 22, 10), (10, 1, 10, 9), (1, 3, 1, 0)):
            with self.subTest(start=start, finish=finish):
                self.assertEqual(position_gain(start, finish, qualifying, max_gain=10), capped)
        bis = RULES['27bis']
        self.assertEqual((bis.max_gain, bis.halve_penalized), (10, False))
        self.assertEqual((RULE.max_gain, RULE.halve_penalized), (None, True))
        self.assertEqual(replace(bis, max_gain=None, halve_penalized=True), RULE)  # il resto è identico

    def test_owner_example_and_every_podium_combination(self):
        gains = {'P1': 1, 'P2': 2, 'P3': 0}
        self.assertEqual(score_session(RULE, {'P2'}, 'race', gains=gains).points, 5)  # Antonelli da P4 a P2
        for hits, points in (((), 0), (('P1',), 3), (('P3',), 4), (('P1', 'P2'), 8), (('P1', 'P2', 'P3'), 18)):
            for pole_hit in (False, True):  # la pole sbagliata non toglie il bonus podio
                self.assertEqual(score_session(RULE, set(hits), 'race', pole_hit, gains).points, points)
        self.assertEqual(score_session(RULE, {'pole'}, 'pole', gains=gains).points, 5)
        self.assertEqual((RULE.perfect_podium, RULE.perfect_weekend, RULE.podium_share), (15, 20, 2))

    def test_older_rules_ignore_gains(self):
        for code in ('2025', '2026'):
            score = score_session(RULES[code], {'P1'}, 'race', gains={'P1': 9})
            self.assertEqual((score.points, score.gain), (RULES[code].points['P1'], 0))


class VotingSetup(GridSetup):
    def ballot(self, session, letters):
        entries = {entry.driver.code: entry.pk for entry in session.entries.select_related('driver')}
        return {slot: str(entries[letter * 3]) for slot, letter in zip(services.SLOTS[session.kind], letters)}

    def vote(self, member, session, letters):
        services.vote(member, type(session.window).objects.get(pk=session.window_id), self.ballot(session, letters))

    def play(self, sessions, votes):
        """votes: giocatore → (pole, podio). Vota a finestra aperta, poi chiude tutte le sessioni."""
        now, day = timezone.now(), timezone.timedelta(days=1)
        VotingWindow.objects.update(closes_at=now + day)
        for member, letters in votes.items():
            for session, choice in zip(sessions, letters):
                self.vote(member, session, choice)
        VotingWindow.objects.update(closes_at=now - day)
        Revision.objects.update(submitted_at=now - day - timezone.timedelta(hours=2))  # prima della chiusura
        for session in sessions:
            session.refresh_from_db()

    def publish(self, sessions=None):
        for session, letters in zip(sessions or (self.pole, self.race), ('D', 'ABC')):
            services.publish(self.ada, session, self.ballot(session, letters))


class Rules2027Tests(VotingSetup, TestCase):
    """Podio AAA, BBB, CCC; griglia AAA 2, BBB 5, CCC 3; pole DDD."""

    def setUp(self):
        super().setUp()
        self.season.scoring_rules = '2027'
        self.season.save()
        self.web.races = [race(places=[('AAA', 2), ('BBB', 5), ('CCC', 3), ('DDD', 1), ('EEE', 4)])]
        self.web.qualifying = {'1': ['DDD', 'BBB', 'AAA', 'CCC', 'EEE']}  # BBB: da 2° a 5°, penalizzato
        self.play((self.pole, self.race), {self.ada: ('E', 'ABC'), self.bruno: ('D', 'ACB')})

    def scores(self):
        return {(s.prediction.member_id, s.prediction.session.kind): (s.base, s.podium_bonus, s.combined_bonus, s.gain)
                for s in SessionScore.objects.select_related('prediction__session')}

    def expected(self, ada_gain, bruno_gain):
        return {(self.ada.pk, 'pole'): (0, 0, 0, 0), (self.ada.pk, 'race'): (9, 6, 0, ada_gain),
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
        # Bonus podio 2 + 2 + 2, più i guadagni 1, 1 e 0. Il poleman vero (DDD), mai scelto, non riceve nulla.
        self.assertEqual(mine, {'AAA': (1, 2, 3, 2), 'BBB': (1, 3, 3, 2), 'CCC': (1, 4, 2, 2),
                                'EEE': (1, 0, 0, 0)})
        self.assertEqual(data['my_totals']['points'], 17)
        for page in ('standings', 'dashboard', 'my_drivers'):
            self.client.force_login(self.ada.user)
            self.assertEqual(self.client.get(reverse(page)).status_code, 200)

    def test_cancelled_qualifying_keeps_the_podium_shares(self):
        self.publish()
        services.cancel_session(self.ada, self.pole)
        data = report(self.ada, self.season)
        self.assertEqual(data['my_totals']['points'], 15)
        self.assertEqual({row['code']: row['bonus'] for row in data['my_drivers']}, {'AAA': 2, 'BBB': 2, 'CCC': 2})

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

    def test_27bis_comparison_keeps_the_penalized_gain_whole(self):
        self.publish()
        grid.download(self.ada, self.race)
        stored = self.scores()
        response = self.page('?regole=27bis')
        self.assertContains(response, 'di cui 4 di guadagno')  # AAA 1, BBB 3 intero, CCC 0
        self.assertContains(response, 'BBB (+3)')
        rows = {row['name']: row['total'] for row in response.context['league']['rows']}
        self.assertEqual(rows, {'ada': 19, 'bruno': 8})
        self.assertEqual(self.scores(), stored)

    def test_long_comebacks_differ_between_2027_and_27bis(self):
        self.publish()
        # AAA 20→1 dopo una penalità = 19; BBB 15→2 = 13; CCC 3→3 = 0. ada: 9 + 6 + guadagni.
        for code, position, qualifying in (('AAA', 20, 3), ('BBB', 15, 15), ('CCC', 3, 4)):
            GridPosition.objects.create(session=self.race, position=position, qualifying=qualifying,
                                        entry=self.race.entries.get(driver__code=code))
        for code, gains, totals in (
                ('2027', (22, 9), {'ada': 37, 'bruno': 16}),   # 19 // 2 + 13
                ('27bis', (20, 10), {'ada': 35, 'bruno': 17})):  # 10 + 10
            with self.subTest(code=code):
                Season.objects.update(scoring_rules=code)
                self.season.refresh_from_db()
                services.recalculate(self.weekend.__class__.objects.get(pk=self.weekend.pk))
                self.assertEqual(self.scores(), self.expected(*gains))
                data = report(self.ada, self.season)
                self.assertEqual({row['name']: row['total'] for row in data['ranking']}, totals)
                self.assertEqual(data['my_totals']['points'], totals['ada'])
                self.assertEqual(sum(row['points'] for row in data['productive']), sum(totals.values()))


class BestWeekendsTests(VotingSetup, TestCase):
    """Esito sempre pole D, podio ABC. Con le regole 2026: D + ABC = 25, solo ABC = 15, solo D = 5."""

    def gp(self, round_no, votes, publish=True):
        sessions = (self.pole, self.race) if round_no == 1 else self.make_weekend(round_no=round_no)[1:]
        self.play(sessions, votes)
        if publish:
            self.publish(sessions)
        return sessions

    def best(self, member=None, rules=None):
        return [(row['rank'], row['name'], row['weekend'].round_no, row['total'])
                for row in report(member or self.ada, self.season, scoring_rules=rules)['best_weekends']]

    def test_order_ties_and_one_row_per_player_in_the_standings(self):
        for name in ('carla', 'diego', 'elena'):  # iscritti senza voti: cinque righe in classifica
            self.enroll(name)
        self.assertEqual(self.best(), [])
        self.gp(1, {self.ada: ('D', 'ABC'), self.bruno: ('E', 'ABC')})
        self.gp(3, {self.ada: ('E', 'ABC'), self.bruno: ('E', 'ABC')})  # inserito prima del secondo
        self.gp(2, {self.bruno: ('E', 'ABC'), self.ada: ('E', 'ABC')})
        # A 15 punti: prima il round minore, poi il nome. Il sesto (bruno, GP 3) resta fuori.
        self.assertEqual(self.best(), [
            (1, 'ada', 1, 25), (2, 'bruno', 1, 15), (2, 'ada', 2, 15), (2, 'bruno', 2, 15), (2, 'ada', 3, 15)])
        SeasonMembership.objects.filter(member__user__username='elena').update(active=False)
        self.assertEqual(len(self.best()), 5)  # DNF: resta in classifica
        SeasonMembership.objects.filter(member__user__username='elena').delete()
        self.assertEqual(len(self.best()), 4)
        first, second = report(self.ada, self.season)['best_weekends'][:2]
        self.assertEqual([first[key] for key in ('me', 'pole', 'race', 'bonus')], [True, 5, 9, 11])
        self.assertEqual([second[key] for key in ('me', 'pole', 'race', 'bonus')], [False, 0, 9, 6])

    def enroll(self, name):
        member = Membership.objects.create(
            user=get_user_model().objects.create_user(name), league=self.ada.league)
        SeasonMembership.objects.create(member=member, season=self.season)

    def test_shared_first_place_and_no_zero_scores(self):
        self.enroll('carla'), self.enroll('diego')
        self.gp(1, {self.ada: ('E', 'ABC'), self.bruno: ('E', 'ABC')})
        self.gp(2, {self.ada: ('D', 'EAB'), self.bruno: ('E', 'EAB')})  # bruno: 0 punti
        self.gp(3, {self.ada: ('E', 'EAB')})  # ada 0, bruno assente
        self.assertEqual(self.best(), [(1, 'ada', 1, 15), (1, 'bruno', 1, 15), (3, 'ada', 2, 5)])

    def test_selected_rules_reorder_the_scores_without_writing(self):
        self.gp(1, {self.ada: ('D', 'EAB'), self.bruno: ('E', 'AEB')})
        GridPosition.objects.create(session=self.race, position=12, qualifying=12,
                                    entry=self.race.entries.get(driver__code='AAA'))
        stored = list(SessionScore.objects.order_by('pk').values())
        self.client.force_login(self.ada.user)
        for query, expected in (  # bruno: P1 = 2, più il guadagno 12→1
                ('', [('ada', 5, 0, 0, 5), ('bruno', 0, 2, 0, 2)]),
                ('?regole=2027', [('bruno', 0, 2, 11, 13), ('ada', 5, 0, 0, 5)]),
                ('?regole=27bis', [('bruno', 0, 2, 10, 12), ('ada', 5, 0, 0, 5)])):
            with self.subTest(query=query):
                response = self.client.get(reverse('standings') + query)
                self.assertContains(response, '<th scope="row">bruno</th><td>Prova</td>')  # giocatore e GP
                rows = response.context['best_weekends']
                self.assertEqual(
                    [tuple(row[key] for key in ('name', 'pole', 'race', 'bonus', 'total')) for row in rows], expected)
        self.assertEqual(list(SessionScore.objects.order_by('pk').values()), stored)

    def test_only_closed_sessions_with_an_official_result(self):
        self.gp(1, {self.ada: ('D', 'ABC')})
        self.gp(2, {self.ada: ('D', 'ABC')}, publish=False)
        self.assertEqual(self.best(), [(1, 'ada', 1, 25)])
        # Gara riaperta con un esito già registrato: resta visibile la sola pole.
        VotingWindow.objects.filter(pk=self.race.window_id).update(
            closes_at=timezone.now() + timezone.timedelta(days=1))
        self.assertEqual(self.best(), [(1, 'ada', 1, 5)])

    def test_other_leagues_stay_out(self):
        carla = Membership.objects.create(
            user=self.ada.user.__class__.objects.create_user('carla'), league=League.objects.create(name='Altra lega'))
        SeasonMembership.objects.create(season=self.season, member=carla)
        self.gp(1, {self.ada: ('D', 'EAB'), carla: ('D', 'ABC')})
        self.assertEqual(self.best(), [(1, 'ada', 1, 5)])
        self.assertEqual(self.best(carla), [(1, 'carla', 1, 25)])


class Season2027CommandTests(TestCase):
    def test_new_season_uses_the_2027_rules(self):
        call_command('stagione_2027', stdout=StringIO())
        self.assertEqual(Season.objects.get(year=2027).scoring_rules, '2027')
