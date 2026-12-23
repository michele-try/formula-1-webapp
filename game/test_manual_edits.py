from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Driver, League, Membership, Season, SeasonMembership, Session, SessionEntry, Team, VotingWindow, Weekend


class ManualDisplayTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        league = League.objects.create(name='Gruppo di prova')
        cls.manager = get_user_model().objects.create_user('gestore')
        cls.player = get_user_model().objects.create_user('giocatore')
        Membership.objects.create(user=cls.manager, league=league, manager=True)
        player_member = Membership.objects.create(user=cls.player, league=league)
        season = Season.objects.create(year=2027)
        SeasonMembership.objects.create(member=player_member, season=season)
        cls.weekend = Weekend.objects.create(season=season, round_no=1, name='GP', circuit='Monza')
        now = timezone.now()
        window = VotingWindow.objects.create(opens_at=now - timedelta(days=1), closes_at=now + timedelta(days=1))
        cls.session = Session.objects.create(weekend=cls.weekend, kind='pole', window=window)
        cls.driver = Driver.objects.create(code='ABC', name='Nome Cognome')
        cls.team = Team.objects.create(name='Scuderia', color='#112233')
        SessionEntry.objects.create(session=cls.session, driver=cls.driver, team=cls.team)
        cls.other_driver = Driver.objects.create(code='DEF', name='Altro Nome')
        cls.other_team = Team.objects.create(name='Altra squadra')

    def setUp(self):
        self.client.force_login(self.manager)
        self.url = reverse('publish', args=[self.session.pk])

    def change(self, operation, target, **fields):
        return self.client.post(self.url, {'operazione': operation, 'target': target.pk, **fields})

    def test_manager_can_correct_surname_and_color(self):
        response = self.client.get(reverse('home'))
        self.assertContains(response, 'Cognomi e colori')
        self.assertEqual(self.change('correggi-cognome', self.driver, short_name='de Rossi').status_code, 302)
        self.assertEqual(self.change('correggi-colore', self.team, color='#abcdef').status_code, 302)
        self.driver.refresh_from_db()
        self.team.refresh_from_db()
        self.assertEqual(self.driver.short_name, 'de Rossi')
        self.assertEqual(self.driver.name, 'Nome Cognome')
        self.assertEqual(self.team.color, '#abcdef')
        self.client.force_login(self.player)
        page = self.client.get(reverse('home'))
        self.assertContains(page, 'de Rossi')
        self.assertContains(page, '#abcdef')
        self.assertNotContains(page, 'Cognomi e colori')

    def test_player_cannot_correct_either_field(self):
        self.client.force_login(self.player)
        self.assertEqual(self.change('correggi-cognome', self.driver, short_name='Falso').status_code, 403)
        self.assertEqual(self.change('correggi-colore', self.team, color='#abcdef').status_code, 403)

    def test_cannot_correct_entities_absent_from_weekend(self):
        self.assertEqual(self.change('correggi-cognome', self.other_driver, short_name='Falso').status_code, 404)
        self.assertEqual(self.change('correggi-colore', self.other_team, color='#abcdef').status_code, 404)

    def test_invalid_values_rejected(self):
        for value in (' ', 'x' * 41):
            self.assertEqual(self.change('correggi-cognome', self.driver, short_name=value).status_code, 400)
        for value in ('red', '#F00', '#0000000', 'x;display:none'):
            self.assertEqual(self.change('correggi-colore', self.team, color=value).status_code, 400)
        self.driver.refresh_from_db()
        self.team.refresh_from_db()
        self.assertEqual(self.driver.short_name, 'Cognome')
        self.assertEqual(self.team.color, '#112233')


class EmptyCalendarTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user('giocatore')
        Membership.objects.create(user=user, league=League.objects.create(name='Lega'))
        self.client.force_login(user)

    def test_without_current_season(self):
        self.assertContains(self.client.get(reverse('home')), 'Nessun GP in calendario')
        self.assertEqual(self.client.get(reverse('weekend', args=[1])).status_code, 404)
        self.assertEqual(self.client.post(reverse('home')).status_code, 405)

    def test_with_empty_season(self):
        Season.objects.create(year=2027)
        page = self.client.get(reverse('home'))
        self.assertContains(page, 'Nessun GP in calendario')
        self.assertContains(page, 'Stagione 2027')
        self.assertEqual(self.client.get(reverse('weekend', args=[1])).status_code, 404)
