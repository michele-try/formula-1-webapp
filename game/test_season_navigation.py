from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import Driver, League, Membership, Pick, Prediction, Revision, Season, Session, SessionEntry, VotingWindow, Weekend


class SeasonNavigationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        league = League.objects.create(name='Lega test')
        users = get_user_model().objects
        cls.manager = Membership.objects.create(league=league, user=users.create_user('gestore'), manager=True)
        cls.player = Membership.objects.create(league=league, user=users.create_user('giocatore'))
        cls.historical = Membership.objects.create(league=league, user=users.create_user('storico'), historical_only=True)
        cls.old = Season.objects.create(year=2026, archived=True)
        cls.current = Season.objects.create(year=2027)
        cls.old_gp = Weekend.objects.create(season=cls.old, round_no=1, name='Monza')
        cls.current_gp = Weekend.objects.create(season=cls.current, round_no=1, name='Monaco')
        now = timezone.now()
        historical_window = VotingWindow.objects.create()
        cls.old_session = Session.objects.create(weekend=cls.old_gp, window=historical_window, kind='pole')
        window = VotingWindow.objects.create(opens_at=now-timedelta(days=2), closes_at=now+timedelta(days=2))
        cls.pole = Session.objects.create(weekend=cls.current_gp, window=window, kind='pole')
        race_window = VotingWindow.objects.create(opens_at=now-timedelta(days=2), closes_at=now+timedelta(days=3))
        cls.race = Session.objects.create(weekend=cls.current_gp, window=race_window, kind='race')
        driver = Driver.objects.create(code='ABC', name='Nome Cognome')
        for session in (cls.old_session, cls.pole, cls.race):
            SessionEntry.objects.create(session=session, driver=driver)
        for member in (cls.player, cls.historical):
            prediction = Prediction.objects.create(member=member, session=cls.old_session)
            revision = Revision.objects.create(prediction=prediction, batch_id=uuid4())
            Pick.objects.create(revision=revision, entry=cls.old_session.entries.get(), slot='pole')

    def test_select_and_navigate_historical_season(self):
        self.client.force_login(self.player.user)
        self.assertEqual(self.client.get(reverse('home')).context['season'], self.current)
        historical_home = self.client.get(reverse('home'), {'stagione': 2026})
        self.assertEqual(historical_home.context['season'], self.old)
        self.assertEqual(historical_home.context['weekend'], self.old_gp)
        self.assertContains(historical_home, 'data-calendar-season="2026"')
        self.assertContains(historical_home, 'name="stagione"')
        self.assertContains(historical_home, 'storico')
        rows = historical_home.context['league']['rows']
        self.assertEqual([row['name'] for row in rows], ['giocatore', 'storico'])
        self.assertNotContains(historical_home, 'Pronostico assente')
        direct = self.client.get(reverse('weekend', args=[self.old_gp.pk]))
        self.assertEqual(direct.context['season'], self.old)
        for url in ('standings', 'dashboard', 'my_drivers'):
            self.assertEqual(self.client.get(reverse(url), {'stagione': 2026}).context['season'], self.old)
        self.assertEqual(self.client.get(reverse('home'), {'stagione': 9999}).status_code, 404)
        self.assertEqual(self.client.get(reverse('weekend', args=[self.old_gp.pk]), {'stagione': 2027}).status_code, 404)

    def test_archive_cannot_be_modified_and_cannot_login_as_historical_member(self):
        self.client.force_login(self.manager.user)
        response = self.client.get(reverse('weekend', args=[self.old_gp.pk]))
        self.assertNotContains(response, 'Gestione GP')
        self.assertNotContains(response, 'name="pole"')
        res = self.client.post(reverse('publish', args=[self.old_session.pk]) + '?stagione=2026', {'operazione': 'annulla'})
        self.assertEqual(res.status_code, 404)
        self.client.force_login(self.historical.user)
        self.assertEqual(self.client.get(reverse('home')).status_code, 403)

    def test_scoring_rules_default_navigation_and_reset(self):
        archive = Season.objects.create(year=2025, archived=True, scoring_rules='2025')
        self.client.force_login(self.player.user)
        for url in ('standings', 'dashboard', 'my_drivers'):
            with self.subTest(url=url):
                default = self.client.get(reverse(url), {'stagione': archive.selector})
                self.assertEqual(default.context['scoring_rule_code'], '2025')
                self.assertContains(default, '<option value="2025" selected>2025 (predefinite)</option>')
                alternate = self.client.get(reverse(url), {'stagione': archive.selector, 'regole': '2026'})
                self.assertEqual(alternate.context['scoring_rule_code'], '2026')
                self.assertContains(alternate, f'{reverse("standings")}?stagione=2025&amp;regole=2026')
                self.assertContains(alternate, f'{reverse("dashboard")}?stagione=2025&amp;regole=2026')
                self.assertContains(alternate, f'value="{reverse(url)}?stagione=2025&amp;regole=2026"')
                self.assertEqual(self.client.get(reverse(url), {'stagione': 2025, 'regole': 'invalid'}).status_code, 404)
                reset = self.client.get(reverse(url), {'stagione': self.current.selector})
                self.assertEqual(reset.context['scoring_rule_code'], '2026')
        home = self.client.get(reverse('home'))
        self.assertNotContains(home, 'id="scoring-rule-select"')
        absent = self.client.get(reverse('my_drivers'), {'stagione': '2025'})
        self.assertContains(absent, 'Non hai partecipato a questa stagione.')
        self.assertNotContains(absent, 'id="punti-persi"')

    def test_manager_without_public_votes_hidden_without_leaking_open_vote(self):
        services.vote(self.manager, self.race.window, {'P1': self.race.entries.get().pk, 'confirm': 'yes'})
        services.close_window(self.manager, self.pole.window)
        self.client.force_login(self.player.user)
        page = self.client.get(reverse('home'))
        self.assertEqual([row['name'] for row in page.context['league']['rows']], ['giocatore'])
        services.close_window(self.manager, self.race.window)
        page = self.client.get(reverse('home'))
        self.assertEqual([row['name'] for row in page.context['league']['rows']], ['giocatore', 'gestore'])
