"""QA indipendente per la stagione di compilazione su database sintetico."""
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import (
    League, Membership, Prediction, ResultVersion, Season, SeasonMembership, SessionScore,
    VotingWindow,
)
from .test_scenarios_ui import normalize


class CompileTestSeasonQA(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('stagione_2027', stdout=StringIO())
        call_command('compile_test', stdout=StringIO())
        cls.real = Season.objects.get(year=2027)
        cls.test = Season.objects.get(key='compile_test')
        cls.gp = cls.test.weekend_set.get(round_no=1)
        cls.pole = cls.gp.sessions.get(kind='pole')
        cls.race = cls.gp.sessions.get(kind='race')
        league = League.objects.create(name='QA')
        for name in ('manager', 'anna', 'bruno'):
            member = Membership.objects.create(
                league=league, user=get_user_model().objects.create_user(name),
                manager=name == 'manager',
            )
            setattr(cls, name, member)
            SeasonMembership.objects.create(season=cls.test, member=member)

    def payload(self, session, indexes):
        ids = list(session.entries.order_by('driver_id').values_list('pk', flat=True))
        slots = ['pole'] if session.kind == 'pole' else ['P1', 'P2', 'P3']
        return dict(zip(slots, [ids[i] for i in indexes]))

    def post(self, action, session, data=None):
        target = session.pk if action == 'publish' else session.window_id
        return self.client.post(reverse('close_window' if action == 'close' else action, args=[target]) + '?stagione=2027', data or {})

    def test_calendar_roster_and_rerun(self):
        self.assertEqual(self.test.selector, 'compile_test')
        self.assertEqual(self.real.selector, '2027')
        self.assertEqual(self.real.weekend_set.count(), 24)
        self.assertEqual(self.test.weekend_set.count(), 5)
        source = self.real.weekend_set.get(round_no=1).sessions.get(kind='race')
        expected = set(source.entries.values_list('driver_id', 'team_id', 'number'))
        windows = []
        for gp in self.test.weekend_set.all():
            self.assertEqual(gp.sessions.count(), 2)
            for session in gp.sessions.all():
                self.assertEqual(set(session.entries.values_list('driver_id', 'team_id', 'number')), expected)
                self.assertTrue(session.window.manual)
                self.assertTrue(session.window.is_open_at(timezone.now()))
                windows.append(session.window_id)
        self.assertEqual(len(set(windows)), 10)
        before = list(VotingWindow.objects.order_by('pk').values())
        call_command('compile_test', stdout=StringIO())
        self.assertEqual(list(VotingWindow.objects.order_by('pk').values()), before)

    def test_manual_vote_secrecy_permissions_and_correction(self):
        self.client.force_login(self.bruno.user)
        urls = [
            reverse('weekend', args=[self.gp.pk]),
            reverse('dashboard') + '?stagione=compile_test',
            reverse('standings') + '?stagione=compile_test',
        ]
        before = [normalize(self.client.get(url).content.decode()) for url in urls]
        self.client.force_login(self.anna.user)
        pole = self.payload(self.pole, [0])
        race = self.payload(self.race, [1, 2, 3])
        self.assertEqual(self.post('vote', self.pole, pole).status_code, 302)
        self.assertEqual(self.post('vote', self.race, race).status_code, 302)
        self.assertEqual(self.post('close', self.pole).status_code, 403)
        self.assertEqual(self.post('publish', self.pole, pole).status_code, 403)
        self.client.force_login(self.bruno.user)
        self.client.get(urls[0])  # Consuma le notifiche degli invii precedenti.
        self.assertEqual([normalize(self.client.get(url).content.decode()) for url in urls], before)
        Membership.objects.filter(pk=self.bruno.pk).update(active=False)
        self.assertEqual(self.client.get(urls[0]).status_code, 403)
        self.assertEqual(self.post('vote', self.pole, pole).status_code, 403)
        self.client.force_login(self.manager.user)
        self.assertEqual(self.post('publish', self.pole, pole).status_code, 400)
        for session, choices in ((self.pole, pole), (self.race, race)):
            self.assertEqual(self.post('close', session).status_code, 302)
            self.assertEqual(self.post('publish', session, choices).status_code, 302)
        self.client.force_login(self.anna.user)
        self.assertEqual(self.post('vote', self.pole, pole).status_code, 400)
        self.assertEqual(sum(score.points for score in SessionScore.objects.all()), 25)
        self.client.force_login(self.manager.user)
        wrong = self.payload(self.pole, [4])
        for _ in range(2):
            self.assertEqual(self.post('publish', self.pole, wrong).status_code, 302)
        self.assertEqual(sum(score.points for score in SessionScore.objects.all()), 15)
        self.assertEqual(ResultVersion.objects.filter(session=self.pole).count(), 2)
        self.assertFalse(Prediction.objects.filter(session__weekend__season=self.real).exists())
        self.assertFalse(ResultVersion.objects.filter(session__weekend__season=self.real).exists())
        self.assertEqual(self.client.get(reverse('home')).context['season'], self.real)
        self.assertEqual(self.client.get(urls[0]).context['season'], self.test)

    def test_exact_manual_window_boundaries(self):
        window = self.pole.window
        self.assertFalse(window.is_open_at(window.opens_at - timezone.timedelta(microseconds=1)))
        self.assertTrue(window.is_open_at(window.opens_at))
        self.assertTrue(window.is_open_at(window.opens_at + timezone.timedelta(days=365)))
        self.client.force_login(self.manager.user)
        self.assertEqual(self.post('close', self.pole).status_code, 302)
        window.refresh_from_db()
        self.assertTrue(window.is_open_at(window.closed_at - timezone.timedelta(microseconds=1)))
        self.assertFalse(window.is_open_at(window.closed_at))
        self.assertTrue(self.race.window.is_open_at(timezone.now()))
        call_command('compile_test', stdout=StringIO())
        old_deadline = window.closed_at
        window.refresh_from_db()
        self.assertEqual(window.closed_at, old_deadline)

    def schedule(self, session):
        return self.client.post(reverse('schedule_close', args=[session.window_id]))

    def test_scheduled_close_expires_by_itself_and_reset_reopens(self):
        self.client.force_login(self.anna.user)
        self.assertEqual(self.schedule(self.pole).status_code, 403)
        self.client.force_login(self.manager.user)
        self.assertContains(self.client.get(reverse('weekend', args=[self.gp.pk])), 'Chiudi tra 1 minuto', count=2)
        before = timezone.now()
        self.assertEqual(self.schedule(self.pole).status_code, 302)
        window = self.pole.window
        window.refresh_from_db()
        self.assertIsNone(window.closed_at)
        self.assertGreaterEqual(window.closes_at, before + timedelta(minutes=1))
        self.assertTrue(window.is_open_at(window.closes_at - timedelta(seconds=1)))
        self.assertEqual(self.schedule(self.pole).status_code, 400)
        response = self.client.get(reverse('weekend', args=[self.gp.pk]))
        self.assertContains(response, 'Chiudi tra 1 minuto', count=1)
        self.assertNotContains(response, '· Q1')
        services.cancel_session(self.manager, self.race)
        self.assertEqual(self.schedule(self.race).status_code, 400)
        with mock.patch('django.utils.timezone.now', return_value=window.closes_at):
            services.join_season(self.anna, self.test.pk)
            with self.assertRaises(ValidationError):
                services.vote(self.anna, window, self.payload(self.pole, [0]))
            services.publish(self.manager, self.pole, self.payload(self.pole, [0]))
            services.reset_season(self.manager, self.test.pk)
        window.refresh_from_db()
        self.assertTrue(window.manual)
        self.assertTrue(window.is_open_at(timezone.now() + timedelta(days=1)))

    def test_scheduled_close_is_refused_in_real_seasons(self):
        window = self.real.weekend_set.get(round_no=1).sessions.get(kind='pole').window
        with mock.patch('django.utils.timezone.now', return_value=window.opens_at), \
                self.assertRaises(PermissionDenied):
            services.schedule_close(self.manager, window)
