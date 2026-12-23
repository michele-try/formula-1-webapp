from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.views.debug import SafeExceptionReporterFilter

from .models import League, Membership, Season, SeasonMembership


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AccountTests(TestCase):
    old_password = 'Vecchia-chiave-58!'
    new_password = 'Nuova-chiave-72!'

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.league = League.objects.create(name='Gruppo di prova')
        cls.user = User.objects.create_user('Giocatore', password=cls.old_password)
        cls.member = Membership.objects.create(user=cls.user, league=cls.league)
        cls.other = User.objects.create_user('Élise', password='Altra-chiave-19!')
        Membership.objects.create(user=cls.other, league=cls.league)
        cls.outsider = User.objects.create_user('Esterno', password=cls.old_password)
        cls.historical = User.objects.create_user('Storico', password=cls.old_password)
        Membership.objects.create(user=cls.historical, league=cls.league, historical_only=True)

    def setUp(self):
        self.url = reverse('account')
        self.password_data = {
            'azione': 'password', 'old_password': self.old_password,
            'new_password1': self.new_password, 'new_password2': self.new_password,
        }

    def test_account_requires_current_membership(self):
        self.assertRedirects(self.client.get(self.url), f'{reverse("login")}?next={self.url}')
        for user in (self.outsider, self.historical):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.client.post(self.url, self.password_data).status_code, 403)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(self.url), 'Il mio account')
        self.member.active = False
        self.member.save()
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, self.password_data).status_code, 403)

    def test_username_is_read_only_even_on_direct_post(self):
        self.client.force_login(self.user)
        response = self.client.get(self.url)
        self.assertContains(response, '<strong>Giocatore</strong>')
        self.assertNotContains(response, 'name="username"')
        self.assertNotContains(response, 'value="nome"')
        for data in (
            {'azione': 'nome', 'username': 'Altro'},
            {**self.password_data, 'username': 'Altro'},
            {**self.password_data, 'azione': ['nome', 'password']},
        ):
            with self.subTest(action=data['azione']):
                self.assertEqual(self.client.post(self.url, data).status_code, 400)
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, 'Giocatore')
        self.assertTrue(self.user.check_password(self.old_password))

    def test_password_change_cannot_target_another_user_or_escalate_permissions(self):
        self.client.force_login(self.user)
        data = {**self.password_data, 'user_id': self.other.pk, 'manager': True}
        response = self.client.post(self.url, data)
        self.assertRedirects(response, self.url)
        self.user.refresh_from_db()
        self.other.refresh_from_db()
        self.member.refresh_from_db()
        self.assertNotEqual(self.user.password, self.new_password)
        self.assertTrue(self.user.check_password(self.new_password))
        self.assertTrue(self.other.check_password('Altra-chiave-19!'))
        self.assertEqual(self.member.user_id, self.user.pk)
        self.assertFalse(self.member.manager)

    def test_password_change_keeps_current_session_and_invalidates_others(self):
        self.client.force_login(self.user)
        other_client = Client()
        other_client.force_login(self.user)
        response = self.client.post(self.url, self.password_data, follow=True)
        self.assertContains(response, 'Password aggiornata')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.new_password))
        self.assertFalse(self.user.check_password(self.old_password))
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(other_client.get(self.url).status_code, 302)
        self.client.logout()
        self.assertFalse(self.client.login(username=self.user.username, password=self.old_password))
        self.assertTrue(self.client.login(username=self.user.username, password=self.new_password))

    def test_password_form_validates_old_password_confirmation_and_strength(self):
        self.client.force_login(self.user)
        cases = [
            ('sbagliata', self.new_password, self.new_password),
            (self.old_password, self.new_password, 'diversa'),
            (self.old_password, '123', '123'),
        ]
        for old, new, confirmation in cases:
            with self.subTest(old=old, new=new, confirmation=confirmation):
                response = self.client.post(self.url, {
                    'azione': 'password', 'old_password': old,
                    'new_password1': new, 'new_password2': confirmation,
                })
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context['password_form'].errors)
                self.assertNotContains(response, f'value="{new}"')
                self.user.refresh_from_db()
                self.assertTrue(self.user.check_password(self.old_password))

    def test_password_values_filtered_from_error_reports(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url, self.password_data)
        filtered = SafeExceptionReporterFilter().get_post_parameters(response.wsgi_request)
        for key in ('old_password', 'new_password1', 'new_password2'):
            self.assertNotEqual(filtered[key], self.password_data[key])

    def test_post_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(self.url, self.password_data).status_code, 403)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.old_password))
        client.get(self.url)
        token = client.cookies['csrftoken'].value
        response = client.post(self.url, {**self.password_data, 'csrfmiddlewaretoken': token})
        self.assertEqual(response.status_code, 302)

    def test_account_keeps_selected_historical_season_on_post(self):
        historical = Season.objects.create(year=2026, archived=True)
        current = Season.objects.create(year=2027)
        self.client.force_login(self.user)
        url = f'{self.url}?stagione=2026'
        response = self.client.get(url)
        self.assertEqual(response.context['season'], historical)
        self.assertEqual(response.context['seasons'], [current, historical])
        response = self.client.post(url, {**self.password_data, 'old_password': 'errata'})
        self.assertTrue(response.context['password_form'].errors)
        self.assertEqual(response.context['season'], historical)
        self.assertRedirects(self.client.post(url, self.password_data), url)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.new_password))

    def test_account_enrollment_actions_are_private_and_csrf_protected(self):
        closed = Season.objects.create(year=2025, archived=True, scoring_rules='2025')
        current = Season.objects.create(year=2027)
        other = Membership.objects.get(user=self.other)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        page = client.get(self.url)
        self.assertContains(page, 'Iscrizioni alle stagioni')
        self.assertContains(page, 'Conclusa')
        self.assertContains(page, 'Non iscritto')
        current_url = reverse('season_enrollment', args=[current.pk])
        closed_url = reverse('season_enrollment', args=[closed.pk])
        self.assertNotContains(page, f'action="{closed_url}"')
        self.assertEqual(client.post(current_url, {'azione': 'iscrivi'}).status_code, 403)
        data = {'csrfmiddlewaretoken': client.cookies['csrftoken'].value,
                'azione': 'iscrivi', 'member_id': other.pk, 'next': 'https://evil.example/'}
        response = client.post(current_url, data)
        self.assertRedirects(response, f'{self.url}?stagione=2027')
        self.assertTrue(SeasonMembership.objects.get(member=self.member, season=current).active)
        self.assertFalse(SeasonMembership.objects.filter(member=other, season=current).exists())
        self.assertContains(client.get(self.url), 'Ritirati')
        client.post(current_url, {**data, 'azione': 'ritira', 'next': self.url})
        self.assertFalse(SeasonMembership.objects.get(member=self.member, season=current).active)
        self.assertContains(client.get(self.url), 'Ritirato (DNF)')
        client.post(closed_url, data)
        self.assertFalse(SeasonMembership.objects.filter(member=self.member, season=closed).exists())
