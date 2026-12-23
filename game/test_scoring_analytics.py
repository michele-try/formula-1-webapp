"""Confronto fra i regolamenti sugli stessi pronostici ufficiali."""

from django.contrib.auth import get_user_model

from .analytics import report
from .models import Membership, SeasonMembership, SessionScore
from .services import cancel_session, publish
from .test_analytics import AnalyticsBase


class ScoringAnalyticsTests(AnalyticsBase):
    def test_comparison_recalculates_all_points_without_writing(self):
        self.season.scoring_rules = '2025'
        self.season.save(update_fields=['scoring_rules'])
        self.submit(self.ada, self.pole, self.qualification)
        self.submit(self.ada, self.race, self.podium)
        self.submit(self.bruno, self.race, self.data(self.race, P1='HAM', P2='LEC', P3='NOR'))
        self.close(self.pole)
        self.close(self.race)
        publish(self.ada, self.pole, self.qualification)
        publish(self.ada, self.race, self.podium)
        stored = list(SessionScore.objects.order_by('pk').values())
        old = report(self.ada, self.season)
        new = report(self.ada, self.season, scoring_rules='2026')
        self.assertEqual((old['scoring_rule_code'], new['scoring_rule_code']), ('2025', '2026'))
        for data, total, rival, base, bonuses, pair_points, potential, mean in (
            (old, 20, 2, 12, 8, {'NOR': 13, 'LEC': 4, 'VER': 3}, 12, 4.5),
            (new, 25, 3, 14, 11, {'NOR': 12, 'LEC': 6, 'VER': 7}, 14, 3.5),
        ):
            self.assertEqual([(p['name'], p['total'], p['cumulative']) for p in data['ranking']],
                             [('ada', total, [total]), ('bruno', rival, [rival])])
            self.assertEqual(data['my_totals'], dict(votes=4, base=base, bonus=bonuses, points=total))
            self.assertEqual({p['code']: p['points'] for p in data['my_drivers']}, pair_points)
            self.assertEqual(data['best_friends'][0]['points'], pair_points['NOR'])
            self.assertEqual(sum(p['points'] for p in data['productive']), total + rival)
            self.assertEqual(sum(p['points'] for p in data['potential_drivers']), potential)
            self.assertEqual(data['my_lost_totals'], dict(potential=potential, base=base, lost=0))
            norris = next(p for p in data['potential_points_chart'] if p['code'] == 'NOR')
            self.assertEqual((norris['mean'], norris['personal']), (mean, 2 * mean))
            self.assertEqual(data['breakdown'][0]['rows'][0]['total'], total)
        self.assertEqual(old['accuracy'], new['accuracy'])
        self.assertEqual([(p['code'], p['ticks'], p['hit_rate']) for p in old['productive_hit']],
                         [(p['code'], p['ticks'], p['hit_rate']) for p in new['productive_hit']])
        self.assertEqual(old['potential_ticks_chart'], new['potential_ticks_chart'])
        self.assertEqual(list(SessionScore.objects.order_by('pk').values()), stored)
        self.assert_cumulative_matches_scores(old)
        self.assertEqual(report(self.ada, self.season, scoring_rules='invalid'), old)

        # La rettifica/annullamento della pole elimina il bonus weekend anche
        # con il regolamento alternativo.
        cancel_session(self.ada, self.pole)
        for code, total in (('2025', 10), ('2026', 15)):
            data = report(self.ada, self.season, scoring_rules=code)
            self.assertEqual(data['my_totals']['points'], total)
            self.assertEqual(data['my_lost_tick_totals']['potential'], 6)

    def test_historical_nonparticipant_has_no_personal_statistics_under_either_rule(self):
        absent = Membership.objects.create(
            user=get_user_model().objects.create_user('assente'), league=self.ada.league,
        )
        self.submit(self.ada, self.pole, self.qualification)
        self.close(self.pole)
        publish(self.ada, self.pole, self.qualification)
        self.season.archived = True
        self.season.scoring_rules = '2025'
        self.season.save()
        SeasonMembership.objects.filter(member=self.bruno, season=self.season).delete()
        for code in ('2025', '2026'):
            data = report(absent, self.season, versus=str(absent.pk), scoring_rules=code)
            self.assertFalse(data['season_participant'])
            self.assertFalse(data['voted'])
            self.assertEqual([p['name'] for p in data['ranking']], ['ada'])
            self.assertEqual([p['name'] for p in data['profiles']], ['ada'])
            self.assertEqual(data['potential_voter_count'], 1)
            self.assertEqual(data['my_drivers'], [])
            self.assertEqual(data['my_lost_drivers'], [])
            self.assertEqual(data['my_lost_tick_drivers'], [])
            self.assertTrue(all(p['personal'] is None and p['personal_width'] is None
                                for p in data['potential_points_chart']))
            self.assertTrue(all(p['personal'] is None and p['personal_width'] is None
                                for p in data['potential_ticks_chart']))

    def test_alternate_rule_preserves_vote_secrecy(self):
        before = report(self.bruno, self.season, scoring_rules='2025')
        self.submit(self.ada, self.race, self.podium)
        self.assertEqual(before, report(self.bruno, self.season, scoring_rules='2025'))

    def test_season_enrollment_and_withdrawal_preserve_public_results(self):
        outsider = Membership.objects.create(
            user=get_user_model().objects.create_user('noniscritto'), league=self.ada.league,
        )
        self.submit(self.ada, self.pole, self.qualification)
        self.submit(self.bruno, self.pole, self.qualification)
        self.submit(self.bruno, self.race, self.podium)
        self.close(self.pole)
        self.close(self.race)
        publish(self.ada, self.pole, self.qualification)
        publish(self.ada, self.race, self.podium)
        enrollment = SeasonMembership.objects.get(member=self.bruno, season=self.season)
        enrollment.active = False
        enrollment.save(update_fields=['active'])
        for code, total in (('2025', 20), ('2026', 25)):
            data = report(outsider, self.season, scoring_rules=code)
            self.assertFalse(data['season_participant'])
            self.assertEqual([(r['name'], r['total'], r['rank'], r['dnf'], r['medal'])
                              for r in data['ranking']],
                             [('ada', 5, 1, False, 'gold'), ('bruno', total, None, True, '')])
            self.assertEqual(data['potential_voter_count'], 2)
            self.assertEqual(data['my_lost_drivers'], [])
            self.assertEqual({p['name'] for p in data['profiles']}, {'ada', 'bruno'})
            self.assertEqual(sum(p['points'] for p in data['productive']), total + 5)
            personal = report(self.bruno, self.season, scoring_rules=code, versus=str(self.ada.pk))
            self.assertTrue(personal['season_participant'])
            self.assertEqual(personal['my_totals']['points'], total)
            self.assertEqual(personal['versus']['name'], 'ada')

        enrollment.active = True
        enrollment.save(update_fields=['active'])
        self.assertEqual([(r['name'], r['rank']) for r in report(self.ada, self.season)['ranking']],
                         [('bruno', 1), ('ada', 2)])
