"""Leghe: creazione, ricerca, richieste, limite, gestione e passaggio da una all'altra."""
import re
from io import StringIO
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db.models import ProtectedError
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from . import services
from .models import (
    JoinRequest, League, Membership, Pick, Prediction, ResultVersion, Season, SeasonMembership, SessionScore,
)
from .tests import Q1, WeekendTestCase

PASSWORD = 'solo-test'


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class LeagueTests(WeekendTestCase):
    """Ada gestisce i GP, Michele è il gestore della lega, Bruno gioca."""

    def setUp(self):
        super().setUp()
        User = get_user_model()
        self.michele = Membership.objects.create(
            user=User.objects.create_user('Michele', password=PASSWORD), league=self.league)
        self.league.owner = self.michele.user
        self.league.save()
        self.guest = User.objects.create_user('Ospite', password=PASSWORD)
        self.historical = Membership.objects.create(
            user=User.objects.create_user('Storico', password=PASSWORD), league=self.league, historical_only=True)
        self.manage_url = reverse('league_manage')
        self.join_url = reverse('league_join', args=[self.league.pk])

    def login(self, user):
        client = Client()
        response = client.post(reverse('login'), {'username': user.username, 'password': PASSWORD})
        return client, response

    def owner(self):
        client = Client()
        client.force_login(self.michele.user)
        return client

    def manage(self, league=None, **extra):
        """Indirizzo della gestione dopo un'operazione: dichiara sempre la lega."""
        query = '&'.join(f'{key}={value}' for key, value in extra.items())
        return f'{self.manage_url}?{query + "&" if query else ""}lega={(league or self.league).pk}'

    def requested(self, user=None):
        services.request_join(user or self.guest, self.league.pk)
        return JoinRequest.objects.get(user=user or self.guest)

    def test_request_accept_and_access(self):
        seasons = SeasonMembership.objects.count()
        client, response = self.login(self.guest)
        self.assertRedirects(response, '/', target_status_code=403)
        self.assertContains(client.get('/'), 'Chiedi di entrare', status_code=403)
        for _ in range(2):  # doppio clic
            self.assertRedirects(client.post(self.join_url), '/', target_status_code=403)
        page = client.get('/')
        self.assertContains(page, 'In attesa', status_code=403)
        self.assertNotContains(page, 'Chiedi di entrare', status_code=403)
        request = JoinRequest.objects.get()

        owner = self.owner()
        self.assertContains(owner.get(reverse('account')), 'Richieste in attesa: <strong>1</strong>', html=False)
        self.assertContains(owner.get(self.manage_url), 'Ospite')
        accept = reverse('league_accept', args=[request.pk])
        self.assertContains(owner.post(accept, follow=True), 'Ospite fa parte della lega.')
        self.assertContains(owner.post(accept, follow=True), 'Questa richiesta non è più in attesa.')
        # Anche un rifiuto arrivato dopo non cambia nulla.
        owner.post(reverse('league_reject', args=[request.pk]))
        member = Membership.objects.get(user=self.guest)
        self.assertTrue(member.active)
        self.assertFalse(member.manager)
        self.assertFalse(JoinRequest.objects.exists())
        self.assertEqual(SeasonMembership.objects.count(), seasons)
        self.assertFalse(SeasonMembership.objects.filter(member=member).exists())

        client, response = self.login(self.guest)
        self.assertRedirects(response, '/')
        self.assertContains(client.get('/'), 'Iscriviti alla stagione')
        # Chi è già iscritto non genera richieste.
        self.assertContains(client.post(self.join_url, follow=True), 'Fai già parte della lega «Amici».')
        self.assertFalse(JoinRequest.objects.exists())

    def test_reject_allows_a_new_request(self):
        request = self.requested()
        owner = self.owner()
        url = reverse('league_reject', args=[request.pk])
        self.assertContains(owner.post(url, follow=True), 'Richiesta di Ospite rifiutata.')
        self.assertContains(owner.post(url, follow=True), 'Questa richiesta non è più in attesa.')
        self.assertFalse(Membership.objects.filter(user=self.guest).exists())
        client, response = self.login(self.guest)
        self.assertRedirects(response, '/', target_status_code=403)
        self.assertContains(client.get('/'), 'Chiedi di entrare', status_code=403)
        client.post(self.join_url)
        self.assertEqual(JoinRequest.objects.count(), 1)

    def test_removal_ends_access_and_acceptance_restores_votes(self):
        services.vote(self.bruno, self.pole.window, self.ballot(self.pole, 'A'))
        self.now.return_value = Q1
        services.publish(self.ada, self.pole, self.ballot(self.pole, 'A'))
        picks = list(Pick.objects.values_list('pk', 'entry_id'))
        score = SessionScore.objects.get(prediction__member=self.bruno).points
        seasons = set(SeasonMembership.objects.values_list('member', 'season', 'active'))
        client = Client()
        client.force_login(self.bruno.user)
        self.assertEqual(client.get('/').status_code, 200)

        owner = self.owner()
        self.assertContains(owner.get('/classifica/'), 'Bruno')
        url = reverse('league_remove', args=[self.bruno.pk])
        for _ in range(2):
            self.assertRedirects(owner.post(url), self.manage())
        self.bruno.refresh_from_db()
        self.assertFalse(self.bruno.active)
        self.assertNotContains(owner.get('/classifica/'), 'Bruno')
        self.assertContains(client.get('/'), 'Chiedi di entrare', status_code=403)
        self.assertEqual(client.post(reverse('vote', args=[self.race.window_id]),
                                     self.ballot(self.race, 'ABC')).status_code, 403)
        self.assertEqual(Prediction.objects.count(), 1)

        client.post(self.join_url)
        owner.post(reverse('league_accept', args=[JoinRequest.objects.get().pk]))
        restored = Membership.objects.get(user=self.bruno.user)
        self.assertEqual((restored.pk, restored.active), (self.bruno.pk, True))
        self.assertEqual(list(Pick.objects.values_list('pk', 'entry_id')), picks)
        self.assertEqual(SessionScore.objects.get(prediction__member=restored).points, score)
        self.assertEqual(set(SeasonMembership.objects.values_list('member', 'season', 'active')), seasons)
        self.assertEqual(client.get('/').status_code, 200)
        self.assertContains(owner.get('/classifica/'), 'Bruno')

    def test_only_the_owner_reaches_league_endpoints(self):
        request = self.requested()
        actions = [reverse('league_accept', args=[request.pk]), reverse('league_reject', args=[request.pk]),
                   reverse('league_remove', args=[self.bruno.pk])]
        for user in (self.ada.user, self.bruno.user, self.guest, self.historical.user):
            self.client.force_login(user)
            for url in actions:
                with self.subTest(user=user.username, url=url):
                    self.assertEqual(self.client.post(url).status_code, 403)
            with self.subTest(user=user.username):
                self.assertEqual(self.client.get(self.manage_url).status_code, 403)
        for member in (self.ada, self.bruno):
            self.client.force_login(member.user)
            self.assertNotContains(self.client.get(reverse('account')), f'href="{self.manage_url}')
            for operation, target in ((services.accept_request, request.pk), (services.reject_request, request.pk),
                                      (services.remove_member, self.bruno.pk)):
                with self.assertRaises(PermissionDenied):
                    operation(member, target)
        self.client.logout()
        for url in [*actions, self.join_url]:
            self.assertIn(reverse('login'), self.client.post(url)['Location'])
        self.assertTrue(JoinRequest.objects.filter(pk=request.pk).exists())
        self.bruno.refresh_from_db()
        self.assertTrue(self.bruno.active)

    def test_owner_gets_no_manager_powers_and_loses_access_when_inactive(self):
        owner = self.owner()
        self.assertEqual(owner.post(reverse('close_window', args=[self.pole.window_id])).status_code, 403)
        self.assertFalse(SeasonMembership.objects.filter(member=self.michele).exists())
        request = self.requested()
        Membership.objects.filter(pk=self.michele.pk).update(active=False)
        self.assertEqual(owner.get(self.manage_url).status_code, 403)
        self.assertEqual(owner.post(reverse('league_accept', args=[request.pk])).status_code, 403)
        with self.assertRaises(PermissionDenied):
            services.accept_request(self.michele, request.pk)

    def test_get_and_missing_csrf_do_not_change_anything(self):
        request = self.requested()
        owner = Client(enforce_csrf_checks=True)
        owner.force_login(self.michele.user)
        for url in (reverse('league_accept', args=[request.pk]), reverse('league_reject', args=[request.pk]),
                    reverse('league_remove', args=[self.bruno.pk]), self.join_url):
            with self.subTest(url=url):
                self.assertRedirects(owner.get(url), reverse('account') if url == self.join_url else self.manage_url)
                self.assertEqual(owner.post(url).status_code, 403)
        self.assertEqual(owner.post(self.manage_url).status_code, 403)
        self.assertEqual(self.owner().post(self.manage_url).status_code, 405)
        self.assertEqual(JoinRequest.objects.count(), 1)

    def test_targets_of_another_league_are_untouched(self):
        other = League.objects.create(name='Altra', owner=self.michele.user)
        foreign = Membership.objects.create(user=self.guest, league=other)
        request = JoinRequest.objects.create(league=other, user=self.bruno.user)
        owner = self.owner()
        self.assertEqual(owner.post(reverse('league_remove', args=[foreign.pk])).status_code, 404)
        self.assertEqual(owner.post(reverse('league_remove', args=[self.historical.pk])).status_code, 404)
        for name in ('league_accept', 'league_reject'):
            self.assertContains(owner.post(reverse(name, args=[request.pk]), follow=True),
                                'Questa richiesta non è più in attesa.')
        page = owner.get(self.manage_url)
        self.assertNotContains(page, 'Ospite')
        self.assertContains(page, 'Nessuna richiesta in attesa.')
        foreign.refresh_from_db()
        self.assertTrue(foreign.active)
        self.assertEqual(JoinRequest.objects.get(), request)

    def test_owner_and_gp_manager_cannot_be_removed(self):
        owner = self.owner()
        for member, text in ((self.michele, 'non può rimuovere sé stesso'), (self.ada, 'Ada gestisce i Gran Premi')):
            url = reverse('league_remove', args=[member.pk])
            self.assertNotContains(owner.get(self.manage_url), url)
            self.assertContains(owner.post(url, follow=True), text)
            member.refresh_from_db()
            self.assertTrue(member.active)

    def test_historical_accounts_stay_out(self):
        client, response = self.login(self.historical.user)
        self.assertTrue(response.context['form'].errors)
        self.assertNotIn('_auth_user_id', client.session)
        client.force_login(self.historical.user)
        self.assertEqual(client.get('/').status_code, 403)
        self.assertNotIn(b'Chiedi di entrare', client.get('/').content)
        self.assertEqual(client.post(self.join_url).status_code, 403)
        request = JoinRequest.objects.create(league=self.league, user=self.historical.user)
        self.assertNotContains(self.owner().get(self.manage_url), 'Storico')
        with self.assertRaises(ValidationError):
            services.accept_request(self.michele, request.pk)
        self.historical.refresh_from_db()
        self.assertTrue(self.historical.historical_only)

    def test_inactive_account_cannot_be_accepted(self):
        request = self.requested()
        self.guest.is_active = False
        self.guest.save()
        owner = self.owner()
        self.assertNotContains(owner.get(self.manage_url), 'Ospite')
        self.assertContains(owner.post(reverse('league_accept', args=[request.pk]), follow=True),
                            'Account disattivato')
        self.assertFalse(Membership.objects.filter(user=self.guest).exists())
        with self.assertRaises(PermissionDenied):
            services.request_join(self.guest, self.league.pk)
        _, response = self.login(self.guest)
        self.assertTrue(response.context['form'].errors)

    def test_join_page_leaks_nothing(self):
        services.vote(self.bruno, self.pole.window, self.ballot(self.pole, 'A'))
        self.client.force_login(self.guest)
        weekend = self.pole.weekend
        urls = ['/', f'/gp/{weekend.pk}/', '/gp/99999/', '/classifica/', '/dashboard/', '/miei-piloti/',
                '/account/', self.manage_url, f'/?stagione={weekend.season.selector}', '/?stagione=1900']
        secrets = ['Ada', 'Bruno', 'Michele', 'Storico', weekend.name,
                   weekend.season.selector, 'id="season-select"', 'class="tabs"', 'account-link']
        for requested in (False, True):
            if requested:
                self.client.post(self.join_url)
            for url in urls:
                with self.subTest(url=url, requested=requested):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 403)
                    # I token casuali potrebbero contenere per caso una delle parole.
                    body = re.sub(r'name="csrfmiddlewaretoken" value="\w+"', '', response.content.decode())
                    self.assertIn(self.league.name, body)  # della lega si vede solo il nome
                    for text in secrets:
                        self.assertNotIn(text, body)
                    self.assertIn(reverse('logout'), body)
                    self.assertIn('no-store', response['Cache-Control'])
                    self.assertEqual(self.client.head(url).status_code, 403)

    def test_manage_page_content_and_navigation(self):
        self.requested()
        owner = self.owner()
        selector = self.pole.weekend.season.selector
        page = owner.get(self.manage_url, {'stagione': selector})
        self.assertContains(page, 'Gestore della lega')
        self.assertContains(page, 'Gestore dei Gran Premi')
        self.assertContains(page, 'Conferma rimozione')
        self.assertNotContains(page, 'Storico')
        # Le iscrizioni alle stagioni restano nel profilo.
        self.assertNotContains(page, 'enrollment-banner')
        self.assertContains(page, f'name="next" value="{self.manage_url}?stagione={selector}"')
        url = f'{reverse("league_remove", args=[self.bruno.pk])}?stagione={selector}'
        self.assertContains(page, f'action="{url}"')
        self.assertRedirects(owner.post(url), self.manage(stagione=selector))

    def test_owner_account_is_protected(self):
        with self.assertRaises(ProtectedError):
            self.michele.user.delete()


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class MultiLeagueBase(WeekendTestCase):
    """Bruno gioca in Amici (gestita da Ada) e gestisce Box; Carla è solo in Box."""

    def setUp(self):
        super().setUp()
        User = get_user_model()
        self.league.owner = self.ada.user
        self.league.save()
        self.box = League.objects.create(name='Box', owner=self.bruno.user)
        self.bruno_box = Membership.objects.create(user=self.bruno.user, league=self.box)
        self.carla = Membership.objects.create(user=User.objects.create_user('Carla', password=PASSWORD), league=self.box)
        self.guest = User.objects.create_user('Ospite', password=PASSWORD)
        for member in (self.bruno_box, self.carla):
            SeasonMembership.objects.create(season=self.season, member=member)
        self.client.force_login(self.bruno.user)
        self.account_url = reverse('account')
        self.manage_url = reverse('league_manage')

    def fill(self, user, total):
        """Porta l'utente a `total` leghe attive."""
        for number in range(total - services.user_leagues(user).count()):
            Membership.objects.create(user=user, league=League.objects.create(name=f'Piena {user.pk}-{number}'))


class MultiLeagueTests(MultiLeagueBase):
    def names(self, text='', user=None):
        return [item['name'] for item in services.search_leagues(user or self.bruno.user, text)[0]]

    # Creazione, nome e limite

    def test_create_league_makes_an_owner_without_gp_powers(self):
        self.assertContains(self.client.get(self.account_url), 'Le tue leghe (2 di 5)')
        response = self.client.post(self.account_url, {
            'azione': 'crea-lega', 'lega': self.box.pk, 'nome': '  Paddock \t  Club ', 'manager': 'on'})
        league = League.objects.get(name='Paddock Club')
        self.assertRedirects(response, f'{self.account_url}?lega={league.pk}&leghe=aperte')
        self.assertEqual(self.client.get('/').context['member'].league, league)
        member = Membership.objects.get(league=league)
        self.assertEqual((league.owner, member.user, member.active, member.manager, member.historical_only),
                         (self.bruno.user, self.bruno.user, True, False, False))
        self.assertFalse(member.season_memberships.exists())
        self.assertEqual(self.client.post(reverse('close_window', args=[self.pole.window_id]),
                                          {'lega': league.pk}).status_code, 403)
        # Nemmeno chi gestisce i GP porta quel ruolo nella lega che crea.
        own = services.create_league(self.ada.user, 'Lega di Ada')
        self.assertFalse(Membership.objects.get(league=own).manager)

    def test_accounts_without_a_league_cannot_create_one(self):
        with self.assertRaises(PermissionDenied):
            services.create_league(self.guest, 'Nuova')
        self.client.force_login(self.guest)
        self.assertEqual(self.client.post(self.account_url, {'azione': 'crea-lega', 'nome': 'Nuova'}).status_code, 403)
        self.assertNotContains(self.client.get(self.account_url), 'Crea una lega', status_code=403)
        self.assertFalse(League.objects.filter(name='Nuova').exists())

    def test_name_validation_is_shared_by_create_and_rename(self):
        League.objects.create(name='Élite')
        # Accento composto, maiuscole e spazi: è sempre lo stesso nome.
        cases = ['', '  \n ', 'x' * 61, 'Am\x00ici', 'Amici\u200b', '\u202eBox', ' aMICI ', 'éLITE', 'e\u0301lite']
        count = League.objects.count()
        for name in cases:
            with self.subTest(name=name):
                with self.assertRaises(ValidationError):
                    services.create_league(self.bruno.user, name)
                with self.assertRaises(ValidationError):
                    services.rename_league(self.bruno_box, name)
        self.assertEqual(League.objects.count(), count)
        self.box.refresh_from_db()
        self.assertEqual(self.box.name, 'Box')
        self.assertEqual(services.create_league(self.bruno.user, 'y' * 60).name, 'y' * 60)
        self.assertEqual(services.rename_league(self.bruno_box, ' BOX  box ').name, 'BOX box')
        self.assertEqual(services.rename_league(self.bruno_box, 'box BOX').name, 'box BOX')

    def test_invalid_names_are_explained_and_kept_in_the_form(self):
        data = {'lega': self.box.pk, 'nome': 'amici'}
        for url, extra in ((self.account_url, {'azione': 'crea-lega'}), (reverse('league_rename'), {})):
            with self.subTest(url=url):
                page = self.client.post(url, {**data, **extra})
                self.assertContains(page, 'Esiste già una lega con questo nome', status_code=400)
                self.assertContains(page, 'name="nome" value="amici"', status_code=400)
                self.assertContains(page, 'aria-invalid="true"', status_code=400)
                self.assertContains(page, 'autofocus', count=1, status_code=400)
        # I selettori della pagina con l'errore riportano alla gestione, non all'azione.
        self.assertEqual(page.context['filter_action'], self.manage_url)

    def test_concurrent_duplicate_name_is_a_friendly_error(self):
        # L'altra scrittura è già arrivata al database quando il controllo non la vedeva ancora.
        with patch.object(services, 'clean_league_name', return_value='Amici'):
            page = self.client.post(self.account_url, {'azione': 'crea-lega', 'lega': self.box.pk, 'nome': 'Amici'})
            self.assertContains(page, 'Esiste già una lega con questo nome', status_code=400)
            with self.assertRaises(ValidationError):
                services.rename_league(self.bruno_box, 'Amici')
        self.assertEqual(Membership.objects.filter(user=self.bruno.user).count(), 2)

    def test_limit_at_create_request_and_accept(self):
        target = League.objects.create(name='Sesta', owner=self.ada.user)
        ada = Membership.objects.create(user=self.ada.user, league=target)
        self.fill(self.bruno.user, 4)
        services.request_join(self.bruno.user, target.pk)
        request = JoinRequest.objects.get()
        # Le iscrizioni non più attive o solo storiche non contano.
        for number, flags in enumerate(({'active': False}, {'historical_only': True})):
            Membership.objects.create(user=self.bruno.user, league=League.objects.create(name=f'Fuori {number}'), **flags)
        services.create_league(self.bruno.user, 'Quinta')
        other = League.objects.create(name='Settima')
        with self.assertRaisesMessage(ValidationError, 'Fai già parte di 5 leghe'):
            services.create_league(self.bruno.user, 'Ancora una')
        with self.assertRaisesMessage(ValidationError, 'Fai già parte di 5 leghe'):
            services.request_join(self.bruno.user, other.pk)
        self.assertContains(self.client.post(reverse('league_join', args=[other.pk]), {'lega': self.box.pk}, follow=True),
                            'Fai già parte di 5 leghe')
        page = self.client.get(self.account_url)
        self.assertContains(page, 'Le tue leghe (5 di 5)')
        self.assertContains(page, 'Hai raggiunto il massimo di 5 leghe')
        for text in ('crea-lega', 'Chiedi di entrare', 'name="cerca"'):
            self.assertNotContains(page, text)

        ada_client = Client()
        ada_client.force_login(self.ada.user)
        page = ada_client.post(reverse('league_accept', args=[request.pk]), {'lega': target.pk}, follow=True)
        self.assertContains(page, 'Bruno fa già parte di 5 leghe, il massimo per ogni utente. La richiesta resta in attesa.')
        self.assertTrue(JoinRequest.objects.filter(pk=request.pk).exists())
        self.assertFalse(Membership.objects.filter(user=self.bruno.user, league=target).exists())
        # Liberato un posto, la stessa richiesta si può accettare.
        services.remove_member(self.ada, self.bruno.pk)
        self.assertEqual(services.accept_request(ada, request.pk), 'Bruno')
        self.assertEqual(services.user_leagues(self.bruno.user).count(), 5)

    # Ricerca e richieste

    def test_search_lists_only_names_of_other_leagues(self):
        for name in ('Écurie Nord', 'écurie sud', 'Scuderia'):
            League.objects.create(name=name, owner=self.ada.user)
        historic = League.objects.create(name='Archivio')
        Membership.objects.create(user=self.bruno.user, league=historic, historical_only=True)
        self.assertEqual(self.names(), ['Scuderia', 'Écurie Nord', 'écurie sud'])
        self.assertEqual(self.names('  ÉCURIE '), ['Écurie Nord', 'écurie sud'])
        self.assertEqual(self.names('%'), [])
        page = self.client.get(self.account_url, {'cerca': 'éCUR', 'stagione': '2027', 'regole': '2025', 'lega': self.box.pk})
        self.assertContains(page, 'Écurie Nord')
        self.assertNotContains(page, 'Scuderia')
        self.assertNotContains(page, 'Ada')
        form = re.search(r'<form class="league-form" method="get".*?</form>', page.content.decode(), re.S).group()
        for field in ('name="stagione" value="2027"', 'name="regole" value="2025"', f'name="lega" value="{self.box.pk}"',
                      'name="cerca" value="éCUR"'):
            self.assertIn(field, form)
        self.assertContains(self.client.get(self.account_url, {'cerca': '<b>'}), 'Nessuna lega trovata')
        self.assertNotContains(self.client.get(self.account_url, {'cerca': '<b>'}), '<b>')

    def test_long_lists_are_cut_and_pending_requests_come_first(self):
        League.objects.bulk_create(League(name=f'Lega {number:02}') for number in range(60))
        last = League.objects.get(name='Lega 59')
        services.request_join(self.bruno.user, last.pk)
        page = self.client.get(self.account_url)
        self.assertEqual(len(page.context['search_results']), 50)
        self.assertEqual(page.context['search_results'][0], {'pk': last.pk, 'name': 'Lega 59', 'requested': True})
        self.assertContains(page, 'L’elenco è incompleto')
        self.assertNotContains(self.client.get(self.account_url, {'cerca': 'Lega 5'}), 'L’elenco è incompleto')

    def test_request_from_the_account_page_keeps_context(self):
        target = League.objects.create(name='Scuderia', owner=self.ada.user)
        url = reverse('league_join', args=[target.pk])
        response = self.client.post(f'{url}?stagione=2027', {'lega': self.box.pk, 'regole': '2025', 'cerca': 'scu'})
        self.assertRedirects(
            response, f'{self.account_url}?stagione=2027&regole=2025&lega={self.box.pk}&cerca=scu&leghe=aperte#cerca-lega')
        self.assertEqual(JoinRequest.objects.get().league, target)
        page = self.client.get(self.account_url, {'cerca': 'scu'})
        self.assertContains(page, 'In attesa')
        self.assertNotContains(page, 'Chiedi di entrare')
        # Finché la richiesta è in attesa la lega resta chiusa e fuori dal selettore.
        self.assertEqual(self.client.get('/', {'lega': target.pk}).status_code, 404)
        self.assertEqual(self.client.post(reverse('league_join', args=[99999])).status_code, 404)

    def test_join_page_survives_any_query(self):
        self.client.force_login(self.guest)
        for url in ('/', '/dashboard/', '/account/', '/gp/99999/', self.manage_url):
            for query in ({'cerca': 'box'}, {'cerca': 'a\x00', 'lega': 'x', 'regole': '1', 'stagione': '-'},
                          {'lega': self.box.pk, 'versus': self.carla.pk, 'cerca': ['', 'box']}):
                with self.subTest(url=url, query=query):
                    page = self.client.get(url, query)
                    self.assertEqual(page.status_code, 403)
                    self.assertContains(page, 'Entra in una lega', status_code=403)
                    for name in ('Carla', 'Bruno', 'Ada'):
                        self.assertNotContains(page, name, status_code=403)
        response = self.client.post(reverse('league_join', args=[self.box.pk]), {'cerca': 'box'})
        self.assertRedirects(response, '/?cerca=box', target_status_code=403)
        self.assertEqual(JoinRequest.objects.get().league, self.box)

    def test_historical_membership_blocks_only_its_league(self):
        historic = Membership.objects.create(user=self.guest, league=self.league, historical_only=True)
        login = {'username': 'Ospite', 'password': PASSWORD}
        client = Client()
        self.assertTrue(client.post(reverse('login'), login).context['form'].errors)
        client.force_login(self.guest)
        self.assertEqual(client.get('/').status_code, 403)
        self.assertEqual(client.post(reverse('league_join', args=[self.box.pk])).status_code, 403)
        self.assertFalse(JoinRequest.objects.exists())
        member = Membership.objects.create(user=self.guest, league=self.box)
        client = Client()
        self.assertRedirects(client.post(reverse('login'), login), '/')
        self.assertEqual(client.get('/').context['member'], member)
        self.assertEqual(client.get('/', {'lega': self.league.pk}).status_code, 404)
        self.assertEqual(client.post(reverse('league_join', args=[self.league.pk])).status_code, 403)
        third = League.objects.create(name='Terza')
        services.request_join(self.guest, third.pk)
        self.assertEqual(JoinRequest.objects.get().league, third)
        # Chi è stato rimosso dalla propria lega può ancora accedere e chiedere.
        Membership.objects.filter(pk=member.pk).update(active=False)
        self.assertRedirects(Client().post(reverse('login'), login), '/', target_status_code=403)
        historic.refresh_from_db()
        self.assertTrue(historic.historical_only)

    # Passaggio da una lega all'altra

    def test_switching_and_foreign_leagues(self):
        self.assertEqual(self.client.get('/').context['member'], self.bruno)
        self.assertEqual(self.client.get('/', {'lega': self.box.pk}).context['member'], self.bruno_box)
        self.assertEqual(self.client.get('/classifica/').context['member'], self.bruno_box)
        page = self.client.get(self.account_url)
        self.assertContains(page, f'href="{self.account_url}?stagione=2027&amp;lega={self.league.pk}&amp;leghe=aperte"')
        self.assertContains(page, f'href="{self.manage_url}?stagione=2027&amp;lega={self.box.pk}"')
        self.assertNotContains(page, f'href="{self.manage_url}?stagione=2027&amp;lega={self.league.pk}"')
        self.assertContains(page, 'Valgono solo per la lega selezionata, «Box».')
        foreign = League.objects.create(name='Estranea', owner=self.ada.user)
        for value in (foreign.pk, 99999, 'x', ''):
            with self.subTest(value=value):
                self.assertEqual(self.client.get('/', {'lega': value}).status_code, 404)
                response = self.client.post(reverse('vote', args=[self.pole.window_id]),
                                            {**self.ballot(self.pole, 'A'), 'lega': value})
                self.assertEqual(response.status_code, 403)
        self.assertFalse(Prediction.objects.exists())
        self.assertEqual(self.client.get('/').context['member'], self.bruno_box)

    def test_stale_tab_acts_in_the_league_of_its_form(self):
        self.client.get('/', {'lega': self.box.pk})
        self.client.post(reverse('vote', args=[self.pole.window_id]), {**self.ballot(self.pole, 'A'), 'lega': self.league.pk})
        self.assertEqual(Prediction.objects.get().member, self.bruno)
        # Anche l'iscrizione alla stagione riguarda la lega del modulo, e vi riporta.
        self.client.get('/', {'lega': self.league.pk})
        response = self.client.post(reverse('season_enrollment', args=[self.season.pk]),
                                    {'azione': 'ritira', 'lega': self.box.pk, 'regole': '2025'})
        self.assertRedirects(response, f'{self.account_url}?stagione=2027&regole=2025')
        self.assertFalse(SeasonMembership.objects.get(member=self.bruno_box).active)
        self.assertTrue(SeasonMembership.objects.get(member=self.bruno).active)
        self.assertEqual(self.client.get(self.account_url).context['member'], self.bruno_box)

    def test_votes_and_standings_are_separate(self):
        services.vote(self.ada, self.pole.window, self.ballot(self.pole, 'B'))
        services.vote(self.bruno, self.pole.window, self.ballot(self.pole, 'A'))
        services.vote(self.bruno_box, self.pole.window, self.ballot(self.pole, 'C'))
        services.vote(self.carla, self.pole.window, self.ballot(self.pole, 'A'))
        self.now.return_value = Q1
        services.publish(self.ada, self.pole, self.ballot(self.pole, 'A'))
        points = {score.prediction.member_id: score.points for score in SessionScore.objects.all()}
        self.assertGreater(points[self.bruno.pk], 0)
        self.assertEqual(points[self.bruno_box.pk], 0)
        self.assertEqual(points[self.carla.pk], points[self.bruno.pk])
        for league, present, absent in ((self.league, 'Ada', 'Carla'), (self.box, 'Carla', 'Ada')):
            for url in ('/', reverse('weekend', args=[self.pole.weekend_id]), '/classifica/', '/dashboard/',
                        '/miei-piloti/', self.account_url):
                with self.subTest(league=league.name, url=url):
                    page = self.client.get(url, {'lega': league.pk})
                    self.assertEqual(page.status_code, 200)
                    self.assertNotContains(page, absent)
            self.assertContains(self.client.get('/classifica/', {'lega': league.pk}), present)
        # Il confronto con un iscritto di un'altra lega non rivela nulla.
        page = self.client.get('/dashboard/', {'lega': self.league.pk, 'versus': self.carla.pk})
        self.assertNotIn('Carla', page.content.decode())

    def test_removed_member_falls_back_to_another_league(self):
        self.client.get('/', {'lega': self.league.pk})
        services.remove_member(self.ada, self.bruno.pk)
        page = self.client.get('/')
        self.assertEqual(page.context['member'], self.bruno_box)
        self.assertEqual(page.context['league_options'], [self.box])
        self.assertEqual(self.client.get('/', {'lega': self.league.pk}).status_code, 404)
        # Può chiedere di rientrare; i voti già dati restano lì.
        self.assertIn('Amici', self.names())

    # Gestione

    def test_owner_actions_never_reach_another_league(self):
        for league in (self.league, self.box):
            services.request_join(self.guest, league.pk)
        amici, box = (JoinRequest.objects.get(league=league) for league in (self.league, self.box))
        actions = [('league_accept', [amici.pk]), ('league_reject', [amici.pk]),
                   ('league_remove', [self.ada.pk]), ('league_remove', [self.bruno.pk])]
        for name, args in actions:
            for league, statuses in ((self.league, {403}), (self.box, {302, 404})):
                with self.subTest(name=name, league=league.name):
                    response = self.client.post(reverse(name, args=args), {'lega': league.pk})
                    self.assertIn(response.status_code, statuses)
        self.assertEqual(self.client.post(reverse('league_rename'), {'lega': self.league.pk, 'nome': 'Presa'}).status_code, 403)
        for operation, args in ((services.accept_request, amici.pk), (services.reject_request, amici.pk),
                                (services.remove_member, self.ada.pk), (services.rename_league, 'Presa')):
            with self.assertRaises(PermissionDenied):
                operation(self.bruno, args)
        self.assertEqual(set(JoinRequest.objects.all()), {amici, box})
        self.assertFalse(Membership.objects.filter(league__in=[self.league, self.box], active=False).exists())
        self.league.refresh_from_db()
        self.assertEqual(self.league.name, 'Amici')

    def test_stale_owner_tab_renames_only_its_league(self):
        second = services.create_league(self.bruno.user, 'Paddock')
        self.client.get('/', {'lega': second.pk})
        rename = reverse('league_rename')
        # Senza la lega del modulo il nome finirebbe alla lega della sessione.
        self.assertEqual(self.client.post(rename, {'nome': 'Sbagliata'}).status_code, 403)
        response = self.client.post(f'{rename}?stagione=2027', {'lega': self.box.pk, 'nome': 'Box uno'})
        self.assertRedirects(response, f'{self.manage_url}?stagione=2027&lega={self.box.pk}')
        self.assertEqual(set(League.objects.values_list('name', flat=True)), {'Amici', 'Box uno', 'Paddock'})
        # Persa l'iscrizione alla lega gestita, le azioni non ricadono sull'altra.
        Membership.objects.filter(pk=self.bruno_box.pk).update(active=False)
        self.assertEqual(self.client.post(rename, {'lega': self.box.pk, 'nome': 'Persa'}).status_code, 403)
        self.assertEqual(self.client.get(self.manage_url, {'lega': self.box.pk}).status_code, 404)
        self.assertEqual(self.client.get(rename).status_code, 302)
        self.assertFalse(League.objects.filter(name__in=['Persa', 'Sbagliata']).exists())

    def test_pending_requests_are_counted_for_each_owned_league(self):
        services.create_league(self.bruno.user, 'Paddock')
        services.request_join(self.guest, self.box.pk)
        services.request_join(self.guest, self.league.pk)
        leagues = self.client.get(self.account_url).context['leagues']
        self.assertEqual({item['league'].name: (item['owned'], item['pending']) for item in leagues},
                         {'Amici': (False, 0), 'Box': (True, 1), 'Paddock': (True, 0)})
        self.assertNotContains(self.client.get(self.account_url), 'Ospite')


class LeaveAndDeleteTests(MultiLeagueBase):
    """Uscire da una lega, eliminarla e il menù «Gestione leghe»."""

    def setUp(self):
        super().setUp()
        self.leave_url = reverse('league_leave')
        self.delete_url = reverse('league_delete')

    def play(self):
        """Voti in entrambe le leghe, risultato pubblicato e una votazione ancora aperta."""
        for member, code in ((self.ada, 'B'), (self.bruno, 'A'), (self.bruno_box, 'A'), (self.carla, 'C')):
            services.vote(member, self.pole.window, self.ballot(self.pole, code))
        services.vote(self.carla, self.pole.window, self.ballot(self.pole, 'A'))  # seconda versione
        self.now.return_value = Q1
        services.publish(self.ada, self.pole, self.ballot(self.pole, 'A'))
        services.vote(self.carla, self.race.window, self.ballot(self.race, 'ABC'))
        for league in (self.league, self.box):
            services.request_join(self.guest, league.pk)

    @staticmethod
    def rows():
        """Tutte le righe delle tabelle del gioco e degli account."""
        models = [*apps.get_app_config('game').get_models(), get_user_model()]
        return {model.__name__: {row['pk']: row for row in model.objects.values('pk', *(
            field.attname for field in model._meta.concrete_fields))} for model in models}

    def client_for(self, user):
        client = Client()
        client.force_login(user)
        return client

    def is_open(self, page):
        menu = re.search(r'<details class="[^"]*league-menu[^>]*>', page.content.decode()).group()
        return menu.endswith(' open>')

    # Uscita

    def test_leaving_keeps_votes_and_acceptance_restores_them(self):
        self.play()
        client = self.client_for(self.carla.user)
        before = self.rows()
        self.assertContains(client.get(self.account_url), 'È la tua unica lega')
        page = client.post(self.leave_url, {'lega': self.box.pk}, follow=True)
        # Senza altre leghe resta la pagina di ingresso, con l'esito.
        self.assertEqual(page.redirect_chain, [('/', 302)])
        self.assertContains(page, 'Sei uscito dalla lega «Box»', status_code=403)
        self.assertContains(page, 'Entra in una lega', status_code=403)
        after = self.rows()
        self.assertFalse(after['Membership'][self.carla.pk].pop('active'))
        self.assertTrue(before['Membership'][self.carla.pk].pop('active'))
        self.assertEqual(after, before)
        self.assertNotContains(self.client.get('/classifica/', {'lega': self.box.pk}), 'Carla')
        # Il secondo clic riceve una spiegazione, non un accesso negato.
        page = client.post(self.leave_url, {'lega': self.box.pk}, follow=True)
        self.assertContains(page, 'Non fai più parte di questa lega.', status_code=403)

        client.post(reverse('league_join', args=[self.box.pk]))
        services.accept_request(self.bruno_box, JoinRequest.objects.get(user=self.carla.user).pk)
        restored = self.rows()
        self.assertTrue(restored['Membership'][self.carla.pk].pop('active'))
        self.assertEqual(restored, before)
        self.assertContains(self.client.get('/classifica/', {'lega': self.box.pk}), 'Carla')

    def test_leaving_another_league_keeps_the_current_one(self):
        third = League.objects.create(name='Terza', owner=self.ada.user)
        Membership.objects.create(user=self.bruno.user, league=third)
        self.client.get('/', {'lega': self.box.pk})
        # Il modulo di ogni riga dichiara la propria lega, non quella selezionata.
        body = self.client.get(self.account_url).content.decode()
        forms = re.findall(rf'<form method="post" action="{self.leave_url}">.*?</form>', body, re.S)
        self.assertEqual([re.search(r'name="lega" value="(\d+)"', form)[1] for form in forms],
                         [str(self.league.pk), str(third.pk)])
        page = self.client.post(f'{self.leave_url}?stagione=2027', {'lega': third.pk, 'regole': '2025'}, follow=True)
        self.assertEqual(page.redirect_chain[0][0],
                         f'{self.account_url}?stagione=2027&regole=2025&lega={self.box.pk}&leghe=aperte')
        self.assertContains(page, 'Sei uscito dalla lega «Terza»')
        self.assertTrue(self.is_open(page))
        self.assertEqual(self.client.get('/').context['member'], self.bruno_box)
        # Uscendo da quella selezionata si passa a una delle rimaste.
        self.client.get('/', {'lega': self.league.pk})
        page = self.client.post(self.leave_url, {'lega': self.league.pk}, follow=True)
        self.assertEqual(page.context['member'], self.bruno_box)
        self.assertEqual(self.client.get('/').context['member'], self.bruno_box)

    def test_owner_and_gp_manager_cannot_leave(self):
        League.objects.filter(pk=self.league.pk).update(owner=None)  # Ada resta solo gestore dei GP
        cases = ((self.bruno.user, self.box, 'può solo eliminarla'), (self.ada.user, self.league, 'non può uscire'))
        for user, league, text in cases:
            with self.subTest(user=user.username):
                client = self.client_for(user)
                page = client.get(self.account_url, {'lega': league.pk})
                body = page.content.decode()
                for form in re.findall(rf'<form method="post" action="{self.leave_url}">.*?</form>', body, re.S):
                    self.assertNotIn(f'name="lega" value="{league.pk}"', form)
                page = client.post(self.leave_url, {'lega': league.pk}, follow=True)
                self.assertContains(page, text)
                self.assertTrue(self.is_open(page))
                self.assertTrue(Membership.objects.get(user=user, league=league).active)

    # Eliminazione

    def test_delete_removes_the_league_and_nothing_else(self):
        self.play()
        services.create_league(self.carla.user, 'Di Carla')
        inactive = Membership.objects.create(user=self.ada.user, league=self.box, active=False)
        gone = {self.bruno_box.pk, self.carla.pk, inactive.pk}
        before = self.rows()
        page = self.client.get(self.manage_url, {'lega': self.box.pk})
        # Il voto di Carla per la gara ancora aperta non si conta: rivelerebbe che ha votato.
        self.assertEqual(page.context['losses'], {'members': 2, 'predictions': 2})
        self.assertContains(page, 'non si può recuperare')
        self.assertNotContains(page, 'unica lega')
        page = self.client.post(self.delete_url, {'lega': self.box.pk, 'conferma': ' Box\t'}, follow=True)
        self.assertEqual(page.redirect_chain[0][0], f'{self.account_url}?lega={self.league.pk}&leghe=aperte')
        self.assertContains(page, 'Lega «Box» eliminata.')
        self.assertTrue(self.is_open(page))
        self.assertEqual(page.context['member'], self.bruno)

        predictions = {pk for pk, row in before['Prediction'].items() if row['member_id'] in gone}
        revisions = {pk for pk, row in before['Revision'].items() if row['prediction_id'] in predictions}
        self.assertEqual((len(predictions), len(revisions)), (3, 4))
        lost = {
            'League': lambda pk, row: pk == self.box.pk,
            'Membership': lambda pk, row: pk in gone,
            'JoinRequest': lambda pk, row: row['league_id'] == self.box.pk,
            'SeasonMembership': lambda pk, row: row['member_id'] in gone,
            'Prediction': lambda pk, row: pk in predictions,
            'Revision': lambda pk, row: pk in revisions,
            'Pick': lambda pk, row: row['revision_id'] in revisions,
            'SessionScore': lambda pk, row: pk in predictions,
        }
        after = self.rows()
        for name, rows in before.items():
            with self.subTest(table=name):
                expected = {pk: row for pk, row in rows.items() if name not in lost or not lost[name](pk, row)}
                self.assertEqual(name in lost, len(expected) < len(rows))
                self.assertEqual(after[name], expected)

        # Secondo clic: nessun errore e nessun effetto.
        page = self.client.post(self.delete_url, {'lega': self.box.pk, 'conferma': 'Box'}, follow=True)
        self.assertContains(page, 'Questa lega non esiste più.')
        services.delete_league(self.bruno_box, 'Box')
        services.leave_league(self.carla)
        self.assertEqual(self.rows(), after)

    def test_members_fall_back_when_their_only_league_is_deleted(self):
        carla = self.client_for(self.carla.user)
        self.assertEqual(carla.get('/', {'lega': self.box.pk}).status_code, 200)
        Membership.objects.filter(pk=self.bruno.pk).delete()
        self.assertContains(self.client.get(self.manage_url), 'È la tua unica lega')
        page = self.client.post(self.delete_url, {'lega': self.box.pk, 'conferma': 'Box'}, follow=True)
        self.assertEqual(page.redirect_chain, [('/', 302)])
        self.assertContains(page, 'Lega «Box» eliminata.', status_code=403)
        self.assertNotIn('lega', self.client.session)
        for client in (self.client, carla):
            for url in ('/', self.account_url, self.manage_url):
                self.assertContains(client.get(url), 'Entra in una lega', status_code=403)
        # Anche un modulo aperto prima dell'eliminazione viene respinto senza errori.
        response = carla.post(reverse('vote', args=[self.pole.window_id]),
                              {**self.ballot(self.pole, 'A'), 'lega': self.box.pk})
        self.assertEqual(response.status_code, 403)
        self.assertTrue(get_user_model().objects.filter(pk=self.carla.user_id).exists())

    def test_wrong_name_deletes_nothing(self):
        League.objects.filter(pk=self.box.pk).update(name='Box Uno')
        before = self.rows()
        for name in ('', 'box uno', 'Box', 'BoxUno', 'Box Uno!', None):
            with self.subTest(name=name):
                data = {'lega': self.box.pk, **({} if name is None else {'conferma': name})}
                page = self.client.post(f'{self.delete_url}?stagione=2027', data)
                self.assertContains(page, 'Il nome non corrisponde', status_code=400)
                self.assertContains(page, 'autofocus', count=1, status_code=400)
                self.assertContains(page, f'name="conferma" value="{name or ""}"', status_code=400)
        self.assertEqual(self.rows(), before)
        self.client.post(self.delete_url, {'lega': self.box.pk, 'conferma': '  Box   Uno '})
        self.assertFalse(League.objects.filter(pk=self.box.pk).exists())

    def test_missing_or_foreign_league_and_non_owner_are_refused(self):
        foreign = League.objects.create(name='Estranea', owner=self.ada.user)
        self.client.get('/', {'lega': self.box.pk})
        carla = self.client_for(self.carla.user)
        before = self.rows()
        cases = [
            (self.client, self.delete_url, {'conferma': 'Box'}),  # scheda senza lega
            (self.client, self.delete_url, {'conferma': 'Amici', 'lega': self.league.pk}),  # non è il gestore
            (carla, self.delete_url, {'conferma': 'Box', 'lega': self.box.pk}),
            (carla, self.leave_url, {}),
        ]
        for value in (foreign.pk, 'x', ''):
            cases += [(self.client, self.delete_url, {'conferma': 'Estranea', 'lega': value}),
                      (self.client, self.leave_url, {'lega': value})]
        for client, url, data in cases:
            with self.subTest(url=url, data=data):
                self.assertEqual(client.post(url, data).status_code, 403)
        for member in (self.carla, self.bruno):
            with self.assertRaises(PermissionDenied):
                services.delete_league(member, member.league.name)
        self.assertEqual(self.rows(), before)

    def test_get_anonymous_and_missing_csrf_do_nothing(self):
        before = self.rows()
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.bruno.user)
        for url in (self.leave_url, self.delete_url):
            data = {'lega': self.box.pk, 'conferma': 'Box'}
            with self.subTest(url=url):
                self.assertRedirects(self.client.get(url, data), f'{self.account_url}?leghe=aperte')
                self.assertEqual(strict.post(url, data).status_code, 403)
                self.assertIn(reverse('login'), Client().post(url, data)['Location'])
        self.assertEqual(self.rows(), before)

    def test_leagues_behind_global_data_cannot_be_deleted(self):
        self.play()
        author = Membership.objects.create(user=self.guest, league=self.box, active=False)
        ada = self.client_for(self.ada.user)
        for reason in ('gestore dei GP', 'autore di un risultato'):
            if reason != 'gestore dei GP':
                # La stessa protezione vale per un autore non più gestore né iscritto.
                Membership.objects.filter(pk=self.ada.pk).update(manager=False)
                ResultVersion.objects.update(author=author)
            client, member = ((ada, self.ada) if reason == 'gestore dei GP' else (self.client, self.bruno_box))
            league = member.league
            before = self.rows()
            with self.subTest(reason=reason):
                page = client.get(self.manage_url, {'lega': league.pk})
                self.assertContains(page, 'Questa lega non si può eliminare')
                self.assertNotContains(page, self.delete_url)
                self.assertNotContains(client.get(self.account_url), '#elimina-lega')
                page = client.post(self.delete_url, {'lega': league.pk, 'conferma': league.name})
                self.assertContains(page, 'Questa lega non si può eliminare', status_code=400)
                # Se il controllo non bastasse, il vincolo del database resta un errore spiegato.
                with patch.object(services, 'protected_league', return_value=False):
                    if ResultVersion.objects.filter(author__league=league).exists():
                        with self.assertRaisesMessage(ValidationError, 'non si può eliminare'):
                            services.delete_league(member, league.name)
                self.assertEqual(self.rows(), before)

    # Menù

    def test_menu_is_closed_until_needed(self):
        services.request_join(self.guest, self.box.pk)
        page = self.client.get(self.account_url)
        self.assertFalse(self.is_open(page))
        body = page.content.decode()
        summary = re.search(r'league-menu.*?</summary>', body, re.S).group()
        self.assertIn('Gestione leghe', summary)
        self.assertIn('1 richiesta in attesa', summary)
        # Password e iscrizioni alle stagioni restano fuori dal menù.
        start, end = body.index('id="gestione-leghe"'), body.index('id="account-enrollment-heading"')
        self.assertLess(body.index('id="account-password-heading"'), start)
        for text in ('account-leagues-heading', 'id="cerca-lega"', 'crea-lega', '#elimina-lega', self.leave_url):
            self.assertTrue(start < body.index(text) < end, text)
        for query in ({'cerca': ''}, {'cerca': 'x'}, {'leghe': 'aperte'}):
            self.assertTrue(self.is_open(self.client.get(self.account_url, query)), query)
        page = self.client.post(self.account_url, {'azione': 'crea-lega', 'lega': self.box.pk, 'nome': 'amici'})
        self.assertTrue(self.is_open(page))
        page = self.client.post(self.account_url, {'azione': 'password', 'lega': self.box.pk})
        self.assertFalse(self.is_open(page))
        # Una richiesta impossibile riporta al menù aperto, con il motivo.
        self.fill(self.bruno.user, 5)
        target = League.objects.create(name='Sesta')
        page = self.client.post(reverse('league_join', args=[target.pk]), {'lega': self.box.pk}, follow=True)
        self.assertContains(page, 'Fai già parte di 5 leghe')
        self.assertTrue(self.is_open(page))
        # Chi non gestisce leghe non vede conteggi.
        page = self.client_for(self.carla.user).get(self.account_url)
        self.assertNotContains(page, 'league-pending')


class LeagueOwnerCommandTests(TestCase):
    def run_command(self, *args):
        out = StringIO()
        call_command('giocatori', *args, stdout=out)
        return out.getvalue()

    def test_first_member_owns_the_league_and_ownership_moves(self):
        self.assertIn('carla è il gestore della lega', self.run_command('aggiungi', 'carla'))
        self.run_command('aggiungi', 'dario')
        league = League.objects.get()
        self.assertEqual(league.owner.username, 'carla')
        self.assertIn('Gestore della lega: carla', self.run_command('elenco'))
        with self.assertRaisesMessage(CommandError, 'è il gestore della lega'):
            self.run_command('disattiva', 'carla')
        self.assertTrue(Membership.objects.get(user__username='carla').active)
        self.run_command('proprietario', 'dario')
        league.refresh_from_db()
        self.assertEqual(league.owner.username, 'dario')
        self.assertFalse(Membership.objects.get(user__username='dario').manager)
        self.assertIn('solo per chiedere di rientrare', self.run_command('disattiva', 'carla'))
        with self.assertRaisesMessage(CommandError, 'non è un iscritto attivo'):
            self.run_command('proprietario', 'carla')

    def test_owner_must_be_an_active_member(self):
        league = League.objects.create(name='Esistente')
        Season.objects.create(year=2027)
        self.run_command('aggiungi', 'carla')
        league.refresh_from_db()
        self.assertIsNone(league.owner)
        self.assertIn('Gestore della lega: non assegnato', self.run_command('elenco'))
        User = get_user_model()
        Membership.objects.create(user=User.objects.create_user('storico'), league=league, historical_only=True)
        Membership.objects.create(user=User.objects.create_user('spento', is_active=False), league=league)
        User.objects.create_user('fuori')
        for name in ('storico', 'spento', 'fuori', 'nessuno'):
            with self.subTest(name=name), self.assertRaises(CommandError):
                self.run_command('proprietario', name)

    def test_adding_from_the_terminal_closes_the_pending_request(self):
        self.run_command('aggiungi', 'carla')
        self.run_command('aggiungi', 'dario')
        self.run_command('disattiva', 'dario')
        services.request_join(get_user_model().objects.get(username='dario'), League.objects.get().pk)
        self.run_command('aggiungi', 'dario')
        self.assertFalse(JoinRequest.objects.exists())
        self.assertTrue(Membership.objects.get(user__username='dario').active)

    def test_pending_account_joins_only_after_acceptance(self):
        with self.assertRaises(CommandError):  # serve prima una lega
            self.run_command('aggiungi', 'mara', '--in-attesa')
        self.run_command('aggiungi', 'gino')
        output = self.run_command('aggiungi', 'mara', '--in-attesa')
        password = output.split('Password (mostrata solo ora): ')[1].split()[0]
        self.assertFalse(Membership.objects.filter(user__username='mara').exists())
        self.assertTrue(self.client.login(username='mara', password=password))
        self.assertEqual(self.client.get(reverse('home')).status_code, 403)
        league = League.objects.get()
        self.client.post(reverse('league_join', args=[league.pk]))
        services.accept_request(
            Membership.objects.get(user__username='gino'), league.join_requests.get().pk)
        self.assertNotEqual(self.client.get(reverse('home')).status_code, 403)
        with self.assertRaises(CommandError):  # non tocca account esistenti
            self.run_command('aggiungi', 'gino', '--in-attesa')

    def test_reset_works_for_accounts_of_any_league_or_none(self):
        self.run_command('aggiungi', 'carla')
        User = get_user_model()
        away = User.objects.create_user('lontano', password=PASSWORD)
        Membership.objects.create(user=away, league=League.objects.create(name='Altra'))
        self.run_command('aggiungi', 'mara', '--in-attesa')
        for name in ('lontano', 'mara'):
            with self.subTest(name=name):
                password = self.run_command('reimposta', name).split('(mostrata solo ora): ')[1].split()[0]
                self.assertTrue(User.objects.get(username=name).check_password(password))
        # Le altre azioni restano sulla prima lega.
        with self.assertRaises(CommandError):
            self.run_command('disattiva', 'lontano')
        self.assertNotIn('lontano', self.run_command('elenco'))
        with self.assertRaisesMessage(CommandError, 'non ha un account'):
            self.run_command('reimposta', 'nessuno')

    def test_adding_from_the_terminal_respects_the_limit(self):
        self.run_command('aggiungi', 'carla')
        user = get_user_model().objects.create_user('pieno')
        for number in range(services.MAX_LEAGUES):
            Membership.objects.create(user=user, league=League.objects.create(name=f'Lega {number}'))
        with self.assertRaisesMessage(CommandError, 'fa già parte di 5 leghe'):
            self.run_command('aggiungi', 'pieno')
        self.assertEqual(services.user_leagues(user).count(), 5)

    def test_demo_league_has_an_owner(self):
        call_command('demo', stdout=StringIO())
        self.assertEqual(League.objects.get().owner.username, 'ada')
