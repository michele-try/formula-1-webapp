"""Prove indipendenti di accesso e lingua con identità sintetiche."""
from io import StringIO

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import identify_hasher
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse

from .models import League, Membership, Season


class AccessAndLanguageTests(TestCase):
    password = 'Test-Accesso-2027!'

    @classmethod
    def setUpTestData(cls):
        league = League.objects.create(name='Gruppo QA')
        Season.objects.create(year=2026, archived=True)
        Season.objects.create(year=2027)
        cls.user = get_user_model().objects.create_user('giocatore_qa', password=cls.password)
        cls.other = get_user_model().objects.create_user('altro_qa', password=cls.password)
        Membership.objects.create(league=league, user=cls.user)
        Membership.objects.create(league=league, user=cls.other)

    def test_default_italian_and_explicit_english_before_login(self):
        login = reverse('login')
        client = Client(enforce_csrf_checks=True, HTTP_ACCEPT_LANGUAGE='en-US,en;q=0.9')
        response = client.get(login)
        self.assertContains(response, '<html lang="it">')
        self.assertContains(response, 'Accedi')
        language_url = reverse('set_language')
        data = {'language': 'en', 'next': login}
        self.assertEqual(client.post(language_url, data).status_code, 403)
        data['csrfmiddlewaretoken'] = client.cookies['csrftoken'].value
        response = client.post(language_url, data, follow=True)
        self.assertContains(response, '<html lang="en">')
        self.assertContains(response, 'Sign in')
        self.assertContains(response, 'Username')
        response = client.post(login, {
            'username': self.user.username, 'password': self.password,
            'csrfmiddlewaretoken': client.cookies['csrftoken'].value,
        }, follow=True)
        self.assertContains(response, '<html lang="en">')
        for page in ('home', 'standings', 'dashboard', 'account'):
            with self.subTest(page=page):
                response = client.get(reverse(page), {'stagione': 2026})
                self.assertContains(response, '<html lang="en">')
                for label in ('Grands Prix', 'Standings', 'Statistics', 'Season'):
                    self.assertContains(response, label)
                self.assertEqual(response.context['season'].year, 2026)
        response = client.post(reverse('logout'), {
            'csrfmiddlewaretoken': client.cookies['csrftoken'].value,
        }, follow=True)
        self.assertContains(response, '<html lang="en">')
        self.assertContains(response, 'Sign in')

    def test_switch_back_to_italian_keeps_selected_season(self):
        self.client.force_login(self.user)
        url = f'{reverse("account")}?stagione=2026'
        for language, title in [('en', 'My account'), ('it', 'Il mio account')]:
            response = self.client.post(reverse('set_language'), {
                'language': language, 'next': url,
            }, follow=True)
            self.assertContains(response, f'<html lang="{language}">')
            self.assertContains(response, title)
            self.assertEqual(response.context['season'].year, 2026)

    def test_old_rename_post_cannot_change_identity_or_role(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('account'), {
            'azione': 'nome', 'username': 'nome_manomesso',
            'user_id': self.other.pk, 'manager': 'true',
        })
        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual(self.user.username, 'giocatore_qa')
        self.assertEqual(self.other.username, 'altro_qa')
        self.assertFalse(Membership.objects.get(user=self.user).manager)
        self.assertTrue(self.user.check_password(self.password))

    def test_password_reset_hash_rejects_old_login_and_session(self):
        self.client.force_login(self.user)
        before = self.user.password
        out = StringIO()
        call_command('giocatori', 'reimposta', self.user.username, stdout=out)
        marker = '(mostrata solo ora): '
        self.assertIn(marker, out.getvalue())
        new_password = out.getvalue().split(marker, 1)[1].splitlines()[0].strip()
        self.user.refresh_from_db()
        self.assertNotEqual(self.user.password, before)
        self.assertNotEqual(self.user.password, new_password)
        identify_hasher(self.user.password)
        self.assertTrue(self.user.check_password(new_password))
        self.assertFalse(self.user.check_password(self.password))
        self.assertEqual(self.client.get(reverse('account')).status_code, 302)
        fresh = Client()
        self.assertFalse(fresh.login(username=self.user.username, password=self.password))
        self.assertTrue(fresh.login(username=self.user.username, password=new_password))
        response = fresh.get(reverse('account'))
        self.assertNotContains(response, new_password)
        self.assertNotContains(response, self.user.password)
