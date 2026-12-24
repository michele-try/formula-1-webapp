"""Scenari sintetici del regolamento, senza dipendenze dai dati della demo."""
import re
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client, TestCase
from django.urls import reverse

from . import services
from .models import (
    Driver, League, Membership, Pick, Prediction, ResultVersion, Revision, Season, SeasonMembership,
    Session, SessionEntry, SessionScore, Team, VotingWindow, Weekend,
)


OPEN = datetime(2027, 5, 7, 18, tzinfo=timezone.utc)
Q1 = datetime(2027, 5, 8, 15, tzinfo=timezone.utc)
FORMATION = Q1 + timedelta(days=1)
MONACO_Q1 = Q1 + timedelta(days=7, hours=1)
SECOND = timedelta(seconds=1)


class WeekendTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.league = League.objects.create(name='Amici')
        cls.ada = Membership.objects.create(
            user=get_user_model().objects.create_user('Ada', password='solo-test'),
            league=cls.league, manager=True,
        )
        cls.bruno = Membership.objects.create(
            user=get_user_model().objects.create_user('Bruno'), league=cls.league,
        )
        cls.season = Season.objects.create(year=2027)
        SeasonMembership.objects.create(season=cls.season, member=cls.bruno)
        monza = Weekend.objects.create(season=cls.season, round_no=1, name='Monza')
        monaco = Weekend.objects.create(season=cls.season, round_no=2, name='Monaco')
        pole = VotingWindow.objects.create(opens_at=OPEN, closes_at=Q1)
        race = VotingWindow.objects.create(opens_at=OPEN, closes_at=FORMATION)
        joint = VotingWindow.objects.create(opens_at=OPEN + timedelta(days=7), closes_at=MONACO_Q1)
        cls.pole = Session.objects.create(weekend=monza, kind='pole', window=pole)
        cls.race = Session.objects.create(weekend=monza, kind='race', window=race)
        cls.mc_pole = Session.objects.create(weekend=monaco, kind='pole', window=joint)
        cls.mc_race = Session.objects.create(weekend=monaco, kind='race', window=joint)

        team = Team.objects.create(name='Scuderia')
        cls.entries = {}
        for number, code in enumerate('ABCDE', start=1):
            driver = Driver.objects.create(code=code * 3, name=f'Pilota {code}')
            for session in (cls.pole, cls.race, cls.mc_pole, cls.mc_race):
                cls.entries[session.pk, code] = SessionEntry.objects.create(
                    session=session, driver=driver, team=team, number=number,
                ).pk

    def setUp(self):
        clock = patch('django.utils.timezone.now', return_value=OPEN)
        self.now = clock.start()
        self.addCleanup(clock.stop)

    @staticmethod
    def without_filters(page):
        """HTML della pagina senza la barra dei selettori stagione, regole e lega."""
        return re.sub(r'<div class="season-filters">.*?</div>', '', page.content.decode(), count=1, flags=re.S)

    def ballot(self, session, codes):
        """B-D indica B in P1, P2 vuota e D in P3."""
        slots = ('pole',) if session.kind == 'pole' else ('P1', 'P2', 'P3')
        return {
            slot: self.entries[session.pk, code] if code != '-' else ''
            for slot, code in zip(slots, codes, strict=True)
        }


class AccessTests(WeekendTestCase):
    def test_login_and_logout(self):
        home = reverse('home')
        login = reverse('login')
        self.assertRedirects(self.client.get(home), f'{login}?next=/')
        response = self.client.post(login, {'username': 'Ada', 'password': 'solo-test'})
        self.assertRedirects(response, home)
        self.assertEqual(self.client.get(home).context['member'], self.ada)
        self.assertRedirects(self.client.post(reverse('logout')), login)
        self.assertRedirects(self.client.get(home), f'{login}?next=/')

    def test_outsider_and_revoked_member_have_no_direct_access(self):
        outsider = get_user_model().objects.create_user('Carla', password='solo-test')
        response = self.client.post(reverse('login'), {'username': 'Carla', 'password': 'solo-test'})
        # L'account entra, ma può solo chiedere di far parte della lega.
        self.assertRedirects(response, reverse('home'), target_status_code=403)
        for user in (self.bruno.user, outsider):
            self.client.force_login(user)
            if user == self.bruno.user:
                Membership.objects.filter(pk=self.bruno.pk).update(active=False)
            for url in (reverse('home'), reverse('weekend', args=[self.pole.weekend_id]),
                        reverse('standings'), reverse('dashboard')):
                with self.subTest(user=user, url=url):
                    self.assertEqual(self.client.get(url).status_code, 403)
            response = self.client.post(reverse('vote', args=[self.pole.window_id]),
                                        self.ballot(self.pole, 'A'))
            self.assertEqual(response.status_code, 403)
        self.assertFalse(Prediction.objects.exists())

    def test_identity_and_manager_permissions_come_from_login(self):
        self.client.force_login(self.bruno.user)
        data = dict(self.ballot(self.pole, 'A'), member_id=self.ada.pk, manager=True)
        vote_url = reverse('vote', args=[self.pole.window_id])
        self.assertEqual(self.client.get(vote_url).status_code, 405)
        self.assertEqual(self.client.post(vote_url, data).status_code, 302)
        self.assertEqual(Prediction.objects.get().member, self.bruno)
        close_url = reverse('close_window', args=[self.pole.window_id])
        self.assertEqual(self.client.post(close_url, data).status_code, 403)
        self.pole.window.refresh_from_db()
        self.assertIsNone(self.pole.window.closed_at)
        self.now.return_value = Q1
        publish_url = reverse('publish', args=[self.pole.pk])
        self.assertEqual(self.client.post(publish_url, data).status_code, 403)
        self.assertFalse(ResultVersion.objects.exists())

    def test_vote_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.ada.user)
        url = reverse('vote', args=[self.pole.window_id])
        self.assertEqual(client.post(url, self.ballot(self.pole, 'B')).status_code, 403)
        self.assertFalse(Prediction.objects.exists())


class VotingTests(WeekendTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.bruno.user)

    def submit(self, session, data, status=302):
        response = self.client.post(reverse('vote', args=[session.window_id]), data)
        self.assertEqual(response.status_code, status)
        return response

    def test_opening_inclusive_deadline_exclusive_and_history(self):
        for session, deadline, first, last in (
            (self.pole, Q1, 'A', 'B'), (self.race, FORMATION, 'BCD', 'CDB'),
        ):
            with self.subTest(session=session.kind):
                self.now.return_value = OPEN - SECOND
                self.submit(session, self.ballot(session, first), 400)
                self.now.return_value = OPEN
                self.submit(session, self.ballot(session, first))
                self.now.return_value = deadline - SECOND
                self.submit(session, self.ballot(session, last))
                self.now.return_value = deadline
                forged = dict(self.ballot(session, first), submitted_at=OPEN.isoformat())
                self.submit(session, forged, 400)
                votes = Prediction.objects.get(member=self.bruno, session=session).revisions
                self.assertEqual(votes.count(), 2)
                for current, when, codes in ((False, OPEN, first), (True, deadline - SECOND, last)):
                    revision = votes.get(current=current)
                    self.assertEqual(revision.submitted_at, when)
                    self.assertEqual(dict(revision.picks.values_list('slot', 'entry_id')),
                                     self.ballot(session, codes))

    def test_vote_reloads_postponed_deadline_at_save_time(self):
        original = self.race.window
        deadline = FORMATION + timedelta(minutes=20)
        VotingWindow.objects.filter(pk=original.pk).update(closes_at=deadline)
        self.now.return_value = FORMATION + timedelta(minutes=10)
        services.vote(self.bruno, original, self.ballot(self.race, 'BCD'))
        self.now.return_value = deadline
        with self.assertRaises(ValidationError):
            services.vote(self.bruno, original, self.ballot(self.race, 'BCE'))
        self.assertEqual(Revision.objects.count(), 1)

    def test_invalid_podium_does_not_replace_previous_vote(self):
        data = self.ballot(self.race, 'BCD')
        self.submit(self.race, data)
        for invalid in (
            self.ballot(self.race, 'BCB'), self.ballot(self.race, '---'),
            dict(data, P1=self.entries[self.pole.pk, 'A']),
            dict(data, P1=[data['P1'], self.entries[self.race.pk, 'A']]),
        ):
            with self.subTest(invalid=invalid):
                self.submit(self.race, dict(invalid, confirm='yes'), 400)
        revision = Revision.objects.get()
        self.assertTrue(revision.current)
        self.assertEqual(dict(revision.picks.values_list('slot', 'entry_id')), data)

    def test_partial_podium_keeps_p3_and_scores_only_after_confirmation(self):
        data = self.ballot(self.race, 'B-D')
        response = self.submit(self.race, data, 400)
        self.assertContains(response, 'Podio incompleto', status_code=400)
        self.assertFalse(Prediction.objects.exists())
        self.submit(self.race, dict(data, confirm='yes'))
        revision = Revision.objects.get()
        self.assertTrue(revision.partial_confirmed)
        self.assertEqual(set(revision.picks.values_list('slot', flat=True)), {'P1', 'P3'})
        self.now.return_value = FORMATION
        services.publish(self.ada, self.race, self.ballot(self.race, 'BCD'))
        self.assertEqual(SessionScore.objects.get().points, 6)

    def test_reveal_by_session_including_manager_and_statistics(self):
        self.submit(self.pole, self.ballot(self.pole, 'A'))
        self.submit(self.race, self.ballot(self.race, 'BCD'))
        self.client.force_login(self.ada.user)
        url = reverse('weekend', args=[self.pole.weekend_id])
        for now, visible, sent in ((OPEN, (), 0), (Q1, ('AAA',), 1),
                                   (FORMATION, ('AAA', 'BBB', 'CCC', 'DDD'), 2)):
            with self.subTest(now=now):
                self.now.return_value = now
                page = self.client.get(url)
                for code in ('AAA', 'BBB', 'CCC', 'DDD'):
                    if code in visible:
                        self.assertContains(page, f'>{code}<')
                    else:
                        self.assertNotContains(page, f'>{code}<')
                # Fuori dai tre selettori in testata nessuna scelta risulta selezionata.
                self.assertNotIn(' selected', self.without_filters(page))
                self.assertIn('no-store', page.headers['Cache-Control'])
                dashboard = self.client.get(reverse('dashboard'))
                self.assertEqual(dashboard.context['sent'], sent)
                self.assertEqual(dashboard.context['popular'], [])
        self.assertEqual(self.client.get(reverse('home')).context['weekend'], self.mc_pole.weekend)

    def test_monaco_requires_both_predictions_and_one_shared_submission(self):
        self.now.return_value = MONACO_Q1 - SECOND
        pole = self.ballot(self.mc_pole, 'B')
        race = self.ballot(self.mc_race, 'BCD')
        for data in (pole, race, dict(pole, P1=race['P1'])):
            self.submit(self.mc_pole, data, 400)
        self.assertFalse(Revision.objects.exists())
        self.submit(self.mc_pole, pole | race)
        self.submit(self.mc_pole, self.ballot(self.mc_pole, 'A') | self.ballot(self.mc_race, 'BBC'), 400)
        self.now.return_value = MONACO_Q1
        self.submit(self.mc_pole, self.ballot(self.mc_pole, 'A') | race, 400)
        self.submit(self.mc_race, race, 400)
        self.assertEqual(Revision.objects.count(), 2)
        revisions = Revision.objects.filter(current=True)
        self.assertEqual({r.prediction.session for r in revisions}, {self.mc_pole, self.mc_race})
        self.assertEqual(len({r.batch_id for r in revisions}), 1)
        self.assertEqual({r.submitted_at for r in revisions}, {MONACO_Q1 - SECOND})
        self.client.force_login(self.ada.user)
        self.assertContains(self.client.get(reverse('home')), '>BBB<', count=2)
        self.assertEqual(self.client.get(reverse('dashboard')).context['sent'], 1)

    def test_monaco_manual_closure_reveals_pole_and_confirmed_partial_podium(self):
        self.now.return_value = MONACO_Q1 - timedelta(minutes=10)
        data = dict(self.ballot(self.mc_pole, 'A'), **self.ballot(self.mc_race, '--D'), confirm='yes')
        self.submit(self.mc_pole, data)
        self.client.force_login(self.ada.user)
        page = self.client.get(reverse('home'))
        self.assertNotContains(page, '>AAA<')
        self.assertNotContains(page, '>DDD<')
        self.now.return_value = MONACO_Q1 - timedelta(minutes=2)
        url = reverse('close_window', args=[self.mc_pole.window_id])
        self.assertEqual(self.client.post(url).status_code, 302)
        self.submit(self.mc_pole, data, 400)
        page = self.client.get(reverse('home'))
        self.assertContains(page, '>AAA<')
        self.assertContains(page, '>DDD<')


class ScoringTests(WeekendTestCase):
    def test_all_sixteen_combinations_against_pole_a_and_podium_bcd(self):
        # Totali manuali per ogni combinazione di posizioni esatte.
        cases = (
            # podio, pole errata, pole esatta
            ('CDB', 0, 5),
            ('BDC', 2, 7),
            ('DCA', 3, 8),
            ('CBD', 4, 9),
            ('BCE', 5, 10),
            ('BED', 6, 11),
            ('ECD', 7, 12),
            ('BCD', 15, 25),
        )
        expected = {}
        for podium, wrong, right in cases:
            for pole, total in (('B', wrong), ('A', right)):
                user = get_user_model().objects.create_user(pole + podium)
                member = Membership.objects.create(user=user, league=self.league)
                SeasonMembership.objects.create(season=self.season, member=member)
                services.vote(member, self.pole.window, self.ballot(self.pole, pole))
                services.vote(member, self.race.window, self.ballot(self.race, podium))
                expected[user.username] = total
        self.now.return_value = FORMATION
        services.publish(self.ada, self.pole, self.ballot(self.pole, 'A'))
        services.publish(self.ada, self.race, self.ballot(self.race, 'BCD'))
        scores = SessionScore.objects.select_related('prediction__member__user')
        self.assertEqual(scores.count(), 32)
        observed = {}
        for score in scores:
            name = score.prediction.member.user.username
            observed[name] = observed.get(name, 0) + score.points
        self.assertEqual(observed, expected)

    def publish(self, session, codes, status=302):
        url = reverse('publish', args=[session.pk])
        response = self.client.post(url, self.ballot(session, codes))
        self.assertEqual(response.status_code, status)

    def test_results_and_corrections_are_authorized_complete_and_idempotent(self):
        self.client.force_login(self.ada.user)
        services.vote(self.ada, self.pole.window, self.ballot(self.pole, 'E'))
        services.vote(self.bruno, self.race.window, self.ballot(self.race, 'CDB'))
        for player, pole in ((self.ada, 'A'), (self.bruno, 'B')):
            services.vote(player, self.pole.window, self.ballot(self.pole, pole))
            services.vote(player, self.race.window, self.ballot(self.race, 'BCD'))
        self.publish(self.pole, 'A', 400)
        self.assertFalse(ResultVersion.objects.exists())

        self.now.return_value = FORMATION
        self.publish(self.race, 'BCD')
        self.assertEqual(list(SessionScore.objects.values_list('base', 'podium_bonus', 'combined_bonus')),
                         [(9, 6, 0), (9, 6, 0)])
        self.publish(self.pole, 'A')
        self.assert_scores((5, 9, 6, 5), (0, 9, 6, 0))

        # Squalifica di D. I nuovi totali sono 10 e 5.
        self.publish(self.race, 'BCE')
        self.publish(self.race, 'BCE')
        self.publish(self.race, 'BCC', 400)
        self.publish(self.race, 'B-D', 400)
        self.assert_scores((5, 5, 0, 0), (0, 5, 0, 0))
        self.assertEqual(ResultVersion.objects.count(), 3)

        # Ripristino del podio iniziale e cancellazione del giro di A.
        self.publish(self.race, 'BCD')
        self.publish(self.pole, 'B')
        self.publish(self.pole, 'B')
        self.assert_scores((0, 9, 6, 0), (5, 9, 6, 5))
        self.assertEqual(ResultVersion.objects.count(), 5)
        self.assertEqual(ResultVersion.objects.filter(official=True, author=self.ada).count(), 2)
        ranking = self.client.get(reverse('standings')).context['ranking']
        self.assertEqual([(row['name'], row['total']) for row in ranking],
                         [('Bruno', 25), ('Ada', 15)])

    def assert_scores(self, ada, bruno):
        self.assertEqual(SessionScore.objects.count(), 4)
        for member, expected in ((self.ada, ada), (self.bruno, bruno)):
            scores = SessionScore.objects.filter(prediction__member=member)
            pole = scores.get(prediction__session=self.pole)
            race = scores.get(prediction__session=self.race)
            self.assertEqual((pole.points, race.base, race.podium_bonus, race.combined_bonus), expected)


class SubstitutionTests(WeekendTestCase):
    """Sostituzione: il voto resta sul pilota scelto, con avviso e senza trasferimento."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.bruno.user)
        self.sub = Driver.objects.create(code='SSS', name='Pilota Sostituto')

    def replace(self, session, code, data, status=302):
        self.client.force_login(self.ada.user)
        response = self.client.post(reverse('publish', args=[session.pk]), dict(
            data, operazione='sostituisci', entry=self.entries[session.pk, code],
        ))
        self.assertEqual(response.status_code, status)
        self.client.force_login(self.bruno.user)
        return response

    def test_vote_stays_on_replaced_driver_with_warning_and_no_points(self):
        url = reverse('weekend', args=[self.race.weekend_id])
        services.vote(self.bruno, self.race.window, self.ballot(self.race, 'BCD'))
        services.vote(self.ada, self.race.window, self.ballot(self.race, 'ACE'))
        self.assertNotContains(self.client.get(url), 'non partecipa più')
        self.replace(self.race, 'B', {'driver': self.sub.pk})
        self.replace(self.race, 'B', {'driver': self.sub.pk})  # ripetuto: nessun effetto
        b = SessionEntry.objects.get(pk=self.entries[self.race.pk, 'B'])
        self.assertEqual(b.status, SessionEntry.REPLACED)
        substitute = b.substitute
        self.assertEqual((substitute.driver, substitute.number, substitute.team_id, substitute.active),
                         (self.sub, b.number, b.team_id, True))
        self.assertEqual(SessionEntry.objects.filter(session=self.race).count(), 6)
        # Nessun trasferimento: il voto punta ancora all'iscrizione del sostituito.
        revision = Revision.objects.get(prediction__member=self.bruno, current=True)
        self.assertEqual(revision.picks.get(slot='P1').entry_id, b.pk)
        page = self.client.get(url)
        self.assertContains(page, '>B non partecipa più a questa sessione (sostituito da Sostituto)')
        # Ada non ha votato B: nessun avviso.
        self.client.force_login(self.ada.user)
        self.assertNotContains(self.client.get(url), 'non partecipa più')
        # Il sostituito non produce punti: il risultato ammette solo partecipanti.
        self.now.return_value = FORMATION
        with self.assertRaises(ValidationError):
            services.publish(self.ada, self.race, self.ballot(self.race, 'BCD'))
        services.publish(self.ada, self.race, {
            'P1': substitute.pk, 'P2': self.entries[self.race.pk, 'C'], 'P3': self.entries[self.race.pk, 'D'],
        })
        score = SessionScore.objects.get(prediction__member=self.bruno)
        self.assertEqual((score.base, score.podium_bonus, score.points), (7, 0, 7))
        self.client.force_login(self.bruno.user)
        page = self.client.get(url)
        self.assertContains(page, 'Il voto resta su di lui e non vale punti')
        self.assertContains(page, '>B (non partecipa)')

    def test_substitute_selectable_and_replaced_rejected_even_by_direct_post(self):
        self.replace(self.pole, 'A', {'code': 'nuo', 'name': 'Pilota Nuovo'})
        new = SessionEntry.objects.get(session=self.pole, driver__code='NUO')
        old = self.entries[self.pole.pk, 'A']
        page = self.client.get(reverse('weekend', args=[self.pole.weekend_id]))
        ballot = self.without_filters(page)
        self.assertIn(f'<option value="{new.pk}"', ballot)
        self.assertNotIn(f'<option value="{old}"', ballot)
        vote_url = reverse('vote', args=[self.pole.window_id])
        response = self.client.post(vote_url, {'pole': old})
        self.assertContains(response, 'non partecipa più', status_code=400)
        self.assertFalse(Revision.objects.exists())
        self.assertEqual(self.client.post(vote_url, {'pole': new.pk}).status_code, 302)
        self.assertEqual(Revision.objects.get().picks.get().entry, new)
        # Le altre sessioni del weekend non cambiano.
        self.assertTrue(SessionEntry.objects.get(pk=self.entries[self.race.pk, 'A']).active)

    def test_withdrawal_and_permissions_and_guards(self):
        # Solo il gestore registra i cambi di partecipanti.
        url = reverse('publish', args=[self.race.pk])
        data = {'operazione': 'sostituisci', 'entry': self.entries[self.race.pk, 'E']}
        self.assertEqual(self.client.post(url, data).status_code, 403)
        with self.assertRaises(PermissionDenied):
            services.replace_entry(self.bruno, SessionEntry.objects.get(pk=data['entry']), {})
        self.assertTrue(SessionEntry.objects.get(pk=data['entry']).active)
        # Ritiro senza sostituto; un secondo invio identico non cambia nulla.
        self.replace(self.race, 'E', {})
        self.replace(self.race, 'E', {})
        self.assertEqual(SessionEntry.objects.get(pk=data['entry']).status, SessionEntry.WITHDRAWN)
        self.replace(self.race, 'E', {'driver': self.sub.pk}, 400)
        self.replace(self.race, 'D', {'driver': Driver.objects.get(code='AAA').pk}, 400)
        self.replace(self.race, 'D', {'code': 'AAA', 'name': 'Doppione'}, 400)
        # Un pilota nel risultato ufficiale va prima rettificato.
        self.now.return_value = FORMATION
        services.publish(self.ada, self.race, self.ballot(self.race, 'BCD'))
        self.replace(self.race, 'B', {'driver': self.sub.pk}, 400)
        self.assertTrue(SessionEntry.objects.get(pk=self.entries[self.race.pk, 'B']).active)


class UndoReplacementTests(WeekendTestCase):
    """Annulla sostituzione: solo prima del risultato, mai a costo di perdere voti."""

    def setUp(self):
        super().setUp()
        self.sub = Driver.objects.create(code='SSS', name='Pilota Sostituto')
        self.original = SessionEntry.objects.get(pk=self.entries[self.race.pk, 'B'])
        self.client.force_login(self.ada.user)

    def swap(self):
        services.replace_entry(self.ada, self.original, {'driver': self.sub.pk})

    def undo(self, entry, status=302, user=None):
        self.client.force_login(user or self.ada.user)
        response = self.client.post(reverse('publish', args=[entry.session_id]), {
            'operazione': 'annulla-sostituzione', 'entry': entry.pk,
        })
        self.assertEqual(response.status_code, status)
        return response

    def substitute(self):
        return SessionEntry.objects.filter(session=self.race, driver=self.sub).first()

    def test_undo_before_publication_restores_original_and_is_idempotent(self):
        services.vote(self.bruno, self.race.window, self.ballot(self.race, 'BCD'))
        self.swap()
        page = self.client.get(reverse('weekend', args=[self.race.weekend_id]))
        self.assertContains(page, 'Annulla sostituzione di B</button>')
        response = self.undo(self.original)
        self.assertContains(self.client.get(response.url), 'Pilota B di nuovo in gara')
        self.undo(self.original)  # ripetuto: nessun effetto
        services.undo_replacement(self.ada, self.original)
        self.original.refresh_from_db()
        self.assertTrue(self.original.active)
        self.assertIsNone(self.substitute())
        self.assertEqual(SessionEntry.objects.filter(session=self.race).count(), 5)
        # Il voto sul pilota originale torna valido e non riceve più avvisi.
        self.client.force_login(self.bruno.user)
        self.assertNotContains(self.client.get(reverse('weekend', args=[self.race.weekend_id])),
                               'non partecipa più')
        self.now.return_value = FORMATION
        services.publish(self.ada, self.race, self.ballot(self.race, 'BCD'))
        self.assertEqual(SessionScore.objects.get(prediction__member=self.bruno).points, 15)

    def test_undo_withdrawal(self):
        withdrawn = SessionEntry.objects.get(pk=self.entries[self.pole.pk, 'E'])
        services.replace_entry(self.ada, withdrawn, {})
        page = self.client.get(reverse('weekend', args=[self.pole.weekend_id]))
        self.assertContains(page, 'Annulla ritiro di E</button>')
        self.undo(withdrawn)
        self.undo(withdrawn)
        withdrawn.refresh_from_db()
        self.assertTrue(withdrawn.active)
        self.assertEqual(SessionEntry.objects.filter(session=self.pole).count(), 5)

    def test_undo_refused_after_publication(self):
        self.swap()
        self.now.return_value = FORMATION
        services.publish(self.ada, self.race, {
            'P1': self.substitute().pk, 'P2': self.entries[self.race.pk, 'C'],
            'P3': self.entries[self.race.pk, 'D'],
        })
        page = self.client.get(reverse('weekend', args=[self.race.weekend_id]))
        self.assertNotContains(page, 'Annulla sostituzione di B')
        response = self.undo(self.original, 400)
        self.assertContains(response, 'Risultato ufficiale già pubblicato', status_code=400)
        with self.assertRaises(ValidationError):
            services.undo_replacement(self.ada, self.original)
        self.original.refresh_from_db()
        self.assertEqual(self.original.status, SessionEntry.REPLACED)
        self.assertIsNotNone(self.substitute())

    def test_undo_refused_when_substitute_was_voted(self):
        self.swap()
        services.vote(self.bruno, self.race.window, {
            'P1': self.substitute().pk, 'P2': self.entries[self.race.pk, 'C'],
            'P3': self.entries[self.race.pk, 'D'],
        })
        # Anche se il voto è poi cambiato, la versione precedente resta nello storico.
        services.vote(self.bruno, self.race.window, self.ballot(self.race, 'CDE'))
        response = self.undo(self.original, 400)
        self.assertContains(response, 'Pilota Sostituto ha già ricevuto voti', status_code=400)
        self.original.refresh_from_db()
        self.assertEqual(self.original.status, SessionEntry.REPLACED)
        self.assertEqual(Pick.objects.filter(entry=self.substitute()).count(), 1)

    def test_undo_reserved_to_manager(self):
        self.swap()
        self.undo(self.original, 403, user=self.bruno.user)
        with self.assertRaises(PermissionDenied):
            services.undo_replacement(self.bruno, self.original)
        self.original.refresh_from_db()
        self.assertEqual(self.original.status, SessionEntry.REPLACED)
        self.assertIsNotNone(self.substitute())
        # Il sostituto non è un'iscrizione da ripristinare; un'iscrizione di altra sessione è 404.
        self.undo(self.substitute(), 400)
        self.client.force_login(self.ada.user)
        response = self.client.post(reverse('publish', args=[self.pole.pk]), {
            'operazione': 'annulla-sostituzione', 'entry': self.original.pk,
        })
        self.assertEqual(response.status_code, 404)


class CancelledSessionTests(WeekendTestCase):
    """Sessione senza esito: nessun punto e nessun bonus combinato del weekend."""

    def setUp(self):
        super().setUp()
        for player in (self.ada, self.bruno):
            services.vote(player, self.pole.window, self.ballot(self.pole, 'A'))
            services.vote(player, self.race.window, self.ballot(self.race, 'BCD'))
        self.now.return_value = FORMATION
        services.publish(self.ada, self.pole, self.ballot(self.pole, 'A'))
        services.publish(self.ada, self.race, self.ballot(self.race, 'BCD'))
        self.client.force_login(self.ada.user)

    def totals(self):
        return {
            (s.prediction.member_id, s.prediction.session_id): (s.base, s.podium_bonus, s.combined_bonus)
            for s in SessionScore.objects.select_related('prediction')
        }

    def operate(self, session, operation, status=302):
        response = self.client.post(reverse('publish', args=[session.pk]), {'operazione': operation})
        self.assertEqual(response.status_code, status)
        return response

    def test_cancelled_qualifying_gives_no_points_and_no_combined_bonus(self):
        self.assertEqual(self.totals()[self.bruno.pk, self.race.pk], (9, 6, 5))
        self.operate(self.pole, 'annulla')
        expected = {(m.pk, self.race.pk): (9, 6, 0) for m in (self.ada, self.bruno)}
        self.assertEqual(self.totals(), expected)
        # Annullamento e ricalcolo ripetuti lasciano invariati i totali.
        self.operate(self.pole, 'annulla')
        services.recalculate(self.pole.weekend)
        services.recalculate(self.pole.weekend)
        self.assertEqual(self.totals(), expected)
        self.assertFalse(ResultVersion.objects.filter(session=self.pole, official=True).exists())
        # Un risultato su sessione annullata è respinto.
        response = self.client.post(reverse('publish', args=[self.pole.pk]), self.ballot(self.pole, 'A'))
        self.assertContains(response, 'Sessione annullata', status_code=400)
        page = self.client.get(reverse('weekend', args=[self.pole.weekend_id]))
        self.assertContains(page, 'Sessione annullata · nessun punto assegnato')
        ranking = self.client.get(reverse('standings')).context['ranking']
        self.assertEqual([row['total'] for row in ranking], [15, 15])
        # Ripristino e nuova pubblicazione riportano il weekend perfetto.
        self.operate(self.pole, 'ripristina')
        self.assertEqual(self.totals(), expected)
        services.publish(self.ada, self.pole, self.ballot(self.pole, 'A'))
        self.assertEqual(self.totals()[self.bruno.pk, self.race.pk], (9, 6, 5))
        self.assertEqual(len(self.totals()), 4)

    def test_cancelled_race_keeps_pole_points_only(self):
        self.operate(self.race, 'annulla')
        self.operate(self.race, 'annulla')
        services.recalculate(self.race.weekend)
        self.assertEqual(self.totals(), {(m.pk, self.pole.pk): (5, 0, 0) for m in (self.ada, self.bruno)})
        self.assertTrue(Session.objects.get(pk=self.race.pk).cancelled)

    def test_cancellation_reserved_to_manager(self):
        before = self.totals()
        self.client.force_login(self.bruno.user)
        self.operate(self.race, 'annulla', 403)
        self.operate(self.race, 'ripristina', 403)
        with self.assertRaises(PermissionDenied):
            services.cancel_session(self.bruno, self.race)
        self.client.force_login(self.ada.user)
        self.operate(self.race, 'cancella-tutto', 404)
        self.assertFalse(Session.objects.filter(cancelled=True).exists())
        self.assertEqual(self.totals(), before)


class EarlyCancellationTests(WeekendTestCase):
    """Annullamento a finestra aperta: blocca i voti della sola sessione, senza svelare nulla."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.ada.user)

    def operate(self, session, operation, status=302):
        self.client.force_login(self.ada.user)
        response = self.client.post(reverse('publish', args=[session.pk]), {'operazione': operation})
        self.assertEqual(response.status_code, status)
        return response

    def submit(self, user, session, data, status=302):
        self.client.force_login(user)
        response = self.client.post(reverse('vote', args=[session.window_id]), data)
        self.assertEqual(response.status_code, status)
        return response

    def test_open_window_cancellation_blocks_only_that_session(self):
        self.submit(self.bruno.user, self.race, self.ballot(self.race, 'BCD'))
        response = self.operate(self.race, 'annulla')
        self.assertTrue(Session.objects.get(pk=self.race.pk).cancelled)
        page = self.client.get(response.url)
        self.assertContains(page, 'Il voto per questa sessione è chiuso')
        # Nuovi invii e modifiche respinti, anche con POST diretto e via servizio.
        self.submit(self.ada.user, self.race, self.ballot(self.race, 'ACE'), 400)
        response = self.submit(self.bruno.user, self.race, self.ballot(self.race, 'CDE'), 400)
        self.assertContains(response, 'Sessione annullata', status_code=400)
        with self.assertRaises(ValidationError):
            services.vote(self.bruno, self.race.window, self.ballot(self.race, 'CDE'))
        self.assertEqual(Revision.objects.filter(prediction__session=self.race).count(), 1)
        self.assertEqual(Prediction.objects.get(session=self.race).member, self.bruno)
        # La pagina non offre più il menù del podio, la pole resta votabile.
        page = self.client.get(reverse('weekend', args=[self.race.weekend_id]))
        self.assertNotContains(page, 'name="P1"')
        self.assertContains(page, 'name="pole"')
        self.assertContains(page, 'Sessione annullata · voto chiuso')
        self.submit(self.bruno.user, self.pole, self.ballot(self.pole, 'A'))
        self.assertTrue(Revision.objects.filter(prediction__session=self.pole).exists())
        # Annullare di nuovo non cambia nulla; anche una sessione in programma si annulla.
        self.operate(self.race, 'annulla')
        self.operate(self.mc_race, 'annulla')
        self.assertTrue(Session.objects.get(pk=self.mc_race.pk).cancelled)
        self.assertFalse(Session.objects.get(pk=self.mc_pole.pk).cancelled)
        # Riservato al gestore anche a finestra aperta.
        self.client.force_login(self.bruno.user)
        response = self.client.post(reverse('publish', args=[self.pole.pk]), {'operazione': 'annulla'})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Session.objects.get(pk=self.pole.pk).cancelled)

    def test_monaco_cancelled_podium_keeps_pole_votable_until_q1(self):
        self.now.return_value = MONACO_Q1 - timedelta(hours=2)
        pole, race = self.ballot(self.mc_pole, 'B'), self.ballot(self.mc_race, 'BCD')
        self.submit(self.bruno.user, self.mc_pole, pole | race)
        self.operate(self.mc_race, 'annulla')
        # L'invio congiunto accetta la sola pole; dati del podio annullato respinti.
        self.submit(self.bruno.user, self.mc_pole, self.ballot(self.mc_pole, 'C') | race, 400)
        self.submit(self.bruno.user, self.mc_race, race, 400)
        self.submit(self.bruno.user, self.mc_pole, self.ballot(self.mc_pole, 'C'))
        self.submit(self.ada.user, self.mc_pole, self.ballot(self.mc_pole, 'A'))
        counted = {
            (r.prediction.member_id, r.prediction.session_id): r.picks.get(slot='P1' if
             r.prediction.session_id == self.mc_race.pk else 'pole').entry_id
            for r in services.counted_revisions()
        }
        self.assertEqual(counted, {
            (self.bruno.pk, self.mc_pole.pk): self.entries[self.mc_pole.pk, 'C'],
            (self.bruno.pk, self.mc_race.pk): self.entries[self.mc_race.pk, 'B'],
            (self.ada.pk, self.mc_pole.pk): self.entries[self.mc_pole.pk, 'A'],
        })
        page = self.client.get(reverse('weekend', args=[self.mc_pole.weekend_id]))
        self.assertContains(page, 'Aggiorna pole</button>')
        self.assertNotContains(page, 'a pole e podio</button>')
        self.assertNotContains(page, 'name="P1"')
        # A Q1 si chiude anche la pole.
        self.now.return_value = MONACO_Q1
        self.submit(self.bruno.user, self.mc_pole, self.ballot(self.mc_pole, 'D'), 400)
        services.publish(self.ada, self.mc_pole, self.ballot(self.mc_pole, 'C'))
        scores = {s.prediction.member_id: s.points for s in SessionScore.objects.all()}
        self.assertEqual(scores, {self.bruno.pk: 5, self.ada.pk: 0})

    def test_restore_before_deadline_reopens_voting(self):
        self.operate(self.pole, 'annulla')
        self.submit(self.bruno.user, self.pole, self.ballot(self.pole, 'A'), 400)
        response = self.operate(self.pole, 'ripristina')
        self.assertContains(self.client.get(response.url), 'si può di nuovo votare')
        self.operate(self.pole, 'ripristina')
        self.assertFalse(Session.objects.get(pk=self.pole.pk).cancelled)
        self.submit(self.bruno.user, self.pole, self.ballot(self.pole, 'A'))
        self.now.return_value = Q1
        self.submit(self.bruno.user, self.pole, self.ballot(self.pole, 'B'), 400)
        services.publish(self.ada, self.pole, self.ballot(self.pole, 'A'))
        self.assertEqual(SessionScore.objects.get(prediction__member=self.bruno).points, 5)

    def test_cancellation_does_not_reveal_votes_before_deadline(self):
        self.submit(self.bruno.user, self.race, self.ballot(self.race, 'BCD'))
        self.submit(self.bruno.user, self.pole, self.ballot(self.pole, 'E'))
        self.operate(self.race, 'annulla')
        self.operate(self.pole, 'annulla')
        url = reverse('weekend', args=[self.race.weekend_id])
        self.client.force_login(self.ada.user)
        page = self.client.get(url)
        for code in ('BBB', 'CCC', 'DDD', 'EEE'):
            self.assertNotContains(page, f'>{code}<')
        self.assertIsNone(page.context['league'])
        self.assertEqual(self.client.get(reverse('dashboard')).context['sent'], 0)
        # L'autore vede ancora il proprio voto; dopo la scadenza la pole si svela.
        self.client.force_login(self.bruno.user)
        self.assertContains(self.client.get(url), '>B</span>')
        self.now.return_value = Q1
        self.client.force_login(self.ada.user)
        page = self.client.get(url)
        self.assertContains(page, '>EEE<')
        self.assertNotContains(page, '>BBB<')


class LeagueTableTests(WeekendTestCase):
    """Tabella unica della lega: riga Risultato, colonne svelate per sessione, cognomi."""

    def setUp(self):
        super().setUp()
        Driver.objects.filter(code='AAA').update(name='Charles Leclerc', short_name='Leclerc')
        services.vote(self.ada, self.pole.window, self.ballot(self.pole, 'B'))
        services.vote(self.ada, self.race.window, self.ballot(self.race, 'CDE'))
        services.vote(self.bruno, self.pole.window, self.ballot(self.pole, 'A'))
        self.url = reverse('weekend', args=[self.pole.weekend_id])

    def section(self, response):
        html = response.content.decode()
        start = html.index('<section class="card league"')
        return html[start:html.index('</section>', start)]

    def rows(self, section):
        body = section[section.index('<tbody>'):]
        return [
            (re.search(r'<th scope="row">(.*?)</th>', row).group(1), ' '.join(re.sub(r'<[^>]+>', ' ', row).split()))
            for row in re.findall(r'<tr.*?</tr>', body, re.S)
        ]

    def test_pole_closed_podium_open_reveals_nothing_of_the_podium(self):
        self.now.return_value = Q1
        self.client.force_login(self.bruno.user)
        response = self.client.get(self.url)
        html = response.content.decode()
        section = self.section(response)
        self.assertEqual(section.count('<table'), 1)
        self.assertEqual([name for name, _ in self.rows(section)], ['Risultato', 'Bruno', 'Ada'])
        self.assertIn('>BBB<', section)  # pole di Ada, chiusa
        self.assertIn('Podio segreto fino al', section)
        # Il podio di Ada non arriva in nessuna forma: né nella tabella né altrove.
        for code in ('CCC', 'DDD', 'EEE'):
            self.assertNotIn(code, section)
            self.assertNotIn(f'>{code}<', html)
        race = next(item for group in response.context['windows'] for item in group['sessions']
                    if item['session'] == self.race)
        self.assertEqual(race['revealed'], [])
        league = response.context['league']
        self.assertEqual([s['revealed'] for s in league['segments']], [True, False])
        for row in league['rows']:
            self.assertNotIn('picks', row['segments'][1])
        # Prima della Q1 resta solo il messaggio di segretezza.
        self.now.return_value = Q1 - SECOND
        response = self.client.get(self.url)
        self.assertIsNone(response.context['league'])
        self.assertNotIn('<table', self.section(response))
        self.assertIn('La pole resta segreta', self.section(response))

    def test_single_table_with_result_first_and_weekend_totals(self):
        self.now.return_value = FORMATION
        services.publish(self.ada, self.pole, self.ballot(self.pole, 'A'))
        self.client.force_login(self.bruno.user)
        section = self.section(self.client.get(self.url))
        headers = [h for h in ('Giocatore', 'Pole', 'P1', 'P2', 'P3', 'Punti') if f'>{h}</th>' in section]
        self.assertEqual(len(headers), 6)
        rows = self.rows(section)
        self.assertEqual(rows[0][0], 'Risultato')
        self.assertIn('AAA', rows[0][1])
        self.assertIn('— — —', rows[0][1])  # podio chiuso ma non ancora ufficiale
        self.assertIn('Podio in attesa', rows[0][1])
        services.publish(self.ada, self.race, self.ballot(self.race, 'CDE'))
        rows = dict(self.rows(self.section(self.client.get(self.url))))
        self.assertIn('AAA Leclerc CCC C DDD D EEE E', rows['Risultato'])
        # Ada: pole errata, podio esatto 9 + 6. Bruno: pole esatta, podio assente.
        self.assertIn('15', rows['Ada'])
        self.assertIn('5 podio assente', rows['Bruno'])
        services.cancel_session(self.ada, self.pole)
        rows = dict(self.rows(self.section(self.client.get(self.url))))
        self.assertIn('Annullata', rows['Risultato'])
        self.assertIn('Pole annullata', rows['Risultato'])
        self.assertTrue(rows['Ada'].endswith(' 15'))
        self.assertIn('pole annullata · podio assente', rows['Bruno'])

    def test_own_row_follows_result_and_is_the_only_highlighted_one(self):
        carla = Membership.objects.create(
            user=get_user_model().objects.create_user('Carla'), league=self.league,
        )
        SeasonMembership.objects.create(season=self.season, member=carla)
        services.vote(carla, self.pole.window, self.ballot(self.pole, 'C'))
        self.now.return_value = Q1
        expected = {
            self.ada: ['Risultato', 'Ada', 'Bruno', 'Carla'],
            self.bruno: ['Risultato', 'Bruno', 'Ada', 'Carla'],
            carla: ['Risultato', 'Carla', 'Ada', 'Bruno'],
        }
        for viewer, order in expected.items():
            with self.subTest(viewer=viewer.user.username):
                self.client.force_login(viewer.user)
                section = self.section(self.client.get(self.url))
                self.assertEqual([name for name, _ in self.rows(section)], order)
                tags = re.findall(r'<tr[^>]*>\s*<th scope="row">(.*?)</th>', section)
                self.assertEqual(tags, order)
                highlighted = re.findall(r'<tr class="personal">\s*<th scope="row">(.*?)</th>', section)
                self.assertEqual(highlighted, [viewer.user.username])
                self.assertEqual(section.count('personal'), 1)
                # La segretezza non cambia: il podio ancora aperto resta un solo blocco
                # chiuso sulla prima riga dei giocatori, senza scelte di nessuno.
                self.assertEqual(section.count('Podio segreto fino al'), 1)
                for code in ('DDD', 'EEE'):
                    self.assertNotIn(f'>{code}<', section)

    def test_surnames_on_page_and_codes_with_colour_in_menus(self):
        self.client.force_login(self.ada.user)
        page = self.client.get(self.url)
        self.assertContains(page, 'data-driver-select', count=8)  # pole, 3 podio, 2 × (assente, sostituto)
        self.assertContains(page, f'data-code="AAA" data-name="Leclerc" data-color="#888888"')
        self.assertContains(page, '>AAA · Leclerc · Scuderia #1</option>')
        self.assertNotContains(page, 'Charles Leclerc')
        self.now.return_value = FORMATION
        page = self.client.get(self.url)
        self.assertNotContains(page, 'Charles')
        self.client.force_login(self.bruno.user)
        page = self.client.get(self.url)
        self.assertContains(page, '</i>Leclerc</span>')  # scelta chiusa di Bruno
        self.assertNotContains(page, 'Charles')


class EarlierDeadlineTests(WeekendTestCase):
    """Limite previsto alle 15:00, inizio effettivo alle 14:58 verificato dopo la sessione."""

    def test_only_last_revision_before_effective_deadline_counts(self):
        from .analytics import report
        from .views import voting_windows

        self.now.return_value = Q1 - timedelta(minutes=6)
        services.vote(self.ada, self.pole.window, self.ballot(self.pole, 'A'))
        self.now.return_value = Q1 - timedelta(minutes=1)
        services.vote(self.ada, self.pole.window, self.ballot(self.pole, 'B'))
        services.vote(self.bruno, self.pole.window, self.ballot(self.pole, 'A'))
        # L'anticipo emerge dopo la chiusura: le versioni delle 14:59 perdono validità.
        VotingWindow.objects.filter(pk=self.pole.window_id).update(
            closes_at=Q1 - timedelta(minutes=2),
        )
        self.pole.refresh_from_db()
        self.now.return_value = Q1 + timedelta(hours=2)
        services.publish(self.ada, self.pole, self.ballot(self.pole, 'A'))

        counted = services.counted_revisions().filter(prediction__session=self.pole)
        self.assertEqual(
            [(r.prediction.member_id, r.submitted_at) for r in counted],
            [(self.ada.pk, Q1 - timedelta(minutes=6))],
        )
        for _ in range(2):
            self.assertEqual(
                list(SessionScore.objects.values_list('prediction__member', 'base')),
                [(self.ada.pk, 5)],
            )
            services.recalculate(self.pole.weekend)

        window = voting_windows(self.ada, self.pole.weekend)
        item = next(i for g in window for i in g['sessions'] if i['session'].pk == self.pole.pk)
        self.assertEqual(item['submitted_at'], Q1 - timedelta(minutes=6))
        self.assertEqual(item['fields'][0]['pick'].pk, self.entries[self.pole.pk, 'A'])
        revealed = {p['member_id']: (p['submitted'], p['score'] and p['score'].points)
                    for p in item['revealed']}
        self.assertEqual(revealed, {self.ada.pk: (True, 5), self.bruno.pk: (False, None)})

        gp = next(gp for gp in report(self.ada, self.season)['breakdown']
                  if gp['weekend'].pk == self.pole.weekend_id)
        rows = {row['name']: (row['pole'], row['total']) for row in gp['rows']}
        self.assertEqual(rows, {'Ada': (5, 5), 'Bruno': ('Assente', 0)})


class CancelledPresentationTests(WeekendTestCase):
    """GP aperto all'ingresso, chiusura manuale e scheda di voto con sessioni annullate."""

    def cancel(self, *sessions):
        Session.objects.filter(pk__in=[s.pk for s in sessions]).update(cancelled=True)

    def entry_round(self):
        self.client.force_login(self.bruno.user)
        return self.client.get(reverse('home')).context['weekend'].round_no

    def test_entry_skips_fully_cancelled_gp_while_season_runs(self):
        self.assertEqual(self.entry_round(), 1)
        # Una sola sessione annullata non basta per saltare il GP.
        self.cancel(self.race)
        self.assertEqual(self.entry_round(), 1)
        self.cancel(self.pole)
        self.assertEqual(self.entry_round(), 2)

    def test_entry_opens_last_played_gp_when_season_is_over(self):
        self.now.return_value = MONACO_Q1 + timedelta(days=30)
        self.assertEqual(self.entry_round(), 2)
        self.cancel(self.mc_race)
        self.assertEqual(self.entry_round(), 2)
        self.cancel(self.mc_pole)
        self.assertEqual(self.entry_round(), 1)
        # Ripiego invariato: tutto annullato, si apre l'ultimo GP del calendario.
        self.cancel(self.pole, self.race)
        self.assertEqual(self.entry_round(), 2)
        # La vista con GP esplicito non cambia.
        url = reverse('weekend', args=[self.pole.weekend_id])
        self.assertEqual(self.client.get(url).context['weekend'].round_no, 1)

    def test_entry_needs_no_extra_query_per_weekend(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.now.return_value = MONACO_Q1 + timedelta(days=30)
        self.cancel(self.mc_pole, self.mc_race)
        self.client.force_login(self.bruno.user)
        counts = []
        for round_no in (3, 4):
            weekend = Weekend.objects.create(season=self.season, round_no=round_no, name='Extra')
            window = VotingWindow.objects.create(opens_at=OPEN, closes_at=Q1)
            Session.objects.create(weekend=weekend, kind='pole', window=window, cancelled=True)
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(reverse('home')).context['weekend'].round_no, 1)
            counts.append(len(queries))
        self.assertEqual(counts[0], counts[1])

    def test_close_label_follows_sessions_not_cancelled(self):
        self.now.return_value = MONACO_Q1 - timedelta(hours=2)
        self.client.force_login(self.ada.user)
        url = reverse('weekend', args=[self.mc_pole.weekend_id])
        close = reverse('close_window', args=[self.mc_pole.window_id])
        page = self.client.get(url)
        self.assertContains(page, 'Chiudi pole e podio</button>')
        for cancelled, label in ((self.mc_race, 'Chiudi pole</button>'),
                                 (self.mc_pole, 'Chiudi podio</button>')):
            with self.subTest(cancelled=cancelled.kind):
                Session.objects.filter(window=self.mc_pole.window).update(cancelled=False)
                self.cancel(cancelled)
                page = self.client.get(url)
                self.assertContains(page, label)
                self.assertContains(page, f'action="{close}"')
                self.assertNotContains(page, 'Chiudi pole e podio')
        self.cancel(self.mc_pole, self.mc_race)
        page = self.client.get(url)
        self.assertNotContains(page, f'action="{close}"')
        self.assertNotContains(page, '>Chiudi ')
        # Il POST alla chiusura resta invariato (stesso URL, stessi campi).
        Session.objects.update(cancelled=False)
        self.assertEqual(self.client.post(close).status_code, 302)

    def test_cancelled_session_without_votes_shows_no_empty_boxes(self):
        self.client.force_login(self.bruno.user)
        url = reverse('weekend', args=[self.race.weekend_id])
        self.cancel(self.race)
        page = self.client.get(url)
        self.assertNotContains(page, 'fixed-pick')
        self.assertContains(page, 'Sessione annullata · voto chiuso')
        self.assertContains(page, 'name="pole"')
        # Dopo la scadenza la pole senza voto mostra il riquadro, il podio annullato no.
        self.now.return_value = FORMATION
        page = self.client.get(url)
        self.assertContains(page, 'fixed-pick', count=1)
        self.assertContains(page, 'Sessione annullata · nessun punto assegnato')
        self.cancel(self.pole)
        self.assertNotContains(self.client.get(url), 'fixed-pick')

    def test_cancelled_session_keeps_the_user_votes_visible(self):
        self.client.force_login(self.bruno.user)
        url = reverse('weekend', args=[self.race.weekend_id])
        self.client.post(reverse('vote', args=[self.race.window_id]), self.ballot(self.race, 'B-D'))
        self.client.post(reverse('vote', args=[self.race.window_id]),
                         self.ballot(self.race, 'B-D') | {'confirm': 'yes'})
        self.assertTrue(Prediction.objects.filter(session=self.race).exists())
        self.cancel(self.race)
        page = self.client.get(url)
        self.assertContains(page, 'fixed-pick', count=3)
        self.assertContains(page, '</i>B</span>')
        self.assertContains(page, '>—</span>')


class CircuitBannerTests(WeekendTestCase):
    """Ogni GP del calendario 2026 ha tracciato reale e bandiera, con id stabile del circuito."""

    # (round, nome del GP, circuito, data) come li crea history_import dallo storico 2026.
    CALENDAR_2026 = [
        (1, 'Australia', 'Albert Park Circuit', '2026-03-08', 'au-1953'),
        (2, 'Cina', 'Shanghai International Circuit', '2026-03-15', 'cn-2004'),
        (3, 'Giappone', 'Suzuka Circuit', '2026-03-29', 'jp-1962'),
        (4, 'Bahrain', 'Bahrain International Circuit', '2026-04-12', 'bh-2002'),
        (5, 'Arabia Saudita', 'Jeddah Corniche Circuit', '2026-04-19', 'sa-2021'),
        (6, 'Miami', 'Miami International Autodrome', '2026-05-03', 'us-2022'),
        (7, 'Canada', 'Circuit Gilles Villeneuve', '2026-05-24', 'ca-1978'),
        (8, 'Monaco', 'Circuit de Monaco', '2026-06-07', 'mc-1929'),
        (9, 'Catalunya', 'Circuit de Barcelona-Catalunya', '2026-06-14', 'es-1991'),
        (10, 'Austria', 'Red Bull Ring', '2026-06-28', 'at-1969'),
        (11, 'Gran Bretagna', 'Silverstone Circuit', '2026-07-05', 'gb-1948'),
        (12, 'Belgio', 'Circuit de Spa-Francorchamps', '2026-07-19', 'be-1925'),
        (13, 'Ungheria', 'Hungaroring', '2026-07-26', 'hu-1986'),
        (14, 'Olanda', 'Circuit Zandvoort', '2026-08-23', 'nl-1948'),
        (15, 'Italia', 'Autodromo Nazionale Monza', '2026-09-06', 'it-1922'),
        (16, 'Spagna', '', '2026-09-13', 'es-2026'),
        (17, 'Azerbaijan', 'Baku City Circuit', '2026-09-26', 'az-2016'),
        (18, 'Singapore', 'Marina Bay Street Circuit', '2026-10-11', 'sg-2008'),
        (19, 'Austin', 'Circuit of the Americas', '2026-10-25', 'us-2012'),
        (20, 'Messico', 'Autodromo Hermanos Rodriguez', '2026-11-01', 'mx-1962'),
        (21, 'Brasile', 'Autodromo Jose Carlos Pace', '2026-11-08', 'br-1940'),
        (22, 'Las Vegas', 'Las Vegas Strip Circuit', '2026-11-22', 'us-2023'),
        (23, 'Qatar', 'Lusail International Circuit', '2026-11-29', 'qa-2004'),
        (24, 'Abu Dhabi', 'Yas Marina Circuit', '2026-12-06', 'ae-2009'),
    ]

    def gp(self, name, circuit='', day=None, season=None):
        return Weekend(season=season or self.season, round_no=99, name=name, circuit=circuit,
                       event_date=datetime.fromisoformat(day).date() if day else None)

    def test_every_2026_grand_prix_has_real_track_and_flag(self):
        from .circuits import TRACKS, circuit_key, track_for
        keys = set()
        for _, name, circuit, day, expected in self.CALENDAR_2026:
            with self.subTest(name):
                weekend = self.gp(name, circuit, day)
                self.assertEqual(circuit_key(weekend), expected)
                track = track_for(weekend)
                self.assertFalse(track['fallback'])
                self.assertEqual(track['path'], TRACKS[expected]['path'])
                self.assertRegex(track['path'], r'^M[\d. ]+L[\d. ]+Z$')
                self.assertTrue(0 <= track['start_x'] <= 450 and 46 <= track['start_y'] <= 224)
                self.assertIn('<svg viewBox="0 0 30 20"', track['flag'])
                keys.add(expected)
        self.assertEqual(len(keys), 24)

    def test_mapping_is_stable_and_unambiguous(self):
        from .circuits import ALIASES, VENUES, circuit_key, normalize, track_for
        aliases = [normalize(a) for names in VENUES.values() for a in names]
        self.assertEqual(len(aliases), len(set(aliases)), 'alias condiviso tra due circuiti')
        self.assertEqual(len(ALIASES), len(aliases))
        # Il circuito prevale sul nome mostrato, che può cambiare.
        self.assertEqual(circuit_key(self.gp('Gran Premio d’Italia', 'Autodromo Nazionale Monza')), 'it-1922')
        self.assertEqual(circuit_key(self.gp('Qualsiasi', 'Circuit Gilles-Villeneuve')), 'ca-1978')
        # Senza circuito, "Spagna" è ambiguo: decide la località del calendario alla data.
        self.assertEqual(circuit_key(self.gp('Spagna', '', '2026-09-13')), 'es-2026')
        self.assertIsNone(circuit_key(self.gp('Spagna')))
        # Nomi dei GP della demo e dei test.
        self.assertEqual(circuit_key(self.gp('Monza', 'M')), 'it-1922')
        self.assertEqual(circuit_key(self.gp('Monaco', 'MC')), 'mc-1929')
        # Circuito sconosciuto: ripiego neutro dichiarato, senza bandiera.
        unknown = track_for(self.gp('Atlantide', 'Circuito immaginario'))
        self.assertTrue(unknown['fallback'])
        self.assertIsNone(unknown['key'])
        self.assertIsNone(unknown['flag'])

    def test_banner_renders_track_and_flag_without_external_resources(self):
        self.client.force_login(self.ada.user)
        for weekend_id, key in [(self.pole.weekend_id, 'it-1922'), (self.mc_pole.weekend_id, 'mc-1929')]:
            page = self.client.get(reverse('weekend', args=[weekend_id]))
            self.assertContains(page, f'data-circuit="{key}"')
            self.assertContains(page, '<span class="flag" aria-hidden="true"><svg viewBox="0 0 30 20"')
            self.assertNotContains(page, 'jsdelivr')
            self.assertNotRegex(page.content.decode(), r'<(?:img|image|use)[^>]+href="(?:https?:)?//')
        unknown = Weekend.objects.create(season=self.season, round_no=3, name='Atlantide')
        page = self.client.get(reverse('weekend', args=[unknown.pk]))
        self.assertContains(page, 'data-circuit="fallback"')
        self.assertNotContains(page, 'class="flag"')

    def test_login_uses_real_monza_track(self):
        from .circuits import TRACKS
        page = self.client.get(reverse('login'))
        self.assertContains(page, 'data-circuit="it-1922"')
        self.assertContains(page, TRACKS['it-1922']['path'])

    def test_new_2027_circuits_have_tracks_and_flags(self):
        from .circuits import track_for
        for name, circuit, key in (
            ('Portogallo', 'Autódromo Internacional do Algarve', 'pt-2008'),
            ('Turchia', 'Istanbul Park', 'tr-2005'),
        ):
            with self.subTest(name=name):
                track = track_for(self.gp(name, circuit))
                self.assertEqual(track['key'], key)
                self.assertFalse(track['fallback'])
                self.assertIsNotNone(track['flag'])
