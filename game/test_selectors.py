"""I tre selettori comuni e le regole alternative nella pagina dei Gran Premi."""
import re

from django.core.exceptions import ValidationError
from django.urls import reverse

from . import services
from .models import League, Membership, SeasonMembership, SessionScore
from .tests import FORMATION, Q1, WeekendTestCase


class SelectorTests(WeekendTestCase):
    def gp(self, **params):
        return self.client.get(reverse('weekend', args=[self.pole.weekend_id]), params)

    def test_same_selectors_in_the_same_order_everywhere(self):
        self.ada.league.owner = self.ada.user
        self.ada.league.save()
        self.client.force_login(self.ada.user)
        for name in ('home', 'standings', 'dashboard', 'my_drivers', 'account', 'league_manage'):
            with self.subTest(page=name):
                page = self.client.get(reverse(name), {'regole': '2025'})
                self.assertEqual(
                    re.findall(r'<select id="([\w-]+)"', page.content.decode())[:3],
                    ['season-select', 'scoring-rule-select', 'league-select'])
                self.assertEqual(page.context['scoring_rule_code'], '2025')
                # Le regole scelte seguono la navigazione tra le schede.
                year = self.season.selector
                for target in ('home', 'standings', 'dashboard', 'account'):
                    self.assertContains(page, f'href="{reverse(target)}?stagione={year}&amp;regole=2025"')
                self.assertEqual(self.client.get(reverse(name), {'regole': 'x'}).status_code, 404)

    def test_gp_points_follow_selected_rules_without_touching_official_ones(self):
        services.vote(self.ada, self.pole.window, self.ballot(self.pole, 'A'))
        services.vote(self.ada, self.race.window, self.ballot(self.race, 'BCD'))
        services.vote(self.bruno, self.race.window, self.ballot(self.race, 'BDC'))
        self.now.return_value = FORMATION
        services.publish(self.ada, self.pole, self.ballot(self.pole, 'A'))
        services.publish(self.ada, self.race, self.ballot(self.race, 'BCD'))
        stored = list(SessionScore.objects.order_by('pk').values_list())
        self.client.force_login(self.ada.user)
        # Ada: 5 + podio + 5 di weekend; Bruno: solo P1.
        for code, ada, bruno, podium in (('2026', 25, 2, 15), ('2025', 20, 4, 10)):
            with self.subTest(code=code):
                page = self.gp(regole=code)
                totals = {row['name']: row['total'] for row in page.context['league']['rows']}
                self.assertEqual(totals, {'Ada': ada, 'Bruno': bruno})
                self.assertContains(page, f'vale in tutto <b>{podium} punti</b>')
                ranking = self.client.get(reverse('standings'), {'regole': code}).context['ranking']
                self.assertEqual({row['name']: row['total'] for row in ranking}, totals)
        self.assertEqual(list(SessionScore.objects.order_by('pk').values_list()), stored)

    def test_alternative_rules_do_not_reveal_open_votes(self):
        services.vote(self.bruno, self.pole.window, self.ballot(self.pole, 'A'))
        services.vote(self.bruno, self.race.window, self.ballot(self.race, 'BCD'))
        self.now.return_value = Q1
        services.publish(self.ada, self.pole, self.ballot(self.pole, 'A'))
        self.client.force_login(self.ada.user)
        page = self.gp(regole='2025')
        race = page.context['league']['segments'][1]
        self.assertFalse(race['revealed'])
        bruno = next(row for row in page.context['league']['rows'] if row['name'] == 'Bruno')
        self.assertEqual(bruno['total'], 5)
        self.assertNotIn('picks', bruno['segments'][1])

    def test_vote_keeps_selected_rules_and_league(self):
        other = Membership.objects.create(user=self.bruno.user, league=League.objects.create(name='Seconda'))
        SeasonMembership.objects.create(member=other, season=self.season)
        self.client.force_login(self.bruno.user)
        self.assertEqual(self.gp(lega=other.league_id).context['member'], other)
        self.assertEqual(self.gp().context['member'], other)  # resta scelta nella sessione
        response = self.client.post(
            reverse('vote', args=[self.pole.window_id]),
            {**self.ballot(self.pole, 'A'), 'lega': self.bruno.league_id, 'regole': '2025'})
        self.assertRedirects(
            response, reverse('weekend', args=[self.pole.weekend_id]) + '?regole=2025')
        self.assertTrue(self.bruno.prediction_set.exists())
        self.assertFalse(other.prediction_set.exists())
        self.assertEqual(self.gp().context['member'], self.bruno)

    def test_filters_and_links_declare_their_league(self):
        other = Membership.objects.create(user=self.bruno.user, league=League.objects.create(name='Seconda'))
        self.client.force_login(self.bruno.user)
        first = self.client.get(reverse('standings'), {'lega': self.bruno.league_id, 'regole': '2025'})
        self.client.get(reverse('standings'), {'lega': other.league_id})  # un'altra scheda
        html = first.content.decode()
        bar = re.search(r'<div class="season-filters">.*?</div>', html, re.S).group(0)
        for form in re.findall(r'<form.*?</form>', bar, re.S)[:2]:
            self.assertIn(f'name="lega" value="{self.bruno.league_id}"', form)
        self.assertEqual(bar.count('autocomplete="off"'), 3)
        query = f'?stagione={self.season.selector}&amp;regole=2025&amp;lega={self.bruno.league_id}'
        self.assertContains(first, f'href="{reverse("dashboard")}{query}"')
        self.assertContains(first, f'name="next" value="{reverse("standings")}{query}"')
        # Dopo un voto respinto il cambio lingua conserva regole e lega.
        failed = self.client.post(reverse('vote', args=[self.pole.window_id]), {
            'pole': 'x', 'lega': self.bruno.league_id, 'regole': '2025'})
        self.assertEqual(failed.status_code, 400)
        self.assertContains(
            failed, f'name="next" value="{reverse("weekend", args=[self.pole.weekend_id])}{query}"', status_code=400)

    def test_lookalike_league_names_are_refused(self):
        self.ada.league.owner = self.ada.user
        self.ada.league.save()
        name = self.ada.league.name
        for lookalike in (name + '\ufe0f', name + '\u034f', '\u3164', '\u2800', chr(ord(name[0]) + 0xfee0) + name[1:]):
            with self.subTest(name=ascii(lookalike)), self.assertRaises(ValidationError):
                services.create_league(self.bruno.user, lookalike)
