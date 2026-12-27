import colorsys
from collections import Counter
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
import re

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import analytics
from .analytics import _pair_order, _rank, report
from .roster_2026 import TEAMS
from .models import (
    DEFAULT_TEAM_COLOR, Driver, League, Membership, Season, SeasonMembership, Session, SessionEntry, SessionScore, VotingWindow, Weekend,
)
from .services import cancel_session, close_window, publish, replace_entry, vote


class AnalyticsBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('demo', stdout=StringIO())
        cls.season = Season.objects.get(year=2027)
        cls.ada = Membership.objects.get(user__username='ada')
        cls.bruno = Membership.objects.get(user__username='bruno')
        for player in (cls.ada, cls.bruno):
            SeasonMembership.objects.get_or_create(member=player, season=cls.season)
        cls.now = timezone.now() - timedelta(minutes=1)
        VotingWindow.objects.update(opens_at=cls.now - timedelta(days=3))
        cls.pole, cls.race, cls.joint_pole, cls.joint_race = Session.objects.order_by(
            'weekend__round_no', 'kind'
        ).select_related('window')
        cls.podium = cls.data(cls.race, P1='NOR', P2='LEC', P3='VER')
        cls.qualification = cls.data(cls.pole, pole='NOR')
        cls.joint = {
            **cls.data(cls.joint_pole, pole='NOR'),
            **cls.data(cls.joint_race, P1='NOR', P2='LEC', P3='VER'),
        }

    @staticmethod
    def data(session, **slots):
        return {k: str(session.entries.get(driver__code=v).pk) for k, v in slots.items()}

    def submit(self, player, session, data, minutes=5):
        SeasonMembership.objects.get_or_create(member=player, season=session.weekend.season)
        with patch('game.services.timezone.now', return_value=self.now - timedelta(minutes=minutes)):
            vote(player, session.window, data)

    def close(self, session):
        with patch('game.services.timezone.now', return_value=self.now):
            close_window(self.ada, session.window)

    def assert_cumulative_matches_scores(self, data):
        """Cumulato, totale in classifica e SessionScore salvati coincidono."""
        for player in data['ranking']:
            stored = sum(s.points for s in SessionScore.objects.filter(
                prediction__member__user__username=player['name'],
                prediction__session__weekend__season=self.season,
            ))
            self.assertEqual(player['total'], stored)
            self.assertEqual(player['cumulative'][-1] if player['cumulative'] else 0, stored)


class MeanColorTests(AnalyticsBase):
    """Il colore della media resta affine alla squadra ma distinguibile."""

    @staticmethod
    def hsv(color):
        return colorsys.rgb_to_hsv(*(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))

    @staticmethod
    def luminance(color):
        # Calcolo WCAG indipendente da quello dell'applicazione.
        total = 0
        for i, weight in ((1, 0.2126), (3, 0.7152), (5, 0.0722)):
            c = int(color[i:i + 2], 16) / 255
            total += weight * (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
        return total

    def test_mean_color_contrast_format_and_hue(self):
        for color in (*TEAMS.values(), DEFAULT_TEAM_COLOR, '#000000', '#ffffff', '#00002a'):
            with self.subTest(color=color):
                mean = analytics._mean_color(color)
                self.assertRegex(mean, analytics.HEX_COLOR)
                low, high = sorted((self.luminance(color), self.luminance(mean)))
                self.assertGreaterEqual((high + 0.05) / (low + 0.05), 2)
                hue, saturation, _ = self.hsv(color)
                mean_hue, mean_saturation, _ = self.hsv(mean)
                if saturation == 0:
                    self.assertEqual(mean_saturation, 0)
                elif saturation >= 0.1:  # sotto, la tinta è dominata dall'arrotondamento
                    difference = abs((mean_hue - hue + 0.5) % 1 - 0.5) * 360
                    self.assertLessEqual(difference, 15)

    def test_mean_hue_rotates_by_the_short_way_without_passing_250_degrees(self):
        # Rosso (0°) scende a 348°, verde (120°) sale a 132°, 245° si ferma a 250°.
        for degrees, expected in ((0, 348), (120, 132), (245, 250), (255, 250)):
            with self.subTest(degrees=degrees):
                rgb = colorsys.hsv_to_rgb(degrees / 360, 0.8, 1)
                color = '#' + ''.join(f'{round(255 * c):02x}' for c in rgb)
                self.assertAlmostEqual(self.hsv(analytics._mean_color(color))[0] * 360, expected, delta=1)

    def test_both_potential_charts_expose_mean_color(self):
        data = report(self.ada, self.season)
        for key in ('potential_points_chart', 'potential_avg_chart', 'potential_ticks_chart'):
            self.assertTrue(data[key])
            for row in data[key]:
                self.assertEqual(row['mean_color'], analytics._mean_color(row['color']))


class AnalyticsTests(AnalyticsBase):
    def test_potential_and_lost_points_follow_official_results_and_exclude_bonuses(self):
        # NOR è sia poleman sia vincitore, LEC secondo, VER terzo.
        # Ogni giocatore può ottenere 7+3+4 = 14 punti base.
        self.submit(self.ada, self.pole, self.qualification)
        self.submit(self.ada, self.race, self.podium)
        self.submit(self.bruno, self.race, self.data(self.race, P1='HAM', P2='LEC', P3='NOR'))
        self.close(self.pole)
        self.close(self.race)
        initial = report(self.ada, self.season)
        self.assertTrue(all(row['points'] == 0 for row in initial['potential_drivers']))
        self.assertEqual(initial['potential_voter_count'], 2)
        for key in ('potential_points_chart', 'potential_ticks_chart'):
            self.assertTrue(all(row['width'] == row['mean_width'] == row['personal_width'] == 0
                                and row['mean'] == 0 for row in initial[key]))
        self.assertEqual(initial['my_lost_totals'], {'potential': 0, 'base': 0, 'lost': 0})
        self.assertEqual(initial['my_lost_tick_totals'], {'potential': 0, 'base': 0, 'lost': 0})
        self.assertEqual(initial['my_lost_drivers'], [])
        self.assertEqual(initial['my_lost_tick_drivers'], [])

        publish(self.ada, self.pole, self.qualification)
        pole_only = report(self.ada, self.season)
        self.assertEqual(pole_only['my_lost_tick_totals'], {'potential': 1, 'base': 1, 'lost': 0})
        publish(self.ada, self.race, self.podium)
        ada = report(self.ada, self.season)
        bruno = report(self.bruno, self.season)
        potential = {row['code']: row['points'] for row in ada['potential_drivers']}
        self.assertEqual({code: potential[code] for code in ('NOR', 'LEC', 'VER', 'HAM')},
                         {'NOR': 7, 'LEC': 3, 'VER': 4, 'HAM': 0})
        self.assertEqual(sum(potential.values()), 14)
        self.assertEqual(ada['potential_drivers'], bruno['potential_drivers'])
        self.assertEqual((ada['potential_voter_count'], bruno['potential_voter_count']), (2, 2))
        for key in ('potential_points_chart', 'potential_ticks_chart'):
            def group_view(data):
                return [(p['code'], p['points'], p['mean'], p['mean_width']) for p in data[key]]
            self.assertEqual(group_view(ada), group_view(bruno))
            for row in bruno[key]:
                self.assertGreaterEqual(row['width'], row['mean_width'])
                self.assertGreaterEqual(row['width'], row['personal_width'])
        points = {row['code']: row for row in bruno['potential_points_chart']}
        ticks = {row['code']: row for row in bruno['potential_ticks_chart']}
        self.assertEqual(list(points)[:3], ['NOR', 'VER', 'LEC'])
        self.assertEqual(list(ticks)[:3], ['NOR', 'LEC', 'VER'])
        self.assertEqual((points['NOR']['points'], points['NOR']['mean'], points['NOR']['personal']), (7, 3.5, 0))
        self.assertEqual((points['LEC']['points'], points['LEC']['mean'], points['LEC']['personal']), (3, 3, 3))
        self.assertEqual((ticks['NOR']['points'], ticks['NOR']['mean'], ticks['NOR']['personal']), (4, 2, 0))
        self.assertEqual((ticks['LEC']['points'], ticks['LEC']['mean'], ticks['LEC']['personal']), (2, 1.5, 1))
        self.assertEqual((ticks['LEC']['mean_width'], ticks['LEC']['personal_width']), (37.5, 25))
        self.assertEqual(bruno['potential_tick_scale'], 4)
        self.assertEqual(ada['potential_drivers'][0]['code'], 'NOR')
        self.assertEqual(ada['potential_drivers'][0]['width'], 100)
        self.assertEqual(ada['potential_scale'], 7)
        self.assertEqual(ada['my_lost_totals'], {'potential': 14, 'base': 14, 'lost': 0})
        self.assertEqual(bruno['my_lost_totals'], {'potential': 14, 'base': 3, 'lost': 11})
        self.assertEqual(ada['my_lost_drivers'], [])
        self.assertEqual(ada['my_lost_tick_drivers'], [])
        self.assertEqual(ada['my_lost_tick_totals'], {'potential': 8, 'base': 8, 'lost': 0})
        self.assertEqual(bruno['my_lost_tick_totals'], {'potential': 8, 'base': 1, 'lost': 7})
        self.assertEqual(ada['my_totals']['points'], 25)
        rows = {row['code']: (row['potential'], row['base'], row['lost'])
                for row in bruno['my_lost_drivers']}
        self.assertEqual(rows['NOR'], (7, 0, 7))
        self.assertNotIn('LEC', rows)
        self.assertEqual(rows['VER'], (4, 0, 4))
        self.assertEqual(list(rows), ['NOR', 'VER'])
        self.assertEqual([(row['code'], row['potential'], row['base'], row['lost'])
                          for row in bruno['my_lost_tick_drivers']],
                         [('NOR', 4, 0, 4), ('VER', 2, 0, 2), ('LEC', 2, 1, 1)])

        # PIA non è stato scelto da nessuno, ma dopo una rettifica è terzo.
        corrected = self.data(self.race, P1='NOR', P2='LEC', P3='PIA')
        for _ in range(2):
            publish(self.ada, self.race, corrected)
            data = report(self.ada, self.season)
            potential = {row['code']: row['points'] for row in data['potential_drivers']}
            self.assertEqual((potential['VER'], potential['PIA']), (0, 4))
            self.assertEqual(data['my_lost_totals'], {'potential': 14, 'base': 10, 'lost': 4})
            self.assertEqual(data['my_lost_tick_totals'], {'potential': 8, 'base': 3, 'lost': 5})
            self.assertEqual([(row['code'], row['lost']) for row in data['my_lost_tick_drivers']],
                             [('NOR', 2), ('PIA', 2), ('LEC', 1)])
        cancel_session(self.ada, self.pole)
        data = report(self.ada, self.season)
        self.assertEqual(data['my_lost_totals'], {'potential': 9, 'base': 5, 'lost': 4})
        self.assertEqual(data['my_lost_tick_totals'], {'potential': 6, 'base': 2, 'lost': 4})
        self.assertEqual(sum(row['points'] for row in data['potential_drivers']), 9)

        # Un'altra stagione non eredita i risultati né i punti personali.
        other = report(self.ada, Season.objects.create(year=2026))
        self.assertEqual(other['my_lost_totals'], {'potential': 0, 'base': 0, 'lost': 0})
        self.assertEqual(other['my_lost_tick_totals'], {'potential': 0, 'base': 0, 'lost': 0})
        self.assertEqual(sum(row['points'] for row in other['potential_drivers']), 0)

    def test_potential_independent_of_predictions_and_lost_points_private(self):
        self.close(self.pole)
        publish(self.ada, self.pole, self.qualification)
        data = report(self.bruno, self.season)
        self.assertEqual(data['potential_voter_count'], 0)
        for key in ('potential_points_chart', 'potential_ticks_chart'):
            self.assertTrue(all(row['mean'] is None and row['mean_width'] is None
                                and row['personal'] == 0 for row in data[key]))
        self.assertEqual(data['my_lost_totals'], {'potential': 5, 'base': 0, 'lost': 5})
        self.assertEqual(data['my_lost_tick_totals'], {'potential': 1, 'base': 0, 'lost': 1})
        self.submit(self.ada, self.race, self.data(self.race, P1='HAM', P2='NOR', P3='LEC'))
        # Un voto aperto di un altro partecipante non può modificare alcuna statistica.
        self.assertEqual(data, report(self.bruno, self.season))
        self.submit(self.bruno, self.race, self.podium)
        self.close(self.race)
        publish(self.ada, self.race, self.podium)
        self.client.force_login(self.ada.user)
        response = self.client.get(reverse('my_drivers'), {'member': self.bruno.pk})
        self.assertEqual(response.context['my_lost_totals'], {'potential': 14, 'base': 0, 'lost': 14})
        self.assertEqual(response.context['my_lost_tick_totals'], {'potential': 8, 'base': 0, 'lost': 8})
        self.client.force_login(self.bruno.user)
        response = self.client.get(reverse('my_drivers'), {'member': self.ada.pk})
        self.assertEqual(response.context['my_lost_totals'], {'potential': 14, 'base': 9, 'lost': 5})
        self.assertEqual(response.context['my_lost_tick_totals'], {'potential': 8, 'base': 6, 'lost': 2})

    def test_lost_points_sorted_by_loss_instead_of_available_points(self):
        self.submit(self.ada, self.pole, self.qualification)
        self.close(self.pole)
        self.close(self.race)
        publish(self.ada, self.pole, self.qualification)
        publish(self.ada, self.race, self.podium)
        data = report(self.ada, self.season)
        self.assertEqual([(row['code'], row['potential'], row['lost'])
                          for row in data['my_lost_drivers']],
                         [('VER', 4, 4), ('LEC', 3, 3), ('NOR', 7, 2)])
        self.assertEqual(data['my_lost_totals'], {'potential': 14, 'base': 5, 'lost': 9})
        self.assertEqual(data['my_lost_tick_totals'], {'potential': 8, 'base': 1, 'lost': 7})

    def test_potential_chart_uses_all_closed_voters_as_mean_denominator(self):
        # 17 pole di NOR = 85 punti disponibili. Sette votanti, uno sempre
        # errato, e un ottavo iscritto senza pronostici chiusi. I 40 centri
        # valgono 200 punti base: media 28,571..., Ada 30.
        members = [self.ada, self.bruno]
        for i in range(6):
            members.append(Membership.objects.create(
                league=self.ada.league, user=get_user_model().objects.create_user(f'pilota{i}'),
            ))
        counts = [6, 8, 7, 7, 6, 6, 0]
        SeasonMembership.objects.get_or_create(member=members[-1], season=self.season)
        winner = self.pole.entries.get(driver__code='NOR')
        loser = self.pole.entries.get(driver__code='HAM')
        for index in range(17):
            weekend = Weekend.objects.create(season=self.season, round_no=3 + index, name='GP')
            window = VotingWindow.objects.create(
                opens_at=self.now - timedelta(days=1), closes_at=self.now + timedelta(days=1),
            )
            pole = Session.objects.create(weekend=weekend, kind='pole', window=window)
            for entry in (winner, loser):
                SessionEntry.objects.create(session=pole, driver=entry.driver, team=entry.team, number=entry.number)
            for member, centers in zip(members[:7], counts):
                if index < centers:
                    self.submit(member, pole, self.data(pole, pole='NOR'))
                elif centers == 0 and index == 0:
                    self.submit(member, pole, self.data(pole, pole='HAM'))
            self.close(pole)
            publish(self.ada, pole, self.data(pole, pole='NOR'))

        data = report(self.ada, self.season)
        self.assertEqual(data['potential_voter_count'], 7)
        points = data['potential_points_chart'][0]
        ticks = data['potential_ticks_chart'][0]
        self.assertEqual((points['code'], points['points'], points['personal']), ('NOR', 85, 30))
        self.assertAlmostEqual(points['mean'], 200 / 7)
        self.assertEqual(round(points['mean'], 1), 28.6)
        self.assertAlmostEqual(points['mean_width'], 100 * (200 / 7) / 85)
        self.assertAlmostEqual(points['personal_width'], 100 * 30 / 85)
        self.assertEqual((ticks['code'], ticks['points'], ticks['personal']), ('NOR', 17, 6))
        self.assertAlmostEqual(ticks['mean'], 40 / 7)
        self.assertAlmostEqual(ticks['mean_width'], points['mean_width'])
        self.assertAlmostEqual(ticks['personal_width'], points['personal_width'])
        own = report(members[-1], self.season)['potential_points_chart'][0]
        self.assertEqual(own['personal'], 0)
        self.assertEqual(own['mean'], points['mean'])

    def test_imported_historical_player_only_appears_in_archived_season(self):
        historic = Membership.objects.create(
            user=get_user_model().objects.create_user('storico'),
            league=self.ada.league,
        )
        self.submit(historic, self.pole, self.qualification)
        self.close(self.pole)
        publish(self.ada, self.pole, self.qualification)
        historic.historical_only = True
        historic.save(update_fields=['historical_only'])
        current = report(self.ada, self.season)
        self.assertNotIn('storico', [row['name'] for row in current['ranking']])
        with self.assertRaises(PermissionDenied):
            report(historic, self.season)

        self.season.archived = True
        self.season.save(update_fields=['archived'])
        # Nello storico importato le iscrizioni provengono dai partecipanti del foglio.
        SeasonMembership.objects.filter(member=self.bruno, season=self.season).delete()
        archived = report(self.ada, self.season)
        self.assertEqual([(row['name'], row['total']) for row in archived['ranking']], [('storico', 5)])
        with self.assertRaises(PermissionDenied):
            report(historic, self.season)

    def test_driver_attribution_and_correction(self):
        self.submit(self.ada, self.pole, self.qualification)
        self.submit(self.ada, self.race, self.podium)
        self.close(self.pole)
        self.close(self.race)
        publish(self.ada, self.pole, self.qualification)
        publish(self.ada, self.race, self.podium)
        data = report(self.ada, self.season)
        self.assertEqual(data['ranking'][0]['total'], 25)
        self.assertEqual([(p['code'], p['points'], p['votes']) for p in data['pairs']],
                         [('NOR', 12, 2), ('VER', 7, 1), ('LEC', 6, 1)])
        self.assertEqual(data['productive'][0]['base'], 7)
        self.assertEqual(data['productive'][0]['bonus'], 5)
        hit_rows = {p['code']: p for p in data['productive_hit']}
        self.assertEqual((hit_rows['NOR']['ticks'], hit_rows['NOR']['votes']), (4, 2))
        self.assertEqual((hit_rows['LEC']['ticks'], hit_rows['LEC']['votes']), (2, 1))
        self.assertEqual(hit_rows['VER']['hit_rate'], 200)
        self.assertEqual(hit_rows['VER']['width'], 100)

        corrected = self.data(self.race, P1='NOR', P2='VER', P3='LEC')
        for _ in range(2):
            publish(self.ada, self.race, corrected)
            data = report(self.ada, self.season)
            self.assertEqual(data['ranking'][0]['total'], 7)
            self.assertEqual([p['points'] for p in data['productive']], [7, 0, 0])
            self.assertEqual(sum(p['votes'] for p in data['popular']), 4)
            self.assertEqual(data['productive_hit'][0]['hit_rate'], 100)
            self.assertEqual([(p['code'], p['ticks'], p['votes'], p['width'])
                              for p in data['productive_hit']],
                             [('NOR', 2, 2, 100), ('LEC', 0, 1, 0), ('VER', 0, 1, 0)])

    def test_two_rounds_ties_isolation_and_cumulative_points(self):
        other = Membership.objects.create(user=self.ada.user, league=League.objects.create(name='Altro'))
        for player in [self.ada, self.bruno, other]:
            self.submit(player, self.pole, self.qualification)
            self.submit(player, self.race, self.podium)
        self.submit(other, self.joint_race, self.joint)
        for session in [self.pole, self.race, self.joint_race]:
            self.close(session)
        publish(self.ada, self.pole, self.qualification)
        publish(self.ada, self.race, self.podium)
        publish(self.ada, self.joint_pole, self.joint)
        publish(self.ada, self.joint_race, self.joint)

        with self.assertNumQueries(7):
            data = report(self.ada, self.season)
        self.assertEqual([p['rank'] for p in data['ranking']], [1, 1])
        self.assertEqual([p['name'] for p in data['pairs'] if p['rank'] == 1], ['ada', 'bruno'])
        self.assertEqual(data['sent'], 4)
        for p in data['ranking']:
            self.assertEqual(p['cumulative'], [25, 25])
            self.assertEqual(p['cumulative'][-1], p['total'])
            self.assertEqual(sum(x['points'] for x in data['pairs'] if x['name'] == p['name']), p['total'])
        self.assertEqual(sum(p['points'] for p in data['productive']), 50)
        self.assertEqual(report(self.ada, Season.objects.create(year=2026))['sent'], 0)
        self.client.force_login(self.ada.user)
        self.assertContains(self.client.get(reverse('dashboard')), '1/2 occasioni giocate')
        self.assertContains(self.client.get(reverse('standings')), 'Assente')

    def test_privacy_on_open_session_and_revoked_access(self):
        self.submit(self.ada, self.pole, self.qualification)
        self.close(self.pole)
        publish(self.ada, self.pole, self.qualification)
        before = report(self.bruno, self.season)
        self.submit(self.ada, self.race, self.podium)
        self.assertEqual(before, report(self.bruno, self.season))
        self.assertEqual(before['sent'], 1)
        self.assertEqual(len(before['pairs']), 1)
        self.client.force_login(self.bruno.user)
        Membership.objects.filter(pk=self.bruno.pk).update(active=False)
        with self.assertRaises(PermissionDenied):
            report(self.bruno, self.season)
        for path in ('dashboard', 'standings'):
            self.assertEqual(self.client.get(reverse(path)).status_code, 403)

    def test_nonmember_cannot_read_either_page(self):
        self.client.force_login(get_user_model().objects.create_user('ospite'))
        for path in ('dashboard', 'standings'):
            self.assertEqual(self.client.get(reverse(path)).status_code, 403)

    def test_partial_votes_wrong_and_pending(self):
        partial = self.data(self.race, P1='VER', P3='LEC')
        self.submit(self.ada, self.race, dict(partial, confirm='yes'))
        self.close(self.pole)
        self.close(self.race)
        publish(self.ada, self.race, self.podium)
        data = report(self.ada, self.season)
        self.assertEqual(data['pending'], 1)
        row = data['breakdown'][0]['rows'][0]
        self.assertEqual(row['pole'], 'In attesa')
        self.assertEqual(row['race'], '0 · Errato')
        self.assertEqual([(s['chances'], s['played'], s.get('rate')) for s in data['accuracy']],
                         [(0, 0, None), (1, 1, 0), (1, 0, None), (1, 1, 0)])

    def test_last_save_joint_batch_and_inclusive_boundaries(self):
        self.submit(self.ada, self.race, self.podium, 20)
        self.submit(self.ada, self.race, self.podium, 5)
        self.submit(self.ada, self.pole, self.qualification, 15)
        self.submit(self.ada, self.joint_race, self.joint, 60)
        self.submit(self.bruno, self.race, self.podium, 360)
        self.submit(self.bruno, self.pole, self.qualification, 1440)
        self.submit(self.bruno, self.joint_race, self.joint, 1441)
        for session in [self.pole, self.race, self.joint_pole]:
            self.close(session)
        data = report(self.ada, self.season)
        self.assertEqual(data['timed'], 6)
        self.assertEqual(data['ranking'][0]['percentages'], [100/3]*3 + [0]*3)
        self.assertEqual(data['ranking'][1]['percentages'], [0]*3 + [100/3]*3)
        for player in data['ranking']:
            self.assertAlmostEqual(sum(player['percentages']), 100)

    def test_cancelled_session_is_labelled_and_excluded(self):
        self.submit(self.ada, self.pole, self.qualification)
        self.submit(self.bruno, self.pole, self.qualification)
        self.submit(self.ada, self.race, self.podium)
        self.close(self.pole)
        self.close(self.race)
        publish(self.ada, self.pole, self.qualification)
        cancel_session(self.ada, self.pole)
        publish(self.ada, self.race, self.podium)
        data = report(self.ada, self.season)
        self.assertEqual((data['pending'], data['official_count'], data['cancelled_count']), (0, 1, 1))
        rows = data['breakdown'][0]['rows']
        self.assertEqual([row['pole'] for row in rows], ['Annullata', 'Annullata'])
        # Gara mostra i punti base; i 6 del podio perfetto vanno nella colonna Bonus.
        self.assertEqual([(row['race'], row['bonus']) for row in rows], [(9, 6), ('Assente', '—')])
        self.assertEqual([(p['ticks'], p['votes'], p['hit_rate'])
                          for p in data['productive_hit']],
                         [(2, 1, 200)] * 3)
        # Pole: nessuna occasione né scelta; podio: tre occasioni giocate e centrate.
        self.assertEqual([(s['chances'], s['played'], s['hits']) for s in data['accuracy']],
                         [(0, 0, 0), (1, 1, 1), (1, 1, 1), (1, 1, 1)])
        self.assertEqual(sum(p['votes'] for p in data['popular']), 3)
        self.assertEqual([(p['name'], p['total'], p['rank']) for p in data['ranking']],
                         [('ada', 15, 1), ('bruno', 0, 2)])
        self.assert_cumulative_matches_scores(data)
        self.client.force_login(self.ada.user)
        page = self.client.get(reverse('dashboard'))
        self.assertContains(page, '0 in attesa di risultato · 1 annullata')
        self.assertContains(page, '0/0 occasioni giocate')

        # Annullata ma non ancora valutata: resta fuori anche da "in attesa".
        cancel_session(self.ada, self.race)
        data = report(self.ada, self.season)
        self.assertEqual((data['pending'], data['official_count'], data['cancelled_count']), (0, 0, 2))
        self.assertEqual(data['rounds'], [])
        self.assertEqual([p['total'] for p in data['ranking']], [0, 0])

    def test_cumulative_matches_ranking_with_cancelled_session(self):
        for player in [self.ada, self.bruno]:
            self.submit(player, self.pole, self.qualification)
            self.submit(player, self.joint_race, self.joint)
        self.submit(self.ada, self.race, self.podium)
        for session in [self.pole, self.race, self.joint_race]:
            self.close(session)
        publish(self.ada, self.pole, self.qualification)
        publish(self.ada, self.race, self.podium)
        cancel_session(self.ada, self.joint_pole)
        publish(self.ada, self.joint_race, self.joint)
        data = report(self.ada, self.season)
        # Monaco: pole annullata, quindi niente bonus combinato (solo 9 + 6 del podio).
        self.assertEqual({p['name']: p['cumulative'] for p in data['ranking']},
                         {'ada': [25, 40], 'bruno': [5, 20]})
        # Dal più recente: Monaco (round 2) è il primo weekend del dettaglio.
        self.assertEqual(data['breakdown'][0]['weekend'].round_no, 2)
        self.assertEqual(data['breakdown'][0]['rows'][0]['pole'], 'Annullata')
        self.assertEqual(data['pending'], 0)
        self.assert_cumulative_matches_scores(data)
        for p in data['ranking']:
            self.assertEqual(sum(x['points'] for x in data['pairs'] if x['name'] == p['name']), p['total'])

    def test_pick_on_replaced_driver_counts_as_miss(self):
        self.submit(self.ada, self.race, self.podium)
        self.close(self.race)
        leclerc = self.race.entries.get(driver__code='LEC')
        # Sostituto inventato: la sigla non deve esistere nella griglia della demo.
        replace_entry(self.ada, leclerc, dict(code='RIS', name='Pilota Riserva'))
        self.assertEqual(SessionEntry.objects.get(pk=leclerc.pk).status, SessionEntry.REPLACED)
        publish(self.ada, self.race, self.data(self.race, P1='NOR', P2='RIS', P3='VER'))
        data = report(self.ada, self.season)
        self.assertEqual(data['breakdown'][0]['rows'][0]['race'], 6)
        self.assertEqual([(s['label'], s['played'], s['hits']) for s in data['accuracy'][1:]],
                         [('P1', 1, 1), ('P2', 1, 0), ('P3', 1, 1)])
        self.assertIn(('ada', 'LEC', 1, 0), [(p['name'], p['code'], p['votes'], p['points'])
                                              for p in data['pairs']])
        self.assert_cumulative_matches_scores(data)
        # La regola è isolata in una costante: con False la posizione esce dalla precisione.
        with patch.object(analytics, 'INACTIVE_PICK_IS_MISS', False):
            data = report(self.ada, self.season)
        self.assertEqual([(s['played'], s['hits']) for s in data['accuracy'][1:]],
                         [(1, 1), (0, 0), (1, 1)])

    def test_three_players_two_tied_rank_1_1_3(self):
        rows = [dict(name=n, total=t) for n, t in [('ada', 10), ('bruno', 4), ('carla', 10)]]
        _rank(rows, 'total')
        self.assertEqual([(r['name'], r['rank']) for r in rows],
                         [('ada', 1), ('carla', 1), ('bruno', 3)])
        rows = [dict(name=n, total=t) for n, t in [('ada', 10), ('bruno', 4), ('carla', 4)]]
        _rank(rows, 'total')
        self.assertEqual([r['rank'] for r in rows], [1, 2, 2])

        carla = Membership.objects.create(
            user=get_user_model().objects.create_user('carla'), league=self.ada.league,
        )
        self.submit(self.ada, self.race, self.podium)
        self.submit(self.bruno, self.race, self.data(self.race, P1='NOR', P2='HAM', P3='ALO'))
        self.submit(carla, self.race, self.podium)
        self.close(self.race)
        publish(self.ada, self.race, self.podium)
        data = report(self.ada, self.season)
        self.assertEqual([(p['name'], p['total'], p['rank']) for p in data['ranking']],
                         [('ada', 15, 1), ('carla', 15, 1), ('bruno', 2, 3)])


class OwnerFeedbackTests(AnalyticsBase):
    """Riscontro del proprietario: colonna Bonus, dettaglio per weekend, Migliori amici, I miei piloti."""

    def play_both_weekends(self):
        """Ada perfetta a Monza, Bruno solo podio esatto; Monaco con pole esatta per entrambi."""
        self.submit(self.ada, self.pole, self.qualification)
        self.submit(self.bruno, self.pole, self.data(self.pole, pole='LEC'))
        for player in [self.ada, self.bruno]:
            self.submit(player, self.race, self.podium)
        self.submit(self.ada, self.joint_race, self.joint)
        self.submit(self.bruno, self.joint_race, {
            **self.data(self.joint_pole, pole='NOR'),
            **self.data(self.joint_race, P1='NOR', P2='VER', P3='HAM'),
        })
        for session in [self.pole, self.race, self.joint_race]:
            self.close(session)
        for session, data in [(self.pole, self.qualification), (self.race, self.podium),
                              (self.joint_pole, self.joint), (self.joint_race, self.joint)]:
            publish(self.ada, session, data)

    def test_pole_race_bonus_add_up_to_total(self):
        self.play_both_weekends()
        data = report(self.ada, self.season)
        self.assertEqual({p['name']: (p['pole'], p['race'], p['bonus'], p['total'])
                          for p in data['ranking']},
                         {'ada': (10, 18, 22, 50), 'bruno': (5, 11, 6, 22)})
        for player in data['ranking']:
            self.assertEqual(player['pole'] + player['race'] + player['bonus'], player['total'])
        number = lambda value: value if isinstance(value, int) else 0  # '0 · Errato', '—'
        for gp in data['breakdown']:
            for row in gp['rows']:
                self.assertEqual(number(row['pole']) + number(row['race']) + number(row['bonus']),
                                 row['total'])
        self.assert_cumulative_matches_scores(data)

        self.client.force_login(self.ada.user)
        page = self.client.get(reverse('standings'))
        html = page.content.decode()
        self.assertNotIn('(tu)', html)
        # Due tabelle per weekend e i migliori punteggi con intestazioni semplici, più la classifica ordinabile.
        self.assertEqual(html.count('<th>Bonus</th>'), 3)
        self.assertIn('<th data-sort-type="number" data-sort-first="descending">Bonus</th>', html)
        self.assertInHTML(
            '<tr class="personal medal medal-gold"><td data-sort="1">1°</td>'
            '<th scope="row" data-sort="ada">ada</th><td data-sort="10">10</td>'
            '<td data-sort="18">18</td><td data-sort="22">22</td>'
            '<td data-sort="50"><strong>50</strong></td></tr>', html,
        )
        self.assertInHTML(
            '<tr class="medal medal-silver"><td data-sort="2">2°</td>'
            '<th scope="row" data-sort="bruno">bruno</th><td data-sort="5">5</td>'
            '<td data-sort="11">11</td><td data-sort="6">6</td>'
            '<td data-sort="22"><strong>22</strong></td></tr>', html,
        )

    def test_breakdown_current_season_descending_collapsed(self):
        old = Season.objects.create(year=2026, archived=True)
        window = VotingWindow.objects.create(
            opens_at=self.now - timedelta(days=400), closes_at=self.now - timedelta(days=399),
        )
        Session.objects.create(
            weekend=Weekend.objects.create(season=old, round_no=9, name='Vecchio GP', circuit='X'),
            kind='pole', window=window,
        )
        future = VotingWindow.objects.create(
            opens_at=self.now - timedelta(days=1), closes_at=self.now + timedelta(days=30),
        )
        Session.objects.create(
            weekend=Weekend.objects.create(season=self.season, round_no=3, name='Futuro GP', circuit='Y'),
            kind='pole', window=future,
        )
        self.play_both_weekends()
        data = report(self.ada, self.season)
        self.assertEqual([gp['weekend'].round_no for gp in data['breakdown']], [2, 1])

        self.client.force_login(self.ada.user)
        html = self.client.get(reverse('standings')).content.decode()
        for name in ('Vecchio GP', 'Futuro GP'):
            self.assertNotIn(name, html)
        details = re.findall(r'<details[^>]*>\s*<summary>(.*?)</summary>', html, re.S)
        self.assertEqual(len(details), 2)
        self.assertIn('Monaco', details[0])
        self.assertIn('Monza', details[1])
        opened = re.findall(r'<details[^>]*>', html)
        self.assertEqual([' open' in tag for tag in opened], [True, False])

    def test_best_friends_one_row_per_player_with_tie_break(self):
        Driver.objects.filter(code='PIA').update(short_name='Abate')
        carla = Membership.objects.create(
            user=get_user_model().objects.create_user('carla'), league=self.ada.league,
        )
        Membership.objects.create(user=get_user_model().objects.create_user('dario'), league=self.ada.league)
        self.submit(self.ada, self.pole, self.qualification)
        self.submit(self.ada, self.race, self.podium)
        # Bruno: tutto sbagliato, HAM scelto due volte vince sugli altri a 0 punti.
        self.submit(self.bruno, self.pole, self.data(self.pole, pole='HAM'))
        self.submit(self.bruno, self.race, self.data(self.race, P1='HAM', P2='ALO', P3='STR'))
        # Carla: tre piloti a 0 punti e una scelta; vince il cognome alfabetico, non la sigla.
        self.submit(carla, self.race, self.data(self.race, P1='SAI', P2='ALO', P3='PIA'))
        self.close(self.pole)
        self.close(self.race)
        publish(self.ada, self.pole, self.qualification)
        publish(self.ada, self.race, self.podium)
        data = report(self.ada, self.season)
        self.assertEqual(
            [(p['name'], p['code'], p['surname'], p['points'], p['votes'], p['rank'])
             for p in data['best_friends']],
            [('ada', 'NOR', 'Norris', 12, 2, 1), ('bruno', 'HAM', 'Hamilton', 0, 2, 2),
             ('carla', 'PIA', 'Abate', 0, 1, 2)],
        )
        self.assertEqual(data['best_friends'][0]['color'], TEAMS['McLaren'])
        self.assertEqual(
            [(p['name'], p['code'], p['ticks'], p['hit_rate'], p['votes'], p['rank'])
             for p in data['best_friends_hit']],
            [('ada', 'NOR', 4, 200, 2, 1), ('bruno', 'HAM', 0, 0, 2, 2),
             ('carla', 'PIA', 0, 0, 1, 2)],
        )
        # Spareggio: punti, poi scelte, poi cognome.
        rows = [dict(points=4, votes=1, surname='Zeta', code='ZZZ'),
                dict(points=4, votes=2, surname='Beta', code='BBB'),
                dict(points=4, votes=2, surname='alfa', code='YYY'),
                dict(points=5, votes=1, surname='Omega', code='OOO')]
        self.assertEqual([r['code'] for r in sorted(rows, key=_pair_order)],
                         ['OOO', 'YYY', 'BBB', 'ZZZ'])

        self.client.force_login(self.bruno.user)
        html = self.client.get(reverse('dashboard')).content.decode()
        table = html[html.index('<h2>Migliori amici</h2>'):]
        table = table[:table.index('</section>')]
        # Tre righe in ciascuna delle tre modalità.
        self.assertEqual(table.count('<th scope="row">'), 9)
        self.assertIn(f'href="{reverse("my_drivers")}?stagione={self.season.selector}"', table)
        self.assertIn('style="--team:%s"' % TEAMS['McLaren'], table)
        self.assertIn('Norris <span class="pilot-code">NOR</span>', table)
        totals = table[:table.index('class="mode-avg"')]
        self.assertInHTML('<td>2°</td>', totals, count=2)
        # Per scelta: ada VER 7/1 = 7,0; bruno HAM 0/2 e carla Abate 0/1 a pari media.
        self.assertEqual(
            [(p['name'], p['code'], p['avg'], p['votes'], p['rank']) for p in data['best_friends_avg']],
            [('ada', 'VER', 7.0, 1, 1), ('bruno', 'HAM', 0.0, 2, 2), ('carla', 'PIA', 0.0, 1, 2)],
        )
        self.assertIn('<td><strong>7,0</strong></td>', table)

    def assert_redirected_like_dashboard(self, path):
        expected = self.client.get(reverse('dashboard'))
        response = self.client.get(path)
        self.assertEqual(response.status_code, expected.status_code)
        if expected.status_code == 302:
            self.assertEqual(response['Location'].split('?')[0], expected['Location'].split('?')[0])
        return response

    def test_my_drivers_owner_only(self):
        self.play_both_weekends()
        # Voto chiuso ma ancora senza esito ufficiale: escluso dalla pagina.
        other_pole = Session.objects.create(
            weekend=Weekend.objects.create(season=self.season, round_no=3, name='Spa', circuit='Spa'),
            kind='pole', window=VotingWindow.objects.create(
                opens_at=self.now - timedelta(days=1), closes_at=self.now + timedelta(days=1)),
        )
        SessionEntry.objects.create(session=other_pole, driver=Driver.objects.get(code='ALO'))
        self.submit(self.ada, other_pole, self.data(other_pole, pole='ALO'))
        self.close(other_pole)
        url = reverse('my_drivers')
        self.assertEqual(url, '/miei-piloti/')
        data = report(self.ada, self.season)
        totals = {p['name']: p['total'] for p in data['ranking']}

        for player, own, foreign in [(self.ada, 'NOR', 'HAM'), (self.bruno, 'HAM', 'ALO')]:
            self.client.force_login(player.user)
            # Un parametro utente viene ignorato: si vede sempre solo il titolare.
            for page in (self.client.get(url), self.client.get(url, {'utente': 'ada', 'member': 1})):
                self.assertEqual(page.status_code, 200)
                mine = page.context['my_drivers']
                name = player.user.username
                self.assertTrue(mine and all(p['name'] == name for p in mine))
                self.assertNotIn(foreign, [p['code'] for p in mine])
                self.assertIn(own, [p['code'] for p in mine])
                self.assertEqual(sum(p['points'] for p in mine), totals[name])
                self.assertEqual(page.context['my_totals']['points'], totals[name])
                self.assertEqual(sum(p['base'] + p['bonus'] for p in mine), totals[name])
                other = 'bruno' if name == 'ada' else 'ada'
                self.assertNotContains(page, other)
                self.assertContains(page, 'class="swatch"')
        self.client.force_login(self.ada.user)
        mine = {p['code']: p for p in self.client.get(url).context['my_drivers']}
        # Esempio della specifica a Monza (12 a NOR) più Monaco (altri 12 a NOR).
        self.assertEqual((mine['NOR']['votes'], mine['NOR']['base'], mine['NOR']['bonus']), (4, 14, 10))
        self.assertNotIn('ALO', mine)
        self.assertEqual(self.client.get(url).context['my_totals']['votes'], 8)
        self.assertEqual(self.client.post(url).status_code, 405)

        self.client.logout()
        response = self.assert_redirected_like_dashboard(url)
        self.assertEqual(response.status_code, 302)
        self.client.force_login(get_user_model().objects.create_user('ospite'))
        self.assertEqual(self.assert_redirected_like_dashboard(url).status_code, 403)
        Membership.objects.filter(pk=self.bruno.pk).update(active=False)
        self.client.force_login(self.bruno.user)
        self.assertEqual(self.assert_redirected_like_dashboard(url).status_code, 403)


class PotentialPerChoiceTests(AnalyticsBase):
    """Istogramma del potenziale «Per scelta», con valori calcolati a mano."""

    def play(self):
        # Esito: pole NOR; podio NOR, LEC, VER. ada prende la pole di NOR, LEC e
        # VER e sbaglia HAM; bruno non vota la pole e centra solo LEC.
        self.submit(self.ada, self.pole, self.qualification)
        self.submit(self.ada, self.race, self.data(self.race, P1='HAM', P2='LEC', P3='VER'))
        self.submit(self.bruno, self.race, self.data(self.race, P1='VER', P2='LEC', P3='HAM'))
        self.close(self.pole)
        self.close(self.race)
        publish(self.ada, self.pole, self.qualification)
        publish(self.ada, self.race, self.podium)

    @staticmethod
    def values(data):
        return {row['code']: (row['points'], row['mean'], row['personal'])
                for row in data['potential_avg_chart']}

    def test_owner_example_and_pooled_mean(self):
        # 14 punti su 4 posizioni = 3,5. Io: 10 punti in 5 scelte = 2. L'altro:
        # 5 punti in 1 scelta. Gruppo: 15/6 = 2,5 (la media delle medie sarebbe 3,5).
        pilots = {'NOR': dict(code='NOR', surname='Norris', color='#ff8000')}
        row, = analytics._potential_avg_chart(
            pilots, {'NOR': 14}, {'NOR': 4}, Counter({(1, 'NOR'): 10, (2, 'NOR'): 5}),
            Counter({(1, 'NOR'): 5, (2, 'NOR'): 1}), 1)
        self.assertEqual((row['points'], row['mean'], row['personal']), (3.5, 2.5, 2))
        self.assertEqual((row['points_note'], row['mean_note'], row['personal_note']),
                         (' (14/4)', ' (15/6)', ' (10/5)'))
        self.assertEqual((row['width'], row['mean_above'], row['exceeded']), (100, False, False))
        self.assertAlmostEqual(row['mean_width'], 100 * 2.5 / 3.5)
        self.assertAlmostEqual(row['personal_width'], 100 * 2 / 3.5)

    def test_values_scale_and_order_under_both_rules(self):
        self.play()
        for rule, order, nor, lec, ver in (
            ('2026', ['VER', 'NOR', 'LEC'], (3.5, 5, 5), (3, 3, 3), (4, 2, 4)),
            ('2025', ['NOR', 'LEC', 'VER'], (4.5, 5, 5), (2, 2, 2), (1, 0.5, 1)),
        ):
            with self.subTest(rule=rule):
                data = report(self.ada, self.season, scoring_rules=rule)
                rows = {row['code']: row for row in data['potential_avg_chart']}
                self.assertEqual([row['code'] for row in data['potential_avg_chart']][:3], order)
                values = self.values(data)
                self.assertEqual((values['NOR'], values['LEC'], values['VER']), (nor, lec, ver))
                # Nessuna posizione ma scelto da entrambi: zero. Mai scelto: mancante.
                self.assertEqual(values['HAM'], (0, 0, 0))
                self.assertEqual(values['PIA'], (0, None, None))
                self.assertEqual((rows['HAM']['marker'], rows['PIA']['marker']), (True, False))
                # La scala è 5, il valore di ada su NOR, non il potenziale massimo.
                self.assertAlmostEqual(rows['NOR']['width'], 20 * nor[0])
                self.assertEqual((rows['NOR']['mean_width'], rows['NOR']['personal_width']), (100, 100))
                self.assertEqual([code for code, row in rows.items() if row['exceeded']], ['NOR'])
                self.assertTrue(rows['NOR']['mean_above'])
                self.assertFalse(rows['LEC']['mean_above'])
                for row in rows.values():
                    self.assertLessEqual(max(row['width'], row['mean_width'] or 0, row['personal_width'] or 0), 100)

    def test_only_my_value_above_the_bar(self):
        # Barra 7/2 = 3,5; io 5/1 = 5; gruppo 5/2 = 2,5: la media resta davanti.
        pilots = {'NOR': dict(code='NOR', surname='Norris', color='#ff8000')}
        row, = analytics._potential_avg_chart(
            pilots, {'NOR': 7}, {'NOR': 2}, Counter({(1, 'NOR'): 5, (2, 'NOR'): 0}),
            Counter({(1, 'NOR'): 1, (2, 'NOR'): 1}), 1)
        self.assertEqual((row['points'], row['mean'], row['personal']), (3.5, 2.5, 5))
        self.assertEqual((row['personal_width'], row['mean_above'], row['exceeded']), (100, False, True))

    def test_missing_values_are_dashes_and_numbers_are_localised(self):
        self.play()
        self.client.force_login(self.bruno.user)
        html = self.client.get(reverse('dashboard')).content.decode()
        panel = html[html.index('<div class="potential-avg" data-potential-panel>'):
                     html.index('<div class="potential-ticks" data-potential-panel>')]
        columns = {code: column for column in panel.split('<li class="potential-column"')[1:]
                   for code in re.findall(r'class="potential-code">(\w+)<', column)}
        nor = 'NOR · Norris — Potenziale: 3,5 (7/2) · Media gruppo: 5,0 (5/1) · Tu: —'
        self.assertIn(f'aria-label="{nor}" title="{nor}"', columns['NOR'])
        self.assertIn('data-potential="3,5 (7/2)" data-mean="5,0 (5/1)" data-personal="—"', columns['NOR'])
        self.assertNotIn('potential-personal', columns['NOR'])
        # Media più alta: dietro la barra della squadra, che resta visibile.
        self.assertLess(columns['NOR'].index('potential-mean'), columns['NOR'].index('potential-bar'))
        self.assertLess(columns['VER'].index('potential-bar'), columns['VER'].index('potential-mean'))
        self.assertIn('height="70.0"', columns['NOR'])
        self.assertIn('potential-value-inside', columns['NOR'])
        self.assertNotIn('potential-value-inside', columns['VER'])
        self.assertIn('data-potential="0,0" data-mean="0,0 (0/2)" data-personal="0,0 (0/1)"', columns['HAM'])
        self.assertIn('potential-personal', columns['HAM'])
        self.assertIn('data-potential="0,0" data-mean="—" data-personal="—"', columns['PIA'])
        self.assertNotIn('potential-mean', columns['PIA'])

    def test_cancelled_session_leaves_every_count(self):
        self.play()
        cancel_session(self.ada, self.pole)
        values = self.values(report(self.ada, self.season))
        # Senza pole: NOR vale 2 punti in una posizione e nessuno lo ha scelto.
        self.assertEqual(values['NOR'], (2, None, None))
        self.assertEqual(values['VER'], (4, 2, 4))

    def test_pending_session_has_no_choices(self):
        self.submit(self.ada, self.pole, self.qualification)
        self.close(self.pole)
        data = report(self.ada, self.season)
        self.assertEqual(data['potential_voter_count'], 1)
        self.assertEqual(self.values(data)['NOR'], (0, None, None))

    def test_nonparticipant_sees_group_only(self):
        self.play()
        outsider = Membership.objects.create(
            user=get_user_model().objects.create_user('noniscritto'), league=self.ada.league)
        data = report(outsider, self.season)
        self.assertFalse(data['season_participant'])
        self.assertEqual(self.values(data)['NOR'], (3.5, 5, None))
        self.assertTrue(all(row['personal'] is None and row['personal_width'] is None and not row['marker']
                            for row in data['potential_avg_chart']))
        self.client.force_login(outsider.user)
        html = self.client.get(reverse('dashboard')).content.decode()
        self.assertNotIn('potential-personal"', html)
        self.assertIn('Media gruppo: 5,0 (5/1) · Tu: —', html)


class NonVoterChartTests(AnalyticsBase):
    """Iscritto che non ha mai votato: fuori dai grafici, presente in classifica."""

    def setUp(self):
        self.carla = Membership.objects.create(
            user=get_user_model().objects.create_user('carla'), league=self.ada.league,
        )
        SeasonMembership.objects.create(member=self.carla, season=self.season)
        self.submit(self.ada, self.pole, self.qualification)
        # Bruno vota e sbaglia: 0 punti, ma compare nei grafici.
        self.submit(self.bruno, self.pole, self.data(self.pole, pole='LEC'))
        self.close(self.pole)
        publish(self.ada, self.pole, self.qualification)

    def test_charts_hide_only_members_who_never_voted(self):
        data = report(self.ada, self.season)
        self.assertEqual([p['name'] for p in data['profiles']], ['bruno', 'ada'])
        bruno = next(p for p in data['profiles'] if p['name'] == 'bruno')
        self.assertEqual((bruno['total'], bruno['cumulative'], bruno['sent']), (0, [0], 1))
        self.assertEqual(data['sent'], 2)
        self.assertEqual([p['name'] for p in data['best_friends']], ['ada', 'bruno'])
        page = self.client
        page.force_login(self.ada.user)
        html = page.get(reverse('dashboard')).content.decode()
        self.assertNotIn('carla', html)
        self.assertIn('bruno <strong>0 pt</strong>', html)
        # Due linee dei punti (più l'alone bianco della propria) e due profili
        # dell'anticipo, nessuno per carla.
        self.assertEqual(html.count('<polyline'), 5)
        self.assertEqual(html.count('class="plot-halo"'), 1)

    def test_ranking_unchanged_by_non_voter(self):
        with_carla = report(self.ada, self.season)
        self.assertEqual([(p['name'], p['total'], p['rank']) for p in with_carla['ranking']],
                         [('ada', 5, 1), ('bruno', 0, 2), ('carla', 0, 2)])
        self.assertEqual([r['name'] for r in with_carla['breakdown'][0]['rows']],
                         ['ada', 'bruno', 'carla'])
        self.assertEqual(with_carla['breakdown'][0]['rows'][2]['pole'], 'Assente')
        self.client.force_login(self.ada.user)
        self.assertContains(self.client.get(reverse('standings')), 'carla')

    def test_non_voter_sees_charts_without_herself(self):
        data = report(self.carla, self.season)
        self.assertFalse(data['voted'])
        self.assertTrue(report(self.bruno, self.season)['voted'])
        self.assertEqual([p['name'] for p in data['profiles']], ['ada', 'bruno'])
        self.client.force_login(self.carla.user)
        html = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn('Nessun pronostico in questa stagione.', html)
        self.assertNotRegex(html, r'\d+/\d+ occasioni giocate')
        self.assertNotIn('plot-me', html)


def _contrast_on_white(color):
    def channel(value):
        value /= 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(int(color[i:i + 2], 16)) for i in (1, 3, 5))
    return 1.05 / (0.2126 * r + 0.7152 * g + 0.0722 * b + 0.05)


class OwnerRequestsTests(AnalyticsBase):
    """Richieste del proprietario: colori, media per scelta, ordine per weekend,
    medaglie e classifica ordinabile."""

    PILOTS = {code: dict(code=code, surname=surname, color='#123456') for code, surname in [
        ('NOR', 'Norris'), ('LEC', 'Leclerc'), ('VER', 'Verstappen'), ('HAM', 'Hamilton'),
        ('PIA', 'Piastri'), ('SAI', 'Sainz'), ('ALO', 'Alonso'),
    ]}

    def test_hit_rate_bars_relative_to_observed_maximum(self):
        from collections import Counter
        from .analytics import _drivers
        players = {1: dict(name='ada', me=True)}
        choices = Counter({(1, 'NOR'): 1, (1, 'LEC'): 1, (1, 'VER'): 1})
        ticks = Counter({(1, 'NOR'): 2, (1, 'LEC'): 1})
        data = _drivers(players, choices, Counter(), Counter(), self.PILOTS, ticks)
        self.assertEqual(
            [(p['code'], p['hit_rate'], p['width']) for p in data['productive_hit']],
            [('NOR', 200, 100), ('LEC', 100, 50), ('VER', 0, 0)],
        )
        data = _drivers(players, choices, Counter(), Counter(), self.PILOTS)
        self.assertEqual([(p['hit_rate'], p['width']) for p in data['productive_hit']],
                         [(0, 0)] * 3)

    def test_per_choice_average_hand_example_and_tie_break(self):
        """Esempio calcolato a mano.

        ada:   NOR 3 scelte 14 pt (10 base + 4 bonus), LEC 1 scelta 5 pt, VER 2 scelte 10 pt
        bruno: HAM 2 scelte 0 pt, LEC 1 scelta 3 pt, PIA 2 scelte 10 pt, SAI 1 scelta 5 pt
        carla: ALO 1 scelta 4 pt
        Per pilota: NOR 14/3 = 4,67; LEC 8/2 = 4,0; VER 10/2 = 5,0; HAM 0/2 = 0;
        PIA 10/2 = 5,0; SAI 5/1 = 5,0; ALO 4/1 = 4,0.
        Ordine per scelta: PIA e VER (5,0 e 2 scelte, cognome P < V), SAI (5,0 e
        1 scelta), NOR, LEC (4,0 e 2 scelte) prima di ALO (4,0 e 1 scelta), HAM.
        """
        from collections import Counter
        from .analytics import _drivers
        players = {1: dict(name='ada', me=True), 2: dict(name='bruno', me=False),
                   3: dict(name='carla', me=False)}
        choices, base, bonuses = Counter(), Counter(), Counter()
        for pk, code, votes, points, bonus in [
            (1, 'NOR', 3, 10, 4), (1, 'LEC', 1, 5, 0), (1, 'VER', 2, 10, 0),
            (2, 'HAM', 2, 0, 0), (2, 'LEC', 1, 3, 0), (2, 'PIA', 2, 10, 0), (2, 'SAI', 1, 5, 0),
            (3, 'ALO', 1, 4, 0),
        ]:
            choices[pk, code], base[pk, code], bonuses[pk, code] = votes, points, bonus
        data = _drivers(players, choices, base, bonuses, self.PILOTS)

        # Totali: NOR 14, poi PIA e VER a 10 (a pari punti, ordine di sigla come oggi).
        self.assertEqual([p['code'] for p in data['productive']][:3], ['NOR', 'PIA', 'VER'])
        averages = [(p['code'], round(p['avg'], 2), p['votes']) for p in data['productive_avg']]
        self.assertEqual(averages, [
            ('PIA', 5.0, 2), ('VER', 5.0, 2), ('SAI', 5.0, 1), ('NOR', 4.67, 3),
            ('LEC', 4.0, 2), ('ALO', 4.0, 1), ('HAM', 0.0, 2),
        ])
        self.assertEqual([p['width'] for p in data['productive_avg']], [100, 100, 100, 93, 80, 80, 0])
        # Totali invariati dalla nuova vista.
        self.assertEqual(sum(p['points'] for p in data['productive_avg']), 51)

        # Migliori amici per scelta: ada LEC 5,0 (1 scelta) contro VER 5,0 (2
        # scelte) → VER; bruno PIA 5,0 (2) contro SAI 5,0 (1) → PIA; carla ALO.
        # ada e bruno pari per media e scelte: posizione condivisa, ordine per nome.
        self.assertEqual(
            [(p['name'], p['code'], p['avg'], p['votes'], p['rank']) for p in data['best_friends_avg']],
            [('ada', 'VER', 5.0, 2, 1), ('bruno', 'PIA', 5.0, 2, 1), ('carla', 'ALO', 4.0, 1, 3)],
        )
        # La vista Totali resta quella approvata: ada NOR 14, bruno PIA 10, carla ALO 4.
        self.assertEqual([(p['name'], p['code'], p['points']) for p in data['best_friends']],
                         [('ada', 'NOR', 14), ('bruno', 'PIA', 10), ('carla', 'ALO', 4)])

    def test_per_choice_view_on_dashboard(self):
        OwnerFeedbackTests.play_both_weekends(self)
        data = report(self.ada, self.season)
        nor = next(p for p in data['productive_avg'] if p['code'] == 'NOR')
        # ada: 24 punti su 4 scelte di NOR; bruno: pole Monaco 5 + P1 Monza 2+2 + P1 Monaco 2 = 11 su 3.
        self.assertEqual((nor['points'], nor['votes']), (35, 7))
        self.assertAlmostEqual(nor['avg'], 35 / 7)
        self.client.force_login(self.ada.user)
        html = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn('<b>5,0 pt per scelta</b>', html)
        for name in ('piloti', 'amici'):
            self.assertInHTML(
                f'<input type="radio" name="vista-{name}" id="vista-{name}-totali" value="totali" checked>', html)
            self.assertInHTML(
                f'<input type="radio" name="vista-{name}" id="vista-{name}-media" value="media">', html)
        self.assertEqual(html.count('<fieldset class="mode-switch">'), 3)
        self.assertInHTML(
            '<input type="radio" name="vista-potenziale" id="vista-potenziale-punti" value="punti" checked>', html)
        self.assertInHTML(
            '<input type="radio" name="vista-potenziale" id="vista-potenziale-tick" value="tick">', html)
        switch = html[html.index('id="vista-potenziale-punti"'):]
        self.assertEqual(re.findall(r'<label for="vista-potenziale-\w+">(.*?)</label>', switch),
                         ['Totali', 'Per scelta', 'Tick'])
        # Senza JavaScript la vista Totali precede quella Per scelta nel documento.
        self.assertLess(html.index('class="mode-total"'), html.index('class="mode-avg"'))

    def test_weekend_rows_by_weekend_points_then_name(self):
        carla = Membership.objects.create(
            user=get_user_model().objects.create_user('carla'), league=self.ada.league,
        )
        # Weekend: carla 15 (podio esatto), ada 5 e bruno 5 (pole esatta), dario 0.
        dario = Membership.objects.create(
            user=get_user_model().objects.create_user('dario'), league=self.ada.league,
        )
        self.submit(self.ada, self.pole, self.qualification)
        self.submit(self.bruno, self.pole, self.qualification)
        self.submit(carla, self.race, self.podium)
        self.submit(dario, self.pole, self.data(self.pole, pole='HAM'))
        self.close(self.pole)
        self.close(self.race)
        publish(self.ada, self.pole, self.qualification)
        publish(self.ada, self.race, self.podium)
        data = report(self.ada, self.season)
        self.assertEqual([(r['name'], r['total']) for r in data['breakdown'][0]['rows']],
                         [('carla', 15), ('ada', 5), ('bruno', 5), ('dario', 0)])
        self.client.force_login(self.ada.user)
        html = self.client.get(reverse('standings')).content.decode()
        weekend = html[html.index('<details'):]
        self.assertEqual(re.findall(r'<th scope="row">(\w+)</th>', weekend),
                         ['carla', 'ada', 'bruno', 'dario'])

    def test_medals_follow_shared_positions(self):
        self.assertEqual(analytics._medal(dict(total=10, rank=1)), 'gold')
        self.assertEqual(analytics._medal(dict(total=10, rank=2)), 'silver')
        self.assertEqual(analytics._medal(dict(total=10, rank=3)), 'bronze')
        self.assertEqual(analytics._medal(dict(total=10, rank=4)), '')
        # A zero punti nessuna medaglia, anche in prima posizione.
        self.assertEqual(analytics._medal(dict(total=0, rank=1)), '')

        carla = Membership.objects.create(
            user=get_user_model().objects.create_user('carla'), league=self.ada.league,
        )
        dario = Membership.objects.create(
            user=get_user_model().objects.create_user('dario'), league=self.ada.league,
        )
        self.submit(self.ada, self.race, self.podium)
        self.submit(carla, self.race, self.podium)
        self.submit(self.bruno, self.race, self.data(self.race, P1='NOR', P2='HAM', P3='ALO'))
        self.submit(dario, self.race, self.data(self.race, P1='ALO', P2='HAM', P3='NOR'))
        self.close(self.race)
        publish(self.ada, self.race, self.podium)
        data = report(self.ada, self.season)
        # Posizioni 1, 1, 3: due ori e un bronzo; dario a 0 punti senza medaglia.
        self.assertEqual([(p['name'], p['rank'], p['medal']) for p in data['ranking']],
                         [('ada', 1, 'gold'), ('carla', 1, 'gold'), ('bruno', 3, 'bronze'),
                          ('dario', 4, '')])
        self.client.force_login(self.bruno.user)
        html = self.client.get(reverse('standings')).content.decode()
        table = html[html.index('<tbody>'):html.index('</tbody>')]
        classes = re.findall(r'<tr(?: class="([^"]*)")?>', table)
        self.assertEqual(classes, ['medal medal-gold', 'medal medal-gold',
                                   'personal medal medal-bronze', ''])
        self.assertNotIn('medal-silver', table)

    def test_standings_sort_attributes(self):
        OwnerFeedbackTests.play_both_weekends(self)
        self.client.force_login(self.bruno.user)
        html = self.client.get(reverse('standings')).content.decode()
        self.assertIn('<section class="card stats-table" data-sortable>', html)
        self.assertIn('<table aria-label="Classifica della stagione">', html)
        head = html[html.index('<thead>'):html.index('</thead>')]
        headers = re.findall(r'<th ([^>]*)>([^<]*)</th>', head)
        self.assertEqual([label for _, label in headers],
                         ['Pos.', 'Giocatore', 'Pole', 'Gara', 'Bonus', 'Totale'])
        types = [re.search(r'data-sort-type="(\w+)"', attrs).group(1) for attrs, _ in headers]
        self.assertEqual(types, ['number', 'text', 'number', 'number', 'number', 'number'])
        # Ordine predefinito (anche senza JavaScript): per posizione crescente.
        self.assertEqual(['aria-sort="ascending"' in attrs for attrs, _ in headers],
                         [True, False, False, False, False, False])
        body = html[html.index('<tbody>'):html.index('</tbody>')]
        rows = re.findall(r'<tr[^>]*>(.*?)</tr>', body, re.S)
        values = [re.findall(r'data-sort="([^"]*)"', row) for row in rows]
        # Valori grezzi numerici, senza il simbolo «°»: l'ordinamento è numerico.
        self.assertEqual(values, [['1', 'ada', '10', '18', '22', '50'],
                                  ['2', 'bruno', '5', '11', '6', '22']])
        self.assertIn('game/sortable.js', html)

    def test_player_colors_stable_and_distinct(self):
        self.assertEqual(len(set(analytics.COLORS)), 10)
        for color in analytics.COLORS:
            self.assertRegex(color, analytics.HEX_COLOR)
            self.assertGreaterEqual(_contrast_on_white(color), 3)
        league = self.ada.league
        extra = [
            Membership.objects.create(user=get_user_model().objects.create_user(name), league=league)
            for name in ('zoe', 'carla', 'ugo', 'elio', 'fede', 'gina', 'ivo', 'luca', 'mara')
        ]
        players = [self.ada, self.bruno, *extra]
        for player in players:
            self.submit(player, self.pole, self.qualification)
        self.close(self.pole)
        publish(self.ada, self.pole, self.qualification)

        seen = []
        for viewer in (self.ada, self.bruno, extra[0]):
            for _ in range(2):
                data = report(viewer, self.season)
                seen.append({p['name']: (p['color'], p['dashed']) for p in data['profiles']})
        self.assertTrue(all(colors == seen[0] for colors in seen))
        # Ordine d'iscrizione (pk): i primi dieci hanno dieci colori diversi, l'undicesimo ricomincia tratteggiato.
        by_pk = [m.user.username for m in sorted(players, key=lambda m: m.pk)]
        self.assertEqual([seen[0][name] for name in by_pk],
                         [(c, False) for c in analytics.COLORS] + [(analytics.COLORS[0], True)])

        self.client.force_login(self.bruno.user)
        html = self.client.get(reverse('dashboard')).content.decode()
        start = html.index('data-legend="cumulati"')
        legend = html[start:html.index('</svg>', start)]
        for name in by_pk:
            color = seen[0][name][0]
            item = re.search(r'<span class="key-item[^"]*" data-series="(\d+)" style="--series:([^"]+)">'
                             r'(?:<b class="plot-me">)?' + name + r'\b', legend)
            self.assertIsNotNone(item, name)
            self.assertEqual(item.group(2), color)
            # La stessa serie nel grafico ha lo stesso colore.
            self.assertRegex(legend, r'<g data-series="%s">\s*(?:<polyline class="plot-halo"[^>]*>\s*)?'
                                     r'<polyline [^>]*stroke="%s"' % (item.group(1), color))
        self.assertIn('stroke-dasharray="6 4"', legend)
        self.assertIn('<b class="plot-me">bruno</b>', legend)
        self.assertIn('game/charts.js', html)


class VersusTests(AnalyticsBase):
    """Versus nella precisione: le barre di un altro giocatore sopra le proprie."""

    def setUp(self):
        league = self.ada.league
        self.carla = Membership.objects.create(  # iscritta che non vota (gestore)
            user=get_user_model().objects.create_user('carla'), league=league,
        )
        SeasonMembership.objects.create(member=self.carla, season=self.season)
        self.dario = Membership.objects.create(  # vota, poi lascia la lega
            user=get_user_model().objects.create_user('dario'), league=league,
        )
        self.elio = Membership.objects.create(  # vota, poi l'account è disattivato
            user=get_user_model().objects.create_user('elio'), league=league,
        )
        self.ospite = Membership.objects.create(  # vota in un'altra lega
            user=get_user_model().objects.create_user('ospite'),
            league=League.objects.create(name='Altra'),
        )
        # Ada: pole e podio esatti. Bruno: pole sbagliata, P1 esatto, P2 sbagliato, P3 vuoto.
        self.submit(self.ada, self.pole, self.qualification)
        self.submit(self.ada, self.race, self.podium)
        self.submit(self.bruno, self.pole, self.data(self.pole, pole='LEC'))
        self.submit(self.bruno, self.race, dict(self.data(self.race, P1='NOR', P2='VER'), confirm='yes'))
        for player in (self.dario, self.elio, self.ospite):
            self.submit(player, self.pole, self.qualification)
        self.close(self.pole)
        self.close(self.race)
        publish(self.ada, self.pole, self.qualification)
        publish(self.ada, self.race, self.podium)
        Membership.objects.filter(pk=self.dario.pk).update(active=False)
        get_user_model().objects.filter(pk=self.elio.user_id).update(is_active=False)

    @staticmethod
    def table(accuracy):
        return [(s['label'], s['hits'], s['played'], s['chances'], s.get('rate')) for s in accuracy]

    BRUNO = [('Pole Q3', 0, 1, 1, 0), ('P1', 1, 1, 1, 100), ('P2', 0, 1, 1, 0), ('P3', 0, 0, 1, None)]
    ADA = [('Pole Q3', 1, 1, 1, 100), ('P1', 1, 1, 1, 100), ('P2', 1, 1, 1, 100), ('P3', 1, 1, 1, 100)]

    def test_valid_versus_matches_rival_own_accuracy(self):
        data = report(self.ada, self.season, versus=str(self.bruno.pk))
        self.assertEqual([r['name'] for r in data['versus_options']], ['bruno'])
        self.assertEqual(data['versus']['name'], 'bruno')
        # Coincide con la precisione che bruno vede di sé, conteggiata a mano sopra.
        self.assertEqual(self.table(data['versus']['accuracy']), self.BRUNO)
        self.assertEqual(self.table(report(self.bruno, self.season)['accuracy']), self.BRUNO)
        self.assertEqual(self.table(data['accuracy']), self.ADA)
        self.assertEqual([self.table([s['other']])[0] for s in data['accuracy']], self.BRUNO)
        # Colori dalla palette stabile, gli stessi dei punti cumulati.
        colors = {p['name']: p['color'] for p in data['profiles']}
        self.assertEqual((data['my_color'], data['versus']['color']), (colors['ada'], colors['bruno']))
        # Senza versus la propria precisione non cambia.
        self.assertEqual(report(self.ada, self.season)['accuracy'], [
            {k: v for k, v in s.items() if k != 'other'} for s in data['accuracy']
        ])

        self.client.force_login(self.ada.user)
        html = self.client.get(reverse('dashboard'), {'versus': self.bruno.pk}).content.decode()
        self.assertIn(f'<option value="{self.bruno.pk}" selected>bruno</option>', html)
        self.assertIn('<option value="">Nessuno</option>', html)
        self.assertIn('<span class="vs-key-item vs-me">Tu (ada)</span>', html)
        self.assertIn('<span class="vs-key-item vs-other">bruno, sopra in trasparenza</span>', html)
        self.assertIn('<dt>bruno</dt><dd>1/1 · <b>100%</b> · 1/1 giocate</dd>', html)
        self.assertIn('<dt>bruno</dt><dd>Nessun dato · 0/1 giocate</dd>', html)
        self.assertIn('<dt>Tu</dt><dd>1/1 · <b>100%</b> · 1/1 giocate</dd>', html)
        self.assertEqual(html.count('class="vs-other" style="width:'), 4)
        self.assertIn('game/versus.js', html)
        # Default: nessun confronto, vista invariata.
        html = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn('<option value="">Nessuno</option>', html)
        versus_selector = html.split('<select id="versus-select"', 1)[1].split('</select>', 1)[0]
        self.assertNotIn(' selected>', versus_selector)
        self.assertNotIn('vs-other', html)
        self.assertIn('1/1 occasioni giocate', html)

    def test_invalid_versus_is_ignored(self):
        baseline = report(self.ada, self.season)
        self.assertIsNone(baseline['versus'])
        bad = [self.carla.pk, self.dario.pk, self.elio.pk, self.ospite.pk, self.ada.pk,
               99999, 'bruno', '', ' %d' % self.bruno.pk, '%d.0' % self.bruno.pk,
               '-%d' % self.bruno.pk, '٣', None]
        for value in bad:
            with self.subTest(versus=value):
                self.assertEqual(report(self.ada, self.season, versus=None if value is None else str(value)),
                                 baseline)
        self.client.force_login(self.ada.user)
        for value in (self.ospite.pk, self.dario.pk, self.elio.pk, self.carla.pk, 'x'):
            response = self.client.get(reverse('dashboard'), {'versus': value})
            self.assertEqual(response.status_code, 200)
            html = response.content.decode()
            self.assertNotIn('vs-other', html)
            for name in ('carla', 'dario', 'elio', 'ospite'):
                self.assertNotIn(name, html)

    def test_open_session_votes_never_reach_versus(self):
        before = report(self.ada, self.season, versus=str(self.bruno.pk))
        # Monaco è ancora aperto: il voto di bruno non entra in nessun conteggio.
        self.submit(self.bruno, self.joint_race, self.joint)
        after = report(self.ada, self.season, versus=str(self.bruno.pk))
        self.assertEqual(after, before)
        self.assertEqual(self.table(after['versus']['accuracy']), self.BRUNO)
        # Chi ha votato solo in una sessione aperta non è un avversario valido.
        fede = Membership.objects.create(
            user=get_user_model().objects.create_user('fede'), league=self.ada.league,
        )
        self.submit(fede, self.joint_race, self.joint)
        self.assertIsNone(report(self.ada, self.season, versus=str(fede.pk))['versus'])
        self.client.force_login(self.ada.user)
        self.assertNotContains(self.client.get(reverse('dashboard'), {'versus': fede.pk}), 'fede')

    def test_driver_comparison_uses_only_public_evaluated_choices(self):
        data = report(self.ada, self.season, versus=str(self.bruno.pk))
        rows = data['versus_drivers']
        self.assertEqual({row['code']: (row['own'], row['other']) for row in rows},
                         {'NOR': (2, 1), 'LEC': (1, 1), 'VER': (1, 1)})
        for row in rows:
            self.assertEqual(set(row), {'code', 'surname', 'color', 'own', 'other'})
        self.assertEqual(report(self.ada, self.season)['versus_drivers'], [])
        self.submit(self.bruno, self.joint_race, self.joint)
        self.close(self.joint_race)
        # Le scelte chiuse in attesa di risultato non entrano nella lista valutata.
        self.assertEqual(report(self.ada, self.season, versus=str(self.bruno.pk))['versus_drivers'], rows)
        publish(self.ada, self.joint_pole, self.joint)
        publish(self.ada, self.joint_race, self.joint)
        updated = report(self.ada, self.season, versus=str(self.bruno.pk))['versus_drivers']
        self.assertEqual({row['code']: (row['own'], row['other']) for row in updated},
                         {'NOR': (2, 3), 'LEC': (1, 2), 'VER': (1, 2)})
        self.client.force_login(self.ada.user)
        url = reverse('dashboard')
        self.assertContains(self.client.get(url, {'versus': self.bruno.pk}),
                            'Confronto delle scelte pubbliche per pilota')
        self.assertNotContains(self.client.get(url), 'Confronto delle scelte pubbliche per pilota')

    def test_late_member_has_chances_from_first_round(self):
        # Iscrizione creata dopo la chiusura del primo weekend.
        late = Membership.objects.create(user=get_user_model().objects.create_user('tardi'),
                                         league=self.ada.league)
        self.submit(late, self.joint_race, self.joint)
        self.close(self.joint_race)
        publish(self.ada, self.joint_pole, self.joint)
        publish(self.ada, self.joint_race, self.joint)
        own = report(late, self.season)['accuracy']
        self.assertEqual([(s['chances'], s['played'], s['rate']) for s in own], [(2, 1, 100)] * 4)
        other = report(self.ada, self.season, versus=str(late.pk))['versus']['accuracy']
        self.assertEqual(other, own)

    def test_non_voting_manager_can_use_versus(self):
        data = report(self.carla, self.season, versus=str(self.bruno.pk))
        self.assertFalse(data['voted'])
        self.assertEqual([r['name'] for r in data['versus_options']], ['ada', 'bruno'])
        self.assertEqual(self.table(data['versus']['accuracy']), self.BRUNO)
        self.client.force_login(self.carla.user)
        html = self.client.get(reverse('dashboard'), {'versus': self.bruno.pk}).content.decode()
        self.assertIn('Nessun pronostico in questa stagione.', html)
        self.assertIn('<dt>bruno</dt><dd>0/1 · <b>0%</b> · 1/1 giocate</dd>', html)
        self.assertNotIn('<dt>Tu</dt>', html)
        self.assertNotIn('class="vs-me"', html)
        self.assertNotIn(' vs</span>', html)
        self.assertIn('class="vs-other"', html)
        # Senza versus resta solo la nota.
        html = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn('Nessun pronostico in questa stagione.', html)
        self.assertNotRegex(html, r'\d+/\d+ occasioni giocate')
        self.assertNotIn('vs-other', html)

    def test_versus_keeps_archived_season(self):
        self.season.archived = True
        self.season.save()
        Season.objects.create(year=self.season.year + 1)
        self.client.force_login(self.ada.user)
        response = self.client.get(reverse('dashboard'), {'stagione': self.season.year, 'versus': self.bruno.pk})
        html = response.content.decode()
        self.assertIn(f'<input type="hidden" name="stagione" value="{self.season.year}">', html)
        self.assertIn('<dt>bruno</dt><dd>1/1 · <b>100%</b> · 1/1 giocate</dd>', html)


class LateVoterColorTests(AnalyticsBase):
    """Il colore segue l'iscrizione fra tutti gli iscritti, non fra i soli votanti."""

    def test_late_first_vote_does_not_shift_colors(self):
        carla = Membership.objects.create(
            user=get_user_model().objects.create_user('carla'), league=self.ada.league,
        )
        # Scenario QA: bruno e carla votano al GP1, ada (iscritta prima) solo al GP2.
        for player in (self.bruno, carla):
            self.submit(player, self.pole, self.qualification)
        self.close(self.pole)
        publish(self.ada, self.pole, self.qualification)
        before = report(self.bruno, self.season)
        self.assertEqual({p['name']: p['color'] for p in before['profiles']},
                         {'bruno': analytics.COLORS[1], 'carla': analytics.COLORS[2]})
        self.submit(self.ada, self.joint_race, self.joint)
        self.close(self.joint_race)
        publish(self.ada, self.joint_pole, self.joint)
        publish(self.ada, self.joint_race, self.joint)
        after = report(self.bruno, self.season, versus=str(carla.pk))
        self.assertEqual({p['name']: p['color'] for p in after['profiles']},
                         {'ada': analytics.COLORS[0], 'bruno': analytics.COLORS[1],
                          'carla': analytics.COLORS[2]})
        # Il versus usa lo stesso colore dei punti cumulati.
        self.assertEqual((after['my_color'], after['versus']['color']),
                         (analytics.COLORS[1], analytics.COLORS[2]))
        self.assertEqual({r['name']: r['color'] for r in after['versus_options']},
                         {'ada': analytics.COLORS[0], 'carla': analytics.COLORS[2]})


class PositionChartTests(AnalyticsBase):
    """Previsto e reale: valori calcolati a mano, fuori dal podio = 4."""

    def play(self):
        # Gara 1: ada e bruno votano. Gara 2: vota solo ada.
        self.submit(self.ada, self.race, self.data(self.race, P1='NOR', P2='LEC', P3='VER'))
        self.submit(self.bruno, self.race, self.data(self.race, P1='LEC', P2='NOR', P3='HAM'))
        self.submit(self.ada, self.joint_race, {
            **self.data(self.joint_pole, pole='NOR'), **self.data(self.joint_race, P1='NOR', P2='LEC', P3='VER')})
        self.close(self.race)
        self.close(self.joint_race)
        publish(self.ada, self.race, self.data(self.race, P1='NOR', P2='VER', P3='LEC'))

    def finish(self):
        publish(self.ada, self.joint_race, self.data(self.joint_race, P1='VER', P2='NOR', P3='HAM'))

    @staticmethod
    def pilot(member, season, code):
        return next(p for p in report(member, season)['position_charts'] if p['code'] == code)

    @staticmethod
    def point(y, races, hits, votes, distance):
        return dict(y=y, races=races, hits=hits, votes=votes, distance=distance)

    def test_hand_computed_points(self):
        self.play()
        self.finish()
        point = self.point
        nor = self.pilot(self.ada, self.season, 'NOR')
        self.assertEqual(nor['truth'], dict(
            own=[point(1, 1, 1, 1, 0), point(1, 1, 0, 1, 1), None, None],
            group=[point(2, 1, 0, 1, 1), None, None, None]))
        self.assertEqual(nor['guess'], dict(
            real=[point(1.5, 2, 1, 2, .5), None, None, None], group=[point(2, 1, 0, 1, 1), None, None, None]))
        lec = self.pilot(self.ada, self.season, 'LEC')
        self.assertEqual(lec['truth']['own'], [None, None, point(2, 1, 0, 1, 1), point(2, 1, 0, 1, 2)])
        self.assertEqual(lec['guess']['real'], [None, point(3.5, 2, 0, 2, 1.5), None, None])
        # HAM mai scelto da ada: previsto fuori dal podio in entrambe le gare.
        ham = self.pilot(self.ada, self.season, 'HAM')
        self.assertEqual(ham['truth']['own'], [None, None, point(4, 1, 0, 1, 1), point(4, 1, 1, 1, 0)])
        self.assertEqual(ham['guess']['real'], [None, None, None, point(3.5, 2, 1, 2, .5)])
        self.assertEqual(ham['guess']['group'], [None, None, None, point(3, 1, 0, 1, 1)])

    def test_opposite_errors_do_not_cancel_out(self):
        # Previsto 1 e poi 3, sempre arrivato 2: la media è sulla diagonale, la distanza no.
        self.submit(self.ada, self.race, self.data(self.race, P1='NOR', P2='LEC', P3='VER'))
        self.submit(self.ada, self.joint_race, {
            **self.data(self.joint_pole, pole='NOR'), **self.data(self.joint_race, P1='VER', P2='LEC', P3='NOR')})
        for session in (self.race, self.joint_race):
            self.close(session)
            publish(self.ada, session, self.data(session, P1='VER', P2='NOR', P3='LEC'))
        nor = self.pilot(self.ada, self.season, 'NOR')
        self.assertEqual(nor['truth']['own'][1], self.point(2, 2, 0, 2, 1))

    def test_group_guess_distance_is_from_the_true_position(self):
        # Ada mette NOR sempre 1. Bruno: 2 con NOR arrivato 4, poi 3 con NOR arrivato 1.
        self.submit(self.ada, self.race, self.data(self.race, P1='NOR', P2='LEC', P3='VER'))
        self.submit(self.bruno, self.race, self.data(self.race, P1='LEC', P2='NOR', P3='VER'))
        for player, podium in ((self.ada, dict(P1='NOR', P2='LEC', P3='VER')),
                               (self.bruno, dict(P1='LEC', P2='VER', P3='NOR'))):
            self.submit(player, self.joint_race, {
                **self.data(self.joint_pole, pole='NOR'), **self.data(self.joint_race, **podium)})
        self.close(self.race)
        self.close(self.joint_race)
        publish(self.ada, self.race, self.data(self.race, P1='LEC', P2='VER', P3='HAM'))
        publish(self.ada, self.joint_race, self.data(self.joint_race, P1='NOR', P2='VER', P3='LEC'))
        # Dalla posizione vera: (|2-4| + |3-1|) / 2 = 2.
        # Dalla previsione di ada sarebbe (|2-1| + |3-1|) / 2 = 1,5; tra le due medie, 0.
        self.assertEqual(self.pilot(self.ada, self.season, 'NOR')['guess']['group'],
                         [self.point(2.5, 2, 0, 2, 2), None, None, None])

    def test_only_drivers_chosen_or_on_the_podium_are_listed(self):
        self.submit(self.ada, self.race, self.data(self.race, P1='NOR', P2='LEC', P3='VER'))
        self.submit(self.bruno, self.race, self.data(self.race, P1='LEC', P2='NOR', P3='HAM'))
        self.submit(self.bruno, self.joint_race, {
            **self.data(self.joint_pole, pole='NOR'), **self.data(self.joint_race, P1='RUS', P2='NOR', P3='LEC')})
        self.close(self.race)
        publish(self.ada, self.race, self.data(self.race, P1='NOR', P2='VER', P3='PIA'))

        def check(*codes):
            # HAM scelto solo da bruno e mai a podio, PIA a podio e mai scelto: per entrambi i giocatori.
            for member in (self.ada, self.bruno):
                data = report(member, self.season)
                self.assertEqual({p['code'] for p in data['position_charts']}, set(codes))
                self.assertIn(data['position_default'], codes)

        # RUS è scelto da bruno solo nella seconda gara: escluso finché è aperta o senza risultato.
        check('NOR', 'LEC', 'VER', 'HAM', 'PIA')
        self.close(self.joint_race)
        check('NOR', 'LEC', 'VER', 'HAM', 'PIA')
        self.finish()
        check('NOR', 'LEC', 'VER', 'HAM', 'PIA', 'RUS')

    def test_driver_color_is_the_team_color(self):
        self.play()
        for code in ('NOR', 'LEC'):
            team = self.race.entries.get(driver__code=code).team
            team.color = {'NOR': '#123456', 'LEC': '#ABCDEF'}[code]
            team.save()
            self.assertEqual(self.pilot(self.ada, self.season, code)['color'], team.color)

    def test_group_excludes_the_viewer_and_unvoted_races_do_not_count(self):
        self.play()
        self.finish()
        nor = self.pilot(self.bruno, self.season, 'NOR')
        self.assertEqual(nor['truth']['own'], [self.point(2, 1, 0, 1, 1), None, None, None])
        self.assertEqual(nor['truth']['group'], [self.point(1, 1, 1, 1, 0), self.point(1, 1, 0, 1, 1), None, None])
        self.assertEqual(nor['guess']['real'], [None, self.point(1, 1, 0, 1, 1), None, None])
        self.assertEqual(nor['guess']['group'], [None, self.point(1, 1, 1, 1, 0), None, None])

    def test_only_official_races_the_driver_took_part_in(self):
        self.play()  # la seconda gara è chiusa ma senza risultato
        self.assertEqual(self.pilot(self.ada, self.season, 'NOR')['guess']['real'][0], self.point(1, 1, 1, 1, 0))
        self.finish()
        self.joint_race.entries.filter(driver__code='NOR').update(status=SessionEntry.WITHDRAWN)
        self.assertEqual(self.pilot(self.ada, self.season, 'NOR')['guess']['real'][0], self.point(1, 1, 1, 1, 0))
        cancel_session(self.ada, self.race)
        self.assertNotIn('NOR', [p['code'] for p in report(self.ada, self.season)['position_charts']])

    def test_default_driver_and_page(self):
        self.client.force_login(self.ada.user)
        self.assertContains(self.client.get(reverse('dashboard')), 'id="previsto-reale"')
        self.assertNotContains(self.client.get(reverse('dashboard')), 'id="position-data"')
        self.play()
        data = report(self.ada, self.season)
        # NOR, LEC e VER scelti una volta e sul podio una volta: decide il cognome.
        self.assertEqual(data['position_default'], 'LEC')
        names = [p['surname'].casefold() for p in data['position_charts']]
        self.assertEqual(names, sorted(names))
        page = self.client.get(reverse('dashboard'))
        self.assertContains(page, 'id="position-data"')
        self.assertRegex(page.content.decode(), r'<option value="LEC" selected[ >]')
