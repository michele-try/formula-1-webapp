from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import (
    Driver, League, Membership, Pick, Prediction, ResultVersion, Revision, Season,
    Session, SessionEntry, SessionResult, SessionScore, Team, VotingWindow, Weekend,
)


class DeleteSeasonTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        league = League.objects.create(name='Gruppo')
        cls.manager = Membership.objects.create(
            user=get_user_model().objects.create_user('manager'), league=league, manager=True,
        )
        cls.player = Membership.objects.create(
            user=get_user_model().objects.create_user('player'), league=league,
        )
        cls.trial = Season.objects.create(key='compile_test')
        cls.real = Season.objects.create(year=2027)
        cls.driver = Driver.objects.create(code='AAA', name='Driver A')
        cls.replacement = Driver.objects.create(code='BBB', name='Driver B')
        cls.team = Team.objects.create(name='Team')
        for season in (cls.trial, cls.real):
            gp = Weekend.objects.create(season=season, round_no=1, name='GP')
            window = VotingWindow.objects.create(
                opens_at=timezone.now(), closes_at=timezone.now() + timezone.timedelta(hours=1),
            )
            session = Session.objects.create(weekend=gp, window=window, kind='pole')
            entry = SessionEntry.objects.create(session=session, driver=cls.driver, team=cls.team)
            SessionEntry.objects.create(session=session, driver=cls.replacement, replaces=entry)
            prediction = Prediction.objects.create(member=cls.player, session=session)
            revision = Revision.objects.create(prediction=prediction, batch_id=uuid4())
            Pick.objects.create(revision=revision, entry=entry, slot='pole')
            version = ResultVersion.objects.create(session=session, author=cls.manager)
            SessionResult.objects.create(version=version, entry=entry, slot='pole')
            SessionScore.objects.create(prediction=prediction, base=5)

    def test_reset_trial_keeps_calendar_and_reopens_season(self):
        self.client.force_login(self.manager.user)
        response = self.client.post(reverse('reset_season', args=[self.trial.pk]), {'confirm_reset': 'yes'})
        self.assertRedirects(response, reverse('home'), fetch_redirect_response=False)
        self.assertTrue(Season.objects.filter(pk=self.trial.pk).exists())
        self.assertEqual(self.trial.weekend_set.count(), 1)
        self.assertTrue(Season.objects.filter(pk=self.real.pk).exists())
        for model in (Weekend, Session, VotingWindow):
            self.assertEqual(model.objects.count(), 2, model)
        trial_window = self.trial.weekend_set.get().sessions.get().window
        self.assertIsNone(trial_window.closed_at)
        self.assertIsNotNone(trial_window.closes_at)
        for model in (Prediction, Revision, Pick, ResultVersion, SessionResult, SessionScore):
            self.assertEqual(model.objects.count(), 1, model)
        self.assertEqual(SessionEntry.objects.count(), 4)
        self.assertEqual(Driver.objects.count(), 2)
        self.assertEqual(Team.objects.count(), 1)
        self.assertEqual(Membership.objects.count(), 2)

    def test_permissions_and_confirmation(self):
        url = reverse('reset_season', args=[self.trial.pk])
        self.client.force_login(self.player.user)
        self.assertEqual(self.client.post(url, {'confirm_reset': 'yes'}).status_code, 403)
        self.client.force_login(self.manager.user)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertEqual(self.client.post(reverse('reset_season', args=[self.real.pk]),
                                          {'confirm_reset': 'yes'}).status_code, 403)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.manager.user)
        self.assertEqual(csrf_client.post(url, {'confirm_reset': 'yes'}).status_code, 403)
        self.assertEqual(Season.objects.count(), 2)
