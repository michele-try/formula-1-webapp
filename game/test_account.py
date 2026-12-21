from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import League, Membership, Season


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

    def test_account_requires_current_membership(self):
        self.assertRedirects(self.client.get(self.url), f'{reverse("login")}?next={self.url}')
        for user in (self.outsider, self.historical):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.client.post(self.url, {'azione': 'nome', 'username': 'Altro'}).status_code, 403)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(self.url), 'Il mio account')
        self.member.active = False
        self.member.save()
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_change_username_preserves_account_and_login(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url, {
            'azione': 'nome', 'username': 'NuovoNome', 'user_id': self.other.pk, 'manager': True,
        }, follow=True)
        self.assertContains(response, 'Nome utente aggiornato')
        self.user.refresh_from_db()
        self.other.refresh_from_db()
        self.member.refresh_from_db()
        self.assertEqual(self.user.username, 'NuovoNome')
        self.assertEqual(self.other.username, 'Élise')
        self.assertEqual(self.member.user_id, self.user.pk)
        self.assertFalse(self.member.manager)
        self.assertTrue(self.user.check_password(self.old_password))
        self.client.logout()
        self.assertFalse(self.client.login(username='Giocatore', password=self.old_password))
        self.assertTrue(self.client.login(username='NuovoNome', password=self.old_password))

    def test_invalid_or_duplicate_username_rejected_and_case_change_allowed(self):
        self.client.force_login(self.user)
        for username in ('élise', 'Nome con spazi', 'x' * 151, '', 'Esterno'):
            with self.subTest(username=username):
                response = self.client.post(self.url, {'azione': 'nome', 'username': username})
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context['name_form'].errors)
                self.user.refresh_from_db()
                self.assertEqual(self.user.username, 'Giocatore')
        self.assertRedirects(self.client.post(self.url, {'azione': 'nome', 'username': 'giocatore'}), self.url)
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, 'giocatore')

    def test_password_change_keeps_current_session_and_invalidates_others(self):
        self.client.force_login(self.user)
        other_client = Client()
        other_client.force_login(self.user)
        response = self.client.post(self.url, {
            'azione': 'password', 'old_password': self.old_password,
            'new_password1': self.new_password, 'new_password2': self.new_password,
        }, follow=True)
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

    def test_post_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(self.url, {'azione': 'nome', 'username': 'Altro'}).status_code, 403)
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, 'Giocatore')
        client.get(self.url)
        token = client.cookies['csrftoken'].value
        response = client.post(self.url, {'azione': 'nome', 'username': 'Altro', 'csrfmiddlewaretoken': token})
        self.assertEqual(response.status_code, 302)

    def test_account_keeps_selected_historical_season_on_post(self):
        historical = Season.objects.create(year=2026, archived=True)
        current = Season.objects.create(year=2027)
        self.client.force_login(self.user)
        url = f'{self.url}?stagione=2026'
        response = self.client.get(url)
        self.assertEqual(response.context['season'], historical)
        self.assertEqual(response.context['seasons'], [current, historical])
        response = self.client.post(url, {'azione': 'nome', 'username': 'Élise'})
        self.assertTrue(response.context['name_form'].errors)
        self.assertEqual(response.context['season'], historical)
        self.assertRedirects(self.client.post(url, {'azione': 'nome', 'username': 'Nuovo'}), url)
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, 'Nuovo')
