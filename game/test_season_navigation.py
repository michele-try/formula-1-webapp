import re
from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import Driver, League, Membership, Pick, Prediction, Revision, Season, SeasonMembership, Session, SessionEntry, VotingWindow, Weekend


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
        SeasonMembership.objects.create(member=cls.player, season=cls.current)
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
            SeasonMembership.objects.create(member=member, season=cls.old)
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

    def test_rules_box_follows_season_default(self):
        archive = Season.objects.create(year=2025, archived=True, scoring_rules='2025')
        spa = Weekend.objects.create(season=archive, round_no=1, name='Spa')
        for kind in ('pole', 'race'):
            Session.objects.create(weekend=spa, window=VotingWindow.objects.create(), kind=kind)
        self.client.force_login(self.player.user)
        for year, italian, english in (
            (2025, ('La P1 vale <b>4 punti</b>, la P2 <b>2</b> e la P3 <b>1</b>',
                    'vale in tutto <b>10 punti</b>', 'arrivi a <b>20 punti</b>'),
             'P1 earns <b>4 points</b>, P2 earns <b>2</b> and P3 earns <b>1</b>'),
            (2027, ('La P1 vale <b>2 punti</b>, la P2 <b>3</b> e la P3 <b>4</b>',
                    'vale in tutto <b>15 punti</b>', 'arrivi a <b>25 punti</b>'),
             'P1 earns <b>2 points</b>, P2 earns <b>3</b> and P3 earns <b>4</b>'),
        ):
            with self.subTest(year=year):
                page = self.client.get(reverse('home'), {'stagione': year})
                self.assertContains(page, 'Q3 per ottenere <b>5 punti</b>')
                for text in italian:
                    self.assertContains(page, text)
                points = [field['points'] for group in page.context['windows']
                          for item in group['sessions'] for field in item['fields']]
                self.assertEqual(points, [5, 4, 2, 1] if year == 2025 else [5, 2, 3, 4])
                self.assertEqual(re.findall(r'<small>(\d) pt</small>', page.content.decode()),
                                 [str(value) for value in points])
                self.client.cookies['django_language'] = 'en'
                self.assertContains(self.client.get(reverse('home'), {'stagione': year}), english)
                del self.client.cookies['django_language']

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
        self.assertEqual(home.context['scoring_rule_code'], '2026')
        self.assertFalse(home.context['scoring_alternative'])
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

    def test_enrollment_banner_vote_withdrawal_and_public_data(self):
        SeasonMembership.objects.filter(member=self.player, season=self.current).delete()
        self.client.force_login(self.player.user)
        vote_url = reverse('vote', args=[self.pole.window_id])
        enrollment_url = reverse('season_enrollment', args=[self.current.pk])
        pick = {'pole': self.pole.entries.get().pk}
        for page in ('home', 'standings', 'dashboard', 'my_drivers'):
            response = self.client.get(reverse(page), {'stagione': self.current.selector})
            self.assertContains(response, 'Iscriviti alla stagione 2027')
        self.assertNotContains(self.client.get(reverse('home')), 'name="pole"')
        self.assertEqual(self.client.post(vote_url, pick).status_code, 403)
        self.assertEqual(self.client.get(enrollment_url).status_code, 405)
        return_url = f'{reverse("dashboard")}?stagione=2027&regole=2025'
        self.assertRedirects(self.client.post(enrollment_url, {'azione': 'iscrivi', 'next': return_url}), return_url)
        self.assertContains(self.client.get(reverse('home')), 'name="pole"')
        self.assertEqual(self.client.post(vote_url, pick).status_code, 302)
        self.client.post(enrollment_url, {'azione': 'ritira'})
        retired = self.client.get(reverse('home'))
        self.assertContains(retired, 'Sei ritirato dalla stagione 2027 (DNF)')
        self.assertNotContains(retired, 'name="pole"')
        self.assertNotContains(retired, 'name="confirm"')
        self.assertEqual(self.client.post(vote_url, pick).status_code, 403)
        self.assertEqual(retired.context['windows'][0]['sessions'][0]['fields'][0]['pick'].pk,
                         pick['pole'])
        self.client.force_login(self.manager.user)
        services.close_window(self.manager, self.pole.window)
        services.publish(self.manager, self.pole, pick)
        page = self.client.get(reverse('home'))
        self.assertEqual([row['name'] for row in page.context['league']['rows']], ['giocatore'])
        ranking = self.client.get(reverse('standings'))
        self.assertContains(ranking, '<abbr title="Ritirato dalla stagione">DNF</abbr>')
        self.assertContains(ranking, 'data-dnf="true"')
        self.assertEqual(next(row['total'] for row in ranking.context['ranking'] if row['dnf']), 5)
        self.client.force_login(self.player.user)
        self.client.post(enrollment_url, {'azione': 'iscrivi'})
        self.assertContains(self.client.get(reverse('home')), 'name="P1"')
        self.assertNotContains(self.client.get(reverse('standings')), '<abbr title="Ritirato dalla stagione">DNF</abbr>')
