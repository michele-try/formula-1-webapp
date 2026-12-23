"""Regressioni sul regolamento 2025 e sul ricalcolo dei punti ufficiali."""
from django.test import SimpleTestCase

from . import services
from .models import SessionScore
from .scoring import RULES, score_session
from .tests import FORMATION, WeekendTestCase


class ScoringRulesTests(SimpleTestCase):
    def test_all_podium_hit_combinations_under_both_rules(self):
        cases = (
            (set(), 0, 0),
            ({'P1'}, 4, 2),
            ({'P2'}, 2, 3),
            ({'P3'}, 1, 4),
            ({'P1', 'P2'}, 6, 5),
            ({'P1', 'P3'}, 5, 6),
            ({'P2', 'P3'}, 3, 7),
            ({'P1', 'P2', 'P3'}, 10, 15),
        )
        for hits, total_2025, total_2026 in cases:
            for code, total in (('2025', total_2025), ('2026', total_2026)):
                for pole_hit in (False, True):
                    with self.subTest(hits=hits, code=code, pole_hit=pole_hit):
                        score = score_session(RULES[code], hits, 'race', pole_hit)
                        self.assertEqual(score.points, total + (5 if pole_hit and len(hits) == 3 else 0))
                        self.assertEqual(score_session(RULES[code], {'pole'}, 'pole').points, 5)


class HistoricalScoringTests(WeekendTestCase):
    def test_2025_default_is_applied_and_preserved_on_correction(self):
        self.season.scoring_rules = '2025'
        self.season.save(update_fields=['scoring_rules'])
        services.vote(self.ada, self.pole.window, self.ballot(self.pole, 'A'))
        services.vote(self.ada, self.race.window, self.ballot(self.race, 'BCD'))
        self.now.return_value = FORMATION
        services.publish(self.ada, self.pole, self.ballot(self.pole, 'A'))
        services.publish(self.ada, self.race, self.ballot(self.race, 'BCD'))
        scores = SessionScore.objects.filter(prediction__member=self.ada)
        pole = scores.get(prediction__session=self.pole)
        race = scores.get(prediction__session=self.race)
        self.assertEqual((pole.points, race.base, race.podium_bonus, race.combined_bonus), (5, 7, 3, 5))
        services.publish(self.ada, self.race, self.ballot(self.race, 'BCE'))
        services.recalculate(self.pole.weekend)
        race.refresh_from_db()
        self.assertEqual((race.base, race.podium_bonus, race.combined_bonus), (6, 0, 0))
        self.assertEqual(scores.count(), 2)
