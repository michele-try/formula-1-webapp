"""Prove autonome di autorizzazione e riservatezza delle iscrizioni stagionali."""
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from . import services
from .models import League, Membership, Revision, Season, SeasonMembership, SessionScore
from .tests import FORMATION, Q1, WeekendTestCase


class EnrollmentIntegrationTests(WeekendTestCase):
    def enrollment_url(self, season=None):
        return reverse('season_enrollment', args=[(season or self.season).pk])

    def test_profile_enrollment_requires_csrf_uses_authenticated_member_and_season(self):
        SeasonMembership.objects.filter(member=self.bruno).delete()
        other = Season.objects.create(year=2028)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.bruno.user)
        profile = client.get(reverse('account'), {'stagione': self.season.selector})
        self.assertContains(profile, 'Iscrizioni alle stagioni')
        self.assertContains(profile, self.enrollment_url())
        self.assertEqual(client.post(self.enrollment_url(), {'azione': 'iscrivi'}).status_code, 403)
        self.assertFalse(SeasonMembership.objects.filter(member=self.bruno).exists())
        csrf = client.cookies['csrftoken'].value
        data = {'azione': 'iscrivi', 'csrfmiddlewaretoken': csrf,
                'member_id': self.ada.pk, 'season_id': self.season.pk,
                'next': 'https://example.org/'}
        result = client.post(self.enrollment_url(other), data)
        self.assertEqual(result.status_code, 302)
        self.assertEqual(result.url, f'{reverse("account")}?stagione=2028')
        self.assertEqual(set(SeasonMembership.objects.filter(member=self.bruno).values_list('season_id', flat=True)),
                         {other.pk})
        vote_url = reverse('vote', args=[self.pole.window_id])
        ballot = {**self.ballot(self.pole, 'A'), 'csrfmiddlewaretoken': csrf}
        self.assertEqual(client.post(vote_url, ballot).status_code, 403)
        self.assertEqual(client.post(self.enrollment_url(), data).status_code, 302)
        self.assertEqual(client.post(vote_url, ballot).status_code, 302)
        self.assertEqual(Revision.objects.get().prediction.member_id, self.bruno.pk)
        self.assertEqual(client.post(self.enrollment_url(), {'azione': 'ritira'}).status_code, 403)
        self.assertTrue(SeasonMembership.objects.get(season=self.season, member=self.bruno).active)

    def test_withdrawn_players_open_podium_stays_secret_until_formation(self):
        self.client.force_login(self.bruno.user)
        pole_vote = self.ballot(self.pole, 'A')
        race_vote = self.ballot(self.race, 'BCD')
        self.assertEqual(self.client.post(reverse('vote', args=[self.pole.window_id]), pole_vote).status_code, 302)
        self.assertEqual(self.client.post(reverse('vote', args=[self.race.window_id]), race_vote).status_code, 302)
        before = list(Revision.objects.order_by('pk').values())
        self.assertEqual(self.client.post(self.enrollment_url(), {'azione': 'ritira'}).status_code, 302)
        self.assertEqual(self.client.post(reverse('vote', args=[self.race.window_id]),
                                          self.ballot(self.race, 'CDE')).status_code, 403)
        self.assertEqual(list(Revision.objects.order_by('pk').values()), before)
        self.now.return_value = Q1
        services.publish(self.ada, self.pole, pole_vote)
        self.client.force_login(self.ada.user)
        page = self.client.get(reverse('weekend', args=[self.pole.weekend_id]))
        windows = {s['session'].kind: s for w in page.context['windows'] for s in w['sessions']}
        self.assertEqual(windows['race']['revealed'], [])
        self.assertEqual(windows['pole']['revealed'][0]['picks'][0].pk, pole_vote['pole'])
        for rule in ('2025', '2026'):
            report = self.client.get(reverse('dashboard'), {'regole': rule}).context
            player = next(row for row in report['ranking'] if row['name'] == self.bruno.user.username)
            self.assertTrue(player['dnf'])
            self.assertEqual(player['total'], 5)
            self.assertEqual({row['code'] for row in report['productive']}, {'AAA'})
        self.now.return_value = FORMATION
        services.publish(self.ada, self.race, race_vote)
        for rule, points in (('2025', 20), ('2026', 25)):
            report = self.client.get(reverse('dashboard'), {'regole': rule}).context
            player = next(row for row in report['ranking'] if row['name'] == self.bruno.user.username)
            self.assertTrue(player['dnf'])
            self.assertEqual(player['total'], points)
            self.assertEqual(sum(row['points'] for row in report['productive']), points)
        self.assertEqual(sum(score.points for score in SessionScore.objects.all()), 25)
        self.client.force_login(self.bruno.user)
        self.assertEqual(self.client.post(self.enrollment_url(), {'azione': 'iscrivi'}).status_code, 302)
        self.assertEqual(list(Revision.objects.order_by('pk').values()), before)
        ranking = self.client.get(reverse('standings')).context['ranking']
        self.assertFalse(next(row['dnf'] for row in ranking if row['name'] == self.bruno.user.username))

    def test_archived_manager_and_foreign_accounts_cannot_change_enrollment(self):
        archive = Season.objects.create(year=2025, archived=True, scoring_rules='2025')
        archived_row = SeasonMembership.objects.create(member=self.bruno, season=archive)
        self.client.force_login(self.bruno.user)
        for action in ('iscrivi', 'ritira'):
            response = self.client.post(self.enrollment_url(archive), {'azione': action})
            self.assertEqual(response.status_code, 302)
            archived_row.refresh_from_db()
            self.assertTrue(archived_row.active)
        self.assertNotContains(self.client.get(reverse('account')), f'action="{self.enrollment_url(archive)}"')
        self.client.force_login(self.ada.user)
        self.assertEqual(self.client.post(self.enrollment_url(), {'azione': 'ritira'}).status_code, 403)
        outsider = Membership.objects.create(user=get_user_model().objects.create_user('Estraneo'),
                                             league=League.objects.create(name='Altra lega'))
        self.client.force_login(outsider.user)
        # Chi è in un'altra lega non può iscriversi per conto di questa.
        self.assertEqual(self.client.post(self.enrollment_url(), {
            'azione': 'iscrivi', 'lega': self.ada.league_id,
        }).status_code, 403)
        self.assertFalse(SeasonMembership.objects.filter(member=outsider).exists())
