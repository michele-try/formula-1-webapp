"""Collaudo end-to-end delle regole storiche su dati Excel sintetici."""
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook

from .models import League, Membership, Prediction, Season, SessionScore, Weekend


class HistoricalSeasonIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        league = League.objects.create(name='Gruppo di collaudo')
        for name in ('gestore', 'alice', 'bruno', 'nuovo'):
            Membership.objects.create(
                league=league, user=get_user_model().objects.create_user(name),
                manager=name == 'gestore',
            )
        cls.current = Season.objects.create(year=2027)
        cls.alice = get_user_model().objects.get(username='alice')
        cls.newcomer = get_user_model().objects.get(username='nuovo')

    def workbook(self, path, wrong=False):
        wb = Workbook()
        results = wb.active
        results.title = 'Risultati'
        votes = wb.create_sheet('Pronostici')
        points = wb.create_sheet('Punteggi')
        parameters = wb.create_sheet('Piloti e parametri')
        results.append([None] * 6)
        results.append(['Date', 'GP', 'Pole', 'P1', 'P2', 'P3'])
        votes.append([None, None, 'ALICE', None, None, None, 'BOB'])
        votes.append(['Date', 'GP'] + ['Pole', 'P1', 'P2', 'P3'] * 2)
        points.append([None] * 5)
        points.append(['Date', 'GP', 'Round', 'ALICE', 'BOB'])
        parameters.append(['PILOTA', None, None, 'Punteggio', 'P.ti'])
        for name, value in (('POLEMAN', 5), ('1°_classificato_GP', 4), ('2°_classificato_GP', 2),
                            ('3°_classificato_GP', 1), ('TOT_GP', 7), ('Bonus_Podio', 3), ('Bonus_TUTTO', 5)):
            parameters.append([None, None, None, name, value])
        # Australia: Alice weekend perfetto, Bruno solo P3.
        original = ['14-16 mar', 'GP Australia']
        results.append(original + ['Norris', 'Norris', 'Verstappen', 'Russell'])
        votes.append(original + ['Norris', 'Norris', 'Verstappen', 'Russell',
                                 'Piastri', 'Piastri', 'Norris', 'Russell'])
        points.append(original + [1, 20, 1])
        # Monaco: Alice P1, Bruno pole+P2+P3. Stesso batch per pole e podio.
        original = ['23-25 mag', 'Gp Monaco']
        results.append(original + ['Norris', 'Norris', 'Leclerc', 'Piastri'])
        votes.append(original + [None, 'Norris', None, None,
                                 'Norris', 'Verstappen', 'Leclerc', 'Piastri'])
        points.append(original + [2, 4, 9 if wrong else 8])
        wb.save(path)
        wb.close()

    def import_workbook(self, path):
        call_command('unisci_storico_2025', str(path), alias=['bob=bruno'], stdout=StringIO())

    def test_import_default_alternatives_and_absent_player(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'sintetico.xlsx'
            self.workbook(path)
            self.import_workbook(path)
            # Una seconda importazione non duplica GP, pronostici, account.
            with self.assertRaises(CommandError):
                self.import_workbook(path)
        year = Season.objects.get(year=2025)
        self.assertTrue(year.archived)
        self.assertEqual(year.scoring_rules, '2025')
        self.assertEqual(self.current.scoring_rules, '2026')
        self.assertEqual(Weekend.objects.filter(season=year).count(), 2)
        self.assertEqual(Prediction.objects.filter(session__weekend__season=year).count(), 7)
        self.assertEqual(get_user_model().objects.count(), 4)
        stored = list(SessionScore.objects.order_by('pk').values())
        self.client.force_login(self.alice)
        for override, totals, personal, potential in (
                ('', {'alice': 24, 'bruno': 9}, 24, 24),
                ('&regole=2026', {'alice': 27, 'bruno': 16}, 27, 28)):
            for page in ('standings', 'dashboard', 'my_drivers'):
                with self.subTest(page=page, override=override):
                    response = self.client.get(reverse(page) + '?stagione=2025' + override)
                    self.assertEqual(response.status_code, 200)
                    data = response.context
                    self.assertEqual({row['name']: row['total'] for row in data['ranking']}, totals)
                    self.assertEqual(data['my_totals']['points'], personal)
                    self.assertEqual(sum(row['points'] for row in data['productive']), sum(totals.values()))
                    self.assertEqual(sum(row['points'] for row in data['potential_drivers']), potential)
                    self.assertEqual(data['scoring_rule_code'], '2026' if override else '2025')
                    self.assertEqual(data['potential_voter_count'], 2)
                    self.assertContains(response, 'id="scoring-rule-select"')
                    self.assertEqual(list(SessionScore.objects.order_by('pk').values()), stored)
        self.client.force_login(self.newcomer)
        response = self.client.get(reverse('dashboard') + '?stagione=2025&regole=2026')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['season_participant'])
        self.assertEqual(response.context['my_lost_drivers'], [])
        self.assertTrue(all(row['personal'] is None for row in response.context['potential_points_chart']))
        self.assertEqual({row['name'] for row in response.context['ranking']}, {'alice', 'bruno'})
        response = self.client.get(reverse('standings') + '?stagione=2027')
        self.assertEqual(response.context['scoring_rule_code'], '2026')
        self.assertNotIn('nuovo', {row['name'] for row in response.context['ranking']})

    def test_import_rolls_back_first_round_when_second_scores_mismatch(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'sintetico.xlsx'
            self.workbook(path, wrong=True)
            with self.assertRaises(CommandError):
                self.import_workbook(path)
        self.assertFalse(Season.objects.filter(year=2025).exists())
        self.assertFalse(Weekend.objects.exists())
        self.assertFalse(Prediction.objects.exists())
        self.assertFalse(SessionScore.objects.exists())
        self.assertEqual(get_user_model().objects.count(), 4)
