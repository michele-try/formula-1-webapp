"""Scenari A2 indipendenti: sostituzione del pilota, sessione annullata, parità,
annullamento prima della chiusura e annulla sostituzione.

Esiti attesi calcolati a mano da docs/game_rules.md (decisioni del 20 dicembre
2026). Punti: pole 5; P1 2, P2 3, P3 4; podio esatto +6 (15); pole e podio
esatti +5 combinato sulla gara (25 nel weekend).
"""
from datetime import timedelta
from itertools import count
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import services
from .analytics import report
from .models import (
    Driver, League, Membership, Pick, Prediction, ResultVersion, Revision, Season, SeasonMembership, Session, SessionEntry,
    SessionScore, Team, VotingWindow, Weekend,
)

CODES = ['AAA', 'BBB', 'CCC', 'DDD', 'EEE', 'FFF']


class A2Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.league = League.objects.create(name='Lega A2')
        self.users = {}
        self.members = {}
        for name in ('ada', 'bruno', 'carla'):
            user = User.objects.create_user(name, password='x')
            self.users[name] = user
            self.members[name] = Membership.objects.create(
                user=user, league=self.league, manager=name == 'ada',
            )
        self.ada, self.bruno, self.carla = (self.members[n] for n in ('ada', 'bruno', 'carla'))
        self.outsider = User.objects.create_user('estraneo', password='x')
        self.season = Season.objects.create(year=2027)
        for member in self.members.values():
            SeasonMembership.objects.create(season=self.season, member=member)
        self.team = Team.objects.create(name='Scuderia')
        self.drivers = {c: Driver.objects.create(code=c, name=f'Pilota {c}') for c in CODES}
        # Pilota libero, non iscritto a nessuna sessione.
        self.free = Driver.objects.create(code='XXX', name='Riserva X')
        now = timezone.now()
        # Ordine degli eventi indipendente dagli aggiustamenti dell'orologio del PC.
        ticks = count()
        self.enterContext(patch(
            'django.utils.timezone.now',
            side_effect=lambda: now + timedelta(microseconds=next(ticks)),
        ))
        self.monza = Weekend.objects.create(season=self.season, round_no=1, name='Monza', circuit='M')
        self.monza_pole = self.make_session(self.monza, 'pole', self.window(now))
        self.monza_race = self.make_session(self.monza, 'race', self.window(now))
        self.monaco = Weekend.objects.create(season=self.season, round_no=2, name='Monaco', circuit='MC')
        joint = self.window(now)
        self.monaco_pole = self.make_session(self.monaco, 'pole', joint)
        self.monaco_race = self.make_session(self.monaco, 'race', joint)

    # --- strumenti -------------------------------------------------------
    def window(self, now):
        return VotingWindow.objects.create(
            opens_at=now - timedelta(days=1), closes_at=now + timedelta(days=1),
        )

    def make_session(self, weekend, kind, window):
        session = Session.objects.create(weekend=weekend, kind=kind, window=window)
        for i, code in enumerate(CODES, start=1):
            SessionEntry.objects.create(
                session=session, driver=self.drivers[code], team=self.team, number=i,
            )
        return session

    def e(self, session, code):
        return SessionEntry.objects.get(session=session, driver__code=code)

    def data(self, session, *codes, **extra):
        slots = services.SLOTS[session.kind]
        out = {slot: str(self.e(session, c).pk) for slot, c in zip(slots, codes) if c}
        out.update(extra)
        return out

    def vote(self, member, session, *codes):
        services.vote(member, session.window, self.data(session, *codes))

    def vote_monaco(self, member, pole, podium):
        data = self.data(self.monaco_pole, pole)
        data.update(self.data(self.monaco_race, *podium))
        services.vote(member, self.monaco_pole.window, data)

    def close(self, session):
        services.close_window(self.ada, Session.objects.get(pk=session.pk).window)

    def publish(self, session, *codes):
        services.publish(self.ada, Session.objects.get(pk=session.pk), self.data(session, *codes))

    def cancel(self, session, cancelled=True, member=None):
        services.cancel_session(member or self.ada, Session.objects.get(pk=session.pk), cancelled)

    def points(self, member, session):
        score = SessionScore.objects.filter(
            prediction__member=member, prediction__session=session,
        ).first()
        return None if score is None else score.points

    def total(self, member, weekend):
        return sum(s.points for s in SessionScore.objects.filter(
            prediction__member=member, prediction__session__weekend=weekend,
        ))

    def picks(self, member, session):
        prediction = Prediction.objects.get(member=member, session=session)
        revision = prediction.revisions.get(current=True)
        return {p.slot: p.entry for p in revision.picks.all()}

    def post_op(self, user, session, operazione, **extra):
        self.client.force_login(user)
        return self.client.post(
            reverse('publish', args=[session.pk]), {'operazione': operazione, **extra},
        )


class SubstitutionBeforeClosure(A2Base):
    """Pilota sostituito prima della chiusura."""

    def test_vote_stays_warning_no_transfer_zero_points(self):
        old = self.e(self.monza_pole, 'AAA')
        self.vote(self.ada, self.monza_pole, 'AAA')
        self.vote(self.bruno, self.monza_pole, 'BBB')
        self.client.force_login(self.users['ada'])
        response = self.client.post(reverse('publish', args=[self.monza_pole.pk]), {
            'operazione': 'sostituisci', 'entry': old.pk, 'driver': self.free.pk,
        })
        self.assertEqual(response.status_code, 302)
        old.refresh_from_db()
        self.assertEqual(old.status, SessionEntry.REPLACED)
        sub = SessionEntry.objects.get(session=self.monza_pole, driver=self.free)
        self.assertTrue(sub.active)
        self.assertEqual(sub.replaces, old)
        self.assertEqual(sub.number, old.number)
        # Il voto resta sul pilota scelto, nessun trasferimento.
        self.assertEqual(self.picks(self.ada, self.monza_pole)['pole'], old)
        # Avviso all'autore.
        page = self.client.get(reverse('weekend', args=[self.monza.pk])).content.decode()
        self.assertIn('>AAA non partecipa più', page)
        self.assertIn('sostituito da X', page)
        # Nessun avviso (né fuga di informazioni) per chi non l'ha votato.
        self.client.force_login(self.users['bruno'])
        page = self.client.get(reverse('weekend', args=[self.monza.pk])).content.decode()
        self.assertNotIn('non partecipa più', page)
        # Sostituito respinto anche via POST diretto; la versione precedente resta.
        response = self.client.post(
            reverse('vote', args=[self.monza_pole.window_id]), {'pole': old.pk},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.picks(self.bruno, self.monza_pole)['pole'].driver.code, 'BBB')
        with self.assertRaises(ValidationError):
            self.vote(self.carla, self.monza_pole, 'AAA')
        self.assertFalse(Prediction.objects.filter(member=self.carla).exists())
        # Il sostituto è votabile.
        response = self.client.post(
            reverse('vote', args=[self.monza_pole.window_id]), {'pole': sub.pk},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.picks(self.bruno, self.monza_pole)['pole'], sub)
        # Il sostituito non può essere il risultato ufficiale.
        self.close(self.monza_pole)
        with self.assertRaises(ValidationError):
            services.publish(self.ada, self.monza_pole, {'pole': str(old.pk)})
        services.publish(self.ada, self.monza_pole, {'pole': str(sub.pk)})
        self.assertEqual(self.points(self.ada, self.monza_pole), 0)
        self.assertEqual(self.points(self.bruno, self.monza_pole), 5)

    def test_replaced_podium_position_scores_zero_others_count(self):
        # Ada: pole AAA, podio BBB CCC DDD. Bruno: pole AAA, podio BBB NEW DDD dopo il cambio.
        self.vote(self.ada, self.monza_pole, 'AAA')
        self.vote(self.bruno, self.monza_pole, 'AAA')
        self.vote(self.ada, self.monza_race, 'BBB', 'CCC', 'DDD')
        services.replace_entry(self.ada, self.e(self.monza_race, 'CCC'),
                               {'code': 'new', 'name': 'Nuovo Titolare'})
        new = SessionEntry.objects.get(session=self.monza_race, driver__code='NEW')
        self.assertEqual(new.replaces.driver.code, 'CCC')
        # Il sostituto non entra nella qualifica.
        self.assertFalse(self.monza_pole.entries.filter(driver__code='NEW').exists())
        services.vote(self.bruno, self.monza_race.window, {
            'P1': str(self.e(self.monza_race, 'BBB').pk), 'P2': str(new.pk),
            'P3': str(self.e(self.monza_race, 'DDD').pk),
        })
        self.close(self.monza_pole)
        self.close(self.monza_race)
        self.publish(self.monza_pole, 'AAA')
        services.publish(self.ada, self.monza_race, {
            'P1': str(self.e(self.monza_race, 'BBB').pk), 'P2': str(new.pk),
            'P3': str(self.e(self.monza_race, 'DDD').pk),
        })
        # Ada: P1 2 + P3 4 = 6, nessun bonus. Totale 11.
        self.assertEqual(self.points(self.ada, self.monza_race), 6)
        self.assertEqual(self.total(self.ada, self.monza), 11)
        # Bruno: podio esatto 15 + combinato 5 = 20. Totale 25.
        self.assertEqual(self.points(self.bruno, self.monza_race), 20)
        self.assertEqual(self.total(self.bruno, self.monza), 25)

    def test_withdrawal_without_substitute(self):
        self.vote(self.ada, self.monza_race, 'AAA', 'BBB', 'CCC')
        entry = self.e(self.monza_race, 'AAA')
        services.replace_entry(self.ada, entry, {})
        entry.refresh_from_db()
        self.assertEqual(entry.status, SessionEntry.WITHDRAWN)
        self.assertEqual(self.monza_race.entries.filter(status='active').count(), 5)
        self.assertEqual(self.picks(self.ada, self.monza_race)['P1'], entry)
        self.close(self.monza_race)
        self.publish(self.monza_race, 'BBB', 'CCC', 'DDD')
        # BBB e CCC in posizione diversa: 0. AAA ritirato: 0.
        self.assertEqual(self.points(self.ada, self.monza_race), 0)

    def test_monaco_joint_submission_with_replaced_pick_rejected_entirely(self):
        self.vote_monaco(self.ada, 'AAA', ('BBB', 'CCC', 'DDD'))
        services.replace_entry(self.ada, self.e(self.monaco_pole, 'AAA'), {'driver': self.free.pk})
        # Il podio Monaco ha ancora AAA attivo: la sostituzione vale solo per la qualifica.
        self.assertTrue(self.e(self.monaco_race, 'AAA').active)
        with self.assertRaises(ValidationError):
            self.vote_monaco(self.ada, 'AAA', ('EEE', 'CCC', 'DDD'))
        # Invio respinto: entrambe le versioni precedenti restano intatte.
        self.assertEqual(self.picks(self.ada, self.monaco_race)['P1'].driver.code, 'BBB')
        self.assertEqual(self.picks(self.ada, self.monaco_pole)['pole'].driver.code, 'AAA')


class SubstitutionBetweenQualifyingAndRace(A2Base):
    def test_only_race_session_changes(self):
        self.vote(self.ada, self.monza_pole, 'AAA')
        self.vote(self.ada, self.monza_race, 'AAA', 'BBB', 'CCC')
        self.vote(self.bruno, self.monza_race, 'BBB', 'CCC', 'DDD')
        self.close(self.monza_pole)
        self.publish(self.monza_pole, 'AAA')
        self.assertEqual(self.points(self.ada, self.monza_pole), 5)
        response = self.post_op(self.users['ada'], self.monza_race, 'sostituisci',
                                entry=self.e(self.monza_race, 'AAA').pk, driver=self.free.pk)
        self.assertEqual(response.status_code, 302)
        # La qualifica non cambia: AAA resta attivo e la pole vale ancora.
        self.assertTrue(self.e(self.monza_pole, 'AAA').active)
        self.assertEqual(self.points(self.ada, self.monza_pole), 5)
        self.assertFalse(self.e(self.monza_race, 'AAA').active)
        sub = self.e(self.monza_race, 'XXX')
        # Nuovi voti sul sostituito respinti; Ada può votare il sostituto.
        with self.assertRaises(ValidationError):
            self.vote(self.bruno, self.monza_race, 'AAA', 'CCC', 'DDD')
        self.assertEqual(self.picks(self.bruno, self.monza_race)['P1'].driver.code, 'BBB')
        self.close(self.monza_race)
        services.publish(self.ada, self.monza_race, {
            'P1': str(sub.pk), 'P2': str(self.e(self.monza_race, 'BBB').pk),
            'P3': str(self.e(self.monza_race, 'CCC').pk),
        })
        # Ada AAA/BBB/CCC contro XXX/BBB/CCC: P2 3 + P3 4 = 7. Totale 12.
        self.assertEqual(self.points(self.ada, self.monza_race), 7)
        self.assertEqual(self.total(self.ada, self.monza), 12)
        # Bruno BBB/CCC/DDD: nessuna posizione esatta.
        self.assertEqual(self.points(self.bruno, self.monza_race), 0)


class CancelledSessions(A2Base):
    def setup_perfect_weekend(self, pole_session, race_session):
        if pole_session.window_id == race_session.window_id:
            self.vote_monaco(self.ada, 'AAA', ('BBB', 'CCC', 'DDD'))
            self.vote_monaco(self.bruno, 'BBB', ('BBB', 'CCC', 'EEE'))
            self.close(pole_session)
        else:
            self.vote(self.ada, pole_session, 'AAA')
            self.vote(self.bruno, pole_session, 'BBB')
            self.vote(self.ada, race_session, 'BBB', 'CCC', 'DDD')
            self.vote(self.bruno, race_session, 'BBB', 'CCC', 'EEE')
            self.close(pole_session)
            self.close(race_session)
        self.publish(pole_session, 'AAA')
        self.publish(race_session, 'BBB', 'CCC', 'DDD')
        # Esiti di partenza: Ada 5 + 20 = 25; Bruno 0 + 5 = 5.
        self.assertEqual(self.total(self.ada, pole_session.weekend), 25)
        self.assertEqual(self.total(self.bruno, pole_session.weekend), 5)

    def test_qualifying_without_valid_q3(self):
        self.setup_perfect_weekend(self.monza_pole, self.monza_race)
        response = self.post_op(self.users['ada'], self.monza_pole, 'annulla')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Session.objects.get(pk=self.monza_pole.pk).cancelled)
        # Nessun punto pole, nessun combinato, podio valutato normalmente.
        self.assertIsNone(self.points(self.ada, self.monza_pole))
        self.assertEqual(self.points(self.ada, self.monza_race), 15)
        self.assertEqual(self.total(self.ada, self.monza), 15)
        self.assertEqual(self.points(self.bruno, self.monza_race), 5)
        # Pubblicare su una sessione annullata è respinto.
        with self.assertRaises(ValidationError):
            self.publish(self.monza_pole, 'AAA')
        # Una rettifica del podio dopo l'annullamento resta senza combinato.
        self.publish(self.monza_race, 'BBB', 'CCC', 'EEE')
        self.assertEqual(self.total(self.ada, self.monza), 5)
        self.assertEqual(self.total(self.bruno, self.monza), 15)
        self.publish(self.monza_race, 'BBB', 'CCC', 'DDD')
        self.assertEqual(self.total(self.ada, self.monza), 15)

    def test_race_cancelled_keeps_only_pole(self):
        self.setup_perfect_weekend(self.monza_pole, self.monza_race)
        self.cancel(self.monza_race)
        self.assertEqual(self.points(self.ada, self.monza_pole), 5)
        self.assertIsNone(self.points(self.ada, self.monza_race))
        self.assertEqual(self.total(self.ada, self.monza), 5)
        self.assertEqual(self.total(self.bruno, self.monza), 0)

    def test_cancel_before_any_result(self):
        self.vote(self.ada, self.monza_pole, 'AAA')
        self.close(self.monza_pole)
        self.cancel(self.monza_pole)
        self.assertEqual(SessionScore.objects.count(), 0)

    def test_idempotent_and_restore(self):
        self.setup_perfect_weekend(self.monza_pole, self.monza_race)
        # Stessa rettifica ripetuta: totali invariati, una sola versione ufficiale.
        for _ in range(2):
            self.publish(self.monza_race, 'BBB', 'CCC', 'EEE')
            self.assertEqual(self.total(self.ada, self.monza), 10)  # 5 + P1 2 + P2 3
            self.assertEqual(self.total(self.bruno, self.monza), 15)
        self.assertEqual(ResultVersion.objects.filter(
            session=self.monza_race, official=True).count(), 1)
        self.publish(self.monza_race, 'BBB', 'CCC', 'DDD')
        # Annullamento ripetuto (servizio e vista).
        self.cancel(self.monza_pole)
        self.cancel(self.monza_pole)
        response = self.post_op(self.users['ada'], self.monza_pole, 'annulla')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.total(self.ada, self.monza), 15)
        self.assertEqual(self.total(self.bruno, self.monza), 5)
        # Ripristino: la pole resta in attesa finché non viene ripubblicata.
        response = self.post_op(self.users['ada'], self.monza_pole, 'ripristina')
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Session.objects.get(pk=self.monza_pole.pk).cancelled)
        self.assertIsNone(self.points(self.ada, self.monza_pole))
        self.assertEqual(self.total(self.ada, self.monza), 15)
        self.cancel(self.monza_pole, cancelled=False)  # ripristino ripetuto
        self.publish(self.monza_pole, 'AAA')
        self.assertEqual(self.total(self.ada, self.monza), 25)
        self.assertEqual(self.total(self.bruno, self.monza), 5)
        self.publish(self.monza_pole, 'AAA')
        self.assertEqual(self.total(self.ada, self.monza), 25)
        # Rettifica di qualifica indipendente: la pole passa a BBB.
        self.publish(self.monza_pole, 'BBB')
        self.assertEqual(self.total(self.ada, self.monza), 15)
        self.assertEqual(self.points(self.bruno, self.monza_pole), 5)
        self.assertEqual(self.total(self.bruno, self.monza), 10)

    def test_monaco_race_cancelled(self):
        self.setup_perfect_weekend(self.monaco_pole, self.monaco_race)
        self.cancel(self.monaco_race)
        self.assertEqual(self.total(self.ada, self.monaco), 5)
        self.assertEqual(self.total(self.bruno, self.monaco), 0)
        self.assertFalse(Session.objects.get(pk=self.monaco_pole.pk).cancelled)
        self.cancel(self.monaco_race, cancelled=False)
        self.publish(self.monaco_race, 'BBB', 'CCC', 'DDD')
        self.assertEqual(self.total(self.ada, self.monaco), 25)

    def test_monaco_qualifying_cancelled(self):
        self.setup_perfect_weekend(self.monaco_pole, self.monaco_race)
        self.cancel(self.monaco_pole)
        self.assertEqual(self.total(self.ada, self.monaco), 15)
        self.assertEqual(self.total(self.bruno, self.monaco), 5)
        # Monza non è toccata.
        self.assertEqual(SessionScore.objects.filter(
            prediction__session__weekend=self.monza).count(), 0)

    def test_cancelled_session_page_and_ranking(self):
        self.setup_perfect_weekend(self.monza_pole, self.monza_race)
        self.cancel(self.monza_race)
        self.client.force_login(self.users['bruno'])
        page = self.client.get(reverse('weekend', args=[self.monza.pk])).content.decode()
        self.assertIn('Sessione annullata', page)
        ranking = {row['name']: row['total'] for row in report(self.bruno, self.season)['ranking']}
        self.assertEqual(ranking['ada'], 5)
        self.assertEqual(ranking['bruno'], 0)


class ManagerOnly(A2Base):
    def test_non_manager_cannot_cancel_restore_or_replace(self):
        self.vote(self.ada, self.monza_pole, 'AAA')
        self.close(self.monza_pole)
        self.publish(self.monza_pole, 'AAA')
        entry = self.e(self.monza_race, 'AAA')
        for user in (self.users['bruno'], self.outsider):
            for op in ('annulla', 'sostituisci'):
                session = self.monza_pole if op == 'annulla' else self.monza_race
                response = self.post_op(user, session, op, entry=entry.pk, driver=self.free.pk)
                self.assertEqual(response.status_code, 403, (user.username, op))
        self.assertFalse(Session.objects.get(pk=self.monza_pole.pk).cancelled)
        entry.refresh_from_db()
        self.assertTrue(entry.active)
        self.assertEqual(self.total(self.ada, self.monza), 5)
        with self.assertRaises(PermissionDenied):
            services.cancel_session(self.bruno, self.monza_pole)
        with self.assertRaises(PermissionDenied):
            services.replace_entry(self.bruno, entry, {'driver': self.free.pk})
        # Ripristino riservato al gestore.
        self.cancel(self.monza_pole)
        response = self.post_op(self.users['bruno'], self.monza_pole, 'ripristina')
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Session.objects.get(pk=self.monza_pole.pk).cancelled)

    def test_unknown_operation_and_entry_of_other_session(self):
        response = self.post_op(self.users['ada'], self.monza_pole, 'cancella')
        self.assertEqual(response.status_code, 404)
        # Iscrizione della gara inviata sul percorso della qualifica.
        entry = self.e(self.monza_race, 'AAA')
        response = self.post_op(self.users['ada'], self.monza_pole, 'sostituisci',
                                entry=entry.pk, driver=self.free.pk)
        self.assertEqual(response.status_code, 404)
        entry.refresh_from_db()
        self.assertTrue(entry.active)


class SubstitutionEdgeCases(A2Base):
    def test_substitute_already_entered(self):
        entry = self.e(self.monza_race, 'AAA')
        with self.assertRaises(ValidationError):
            services.replace_entry(self.ada, entry, {'driver': self.drivers['BBB'].pk})
        response = self.post_op(self.users['ada'], self.monza_race, 'sostituisci',
                                entry=entry.pk, driver=self.drivers['BBB'].pk)
        self.assertEqual(response.status_code, 400)
        entry.refresh_from_db()
        self.assertTrue(entry.active)
        self.assertEqual(self.monza_race.entries.count(), 6)
        # Nuovo pilota con sigla già esistente: respinto, nessun pilota creato.
        with self.assertRaises(ValidationError):
            services.replace_entry(self.ada, entry, {'code': 'BBB', 'name': 'Omonimo'})
        with self.assertRaises(ValidationError):
            services.replace_entry(self.ada, entry, {'code': 'B1', 'name': 'Sigla errata'})
        with self.assertRaises(ValidationError):
            services.replace_entry(self.ada, entry, {'driver': 'abc'})
        self.assertEqual(Driver.objects.count(), 7)
        entry.refresh_from_db()
        self.assertTrue(entry.active)

    def test_replace_is_idempotent_and_not_reassignable(self):
        entry = self.e(self.monza_race, 'AAA')
        services.replace_entry(self.ada, entry, {'driver': self.free.pk})
        services.replace_entry(self.ada, entry, {'driver': self.free.pk})
        self.assertEqual(self.monza_race.entries.count(), 7)
        other = Driver.objects.create(code='YYY', name='Riserva Y')
        with self.assertRaises(ValidationError):
            services.replace_entry(self.ada, entry, {'driver': other.pk})
        # Catena: il sostituto può a sua volta essere sostituito.
        sub = self.e(self.monza_race, 'XXX')
        services.replace_entry(self.ada, sub, {'driver': other.pk})
        self.assertEqual(self.e(self.monza_race, 'YYY').replaces, sub)
        self.assertEqual(self.monza_race.entries.filter(status='active').count(), 6)

    def test_replace_after_publication(self):
        self.vote(self.ada, self.monza_race, 'BBB', 'CCC', 'DDD')
        self.close(self.monza_race)
        self.publish(self.monza_race, 'BBB', 'CCC', 'DDD')
        self.assertEqual(self.points(self.ada, self.monza_race), 15)
        # Pilota nel risultato ufficiale: prima va rettificato il risultato.
        with self.assertRaises(ValidationError):
            services.replace_entry(self.ada, self.e(self.monza_race, 'CCC'), {'driver': self.free.pk})
        self.assertTrue(self.e(self.monza_race, 'CCC').active)
        self.assertEqual(self.points(self.ada, self.monza_race), 15)
        # Pilota fuori dal podio: ammesso, punti invariati.
        services.replace_entry(self.ada, self.e(self.monza_race, 'EEE'), {'driver': self.free.pk})
        self.assertEqual(self.points(self.ada, self.monza_race), 15)
        # Rettifica che porta il sostituto sul podio: Ada perde P3 e il bonus.
        services.publish(self.ada, self.monza_race, {
            'P1': str(self.e(self.monza_race, 'BBB').pk), 'P2': str(self.e(self.monza_race, 'CCC').pk),
            'P3': str(self.e(self.monza_race, 'XXX').pk),
        })
        self.assertEqual(self.points(self.ada, self.monza_race), 5)
        # Ora DDD è fuori dal risultato ufficiale e può essere segnato non partecipante.
        services.replace_entry(self.ada, self.e(self.monza_race, 'DDD'), {})
        self.assertEqual(self.points(self.ada, self.monza_race), 5)

    def test_replace_on_cancelled_session_refused(self):
        self.close(self.monza_race)
        self.cancel(self.monza_race)
        with self.assertRaises(ValidationError):
            services.replace_entry(self.ada, self.e(self.monza_race, 'AAA'), {'driver': self.free.pk})
        self.assertTrue(self.e(self.monza_race, 'AAA').active)

    def test_replace_after_closure_before_result(self):
        # Il pilota non prende il via dopo la chiusura: il voto resta e vale zero.
        self.vote(self.ada, self.monza_race, 'BBB', 'CCC', 'DDD')
        self.close(self.monza_race)
        services.replace_entry(self.ada, self.e(self.monza_race, 'DDD'), {})
        self.publish(self.monza_race, 'BBB', 'CCC', 'EEE')
        self.assertEqual(self.points(self.ada, self.monza_race), 5)
        self.client.force_login(self.users['ada'])
        page = self.client.get(reverse('weekend', args=[self.monza.pk])).content.decode()
        self.assertIn('Il voto resta su di lui e non vale punti', page)


class TiedStandings(A2Base):
    def play(self, ada, bruno, carla):
        for member, (pole, podium) in zip((self.ada, self.bruno, self.carla), (ada, bruno, carla)):
            self.vote(member, self.monza_pole, pole)
            self.vote(member, self.monza_race, *podium)
        self.close(self.monza_pole)
        self.close(self.monza_race)
        self.publish(self.monza_pole, 'AAA')
        self.publish(self.monza_race, 'BBB', 'CCC', 'DDD')

    def ranks(self):
        return {row['name']: (row['rank'], row['total'])
                for row in report(self.carla, self.season)['ranking']}

    def test_two_leaders_share_first(self):
        exact = ('AAA', ('BBB', 'CCC', 'DDD'))
        self.play(exact, exact, ('BBB', ('EEE', 'CCC', 'FFF')))
        self.assertEqual(self.ranks(), {'ada': (1, 25), 'bruno': (1, 25), 'carla': (3, 3)})

    def test_tie_below_leader(self):
        self.play(('AAA', ('BBB', 'CCC', 'DDD')), ('AAA', ('EEE', 'FFF', 'BBB')),
                  ('AAA', ('FFF', 'EEE', 'BBB')))
        # Ada 25; Bruno 5 + 0; Carla 5 + 0: secondo gradino condiviso (1, 2, 2).
        self.assertEqual(self.ranks(), {'ada': (1, 25), 'bruno': (2, 5), 'carla': (2, 5)})
        self.publish(self.monza_race, 'EEE', 'FFF', 'DDD')
        # Rettifica. Ada 5 + P3 4 = 9; Bruno 5 + 2 + 3 = 10; Carla 5.
        self.assertEqual(self.ranks(), {'ada': (2, 9), 'bruno': (1, 10), 'carla': (3, 5)})

    def test_tie_created_by_cancellation(self):
        # Ada 5 + P1 2 = 7, Bruno 0 + 15 = 15, Carla 5 + P1 2 = 7.
        # Con la pole annullata Ada e Carla scendono a 2, ancora pari.
        self.play(('AAA', ('BBB', 'EEE', 'FFF')), ('BBB', ('BBB', 'CCC', 'DDD')),
                  ('AAA', ('BBB', 'FFF', 'EEE')))
        self.assertEqual(self.ranks(), {'ada': (2, 7), 'bruno': (1, 15), 'carla': (2, 7)})
        self.cancel(self.monza_pole)
        self.assertEqual(self.ranks(), {'ada': (2, 2), 'bruno': (1, 15), 'carla': (2, 2)})


class CancelBeforeClosure(A2Base):
    """Regola «Annullamento prima della chiusura»."""

    def vote_post(self, user, session, **slots):
        self.client.force_login(user)
        data = {slot: str(self.e(s, code).pk) for slot, (s, code) in slots.items()}
        return self.client.post(reverse('vote', args=[session.window_id]), data)

    def revisions(self, member, session):
        return Revision.objects.filter(prediction__member=member, prediction__session=session).count()

    def test_open_session_cancel_blocks_only_that_session(self):
        self.vote(self.ada, self.monza_race, 'BBB', 'CCC', 'DDD')
        response = self.post_op(self.users['ada'], self.monza_race, 'annulla')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Session.objects.get(pk=self.monza_race.pk).cancelled)
        # Nuovi voti e modifiche respinti, anche via POST diretto.
        r = self.monza_race
        response = self.vote_post(self.users['bruno'], r, P1=(r, 'BBB'), P2=(r, 'CCC'), P3=(r, 'DDD'))
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Prediction.objects.filter(member=self.bruno, session=r).exists())
        response = self.vote_post(self.users['ada'], r, P1=(r, 'EEE'), P2=(r, 'CCC'), P3=(r, 'DDD'))
        self.assertEqual(response.status_code, 400)
        with self.assertRaises(ValidationError):
            self.vote(self.ada, r, 'EEE', 'CCC', 'DDD')
        self.assertEqual(self.picks(self.ada, r)['P1'].driver.code, 'BBB')
        self.assertEqual(self.revisions(self.ada, r), 1)
        # Le altre sessioni del weekend (e gli altri weekend) non cambiano.
        p = self.monza_pole
        self.assertEqual(self.vote_post(self.users['bruno'], p, pole=(p, 'BBB')).status_code, 302)
        self.vote_monaco(self.bruno, 'AAA', ('BBB', 'CCC', 'DDD'))
        self.assertFalse(Session.objects.get(pk=p.pk).cancelled)
        # Alla scadenza: la pole si valuta, la gara annullata no.
        self.close(p)
        self.close(r)
        with self.assertRaises(ValidationError):
            self.publish(r, 'BBB', 'CCC', 'DDD')
        self.publish(p, 'BBB')
        self.assertEqual(self.total(self.bruno, self.monza), 5)
        self.assertIsNone(self.points(self.ada, r))

    def test_cancel_before_window_opens(self):
        now = timezone.now()
        later = Weekend.objects.create(season=self.season, round_no=3, name='Spa', circuit='S')
        window = VotingWindow.objects.create(
            opens_at=now + timedelta(days=1), closes_at=now + timedelta(days=2),
        )
        race = self.make_session(later, 'race', window)
        pole = self.make_session(later, 'pole', self.window(now))
        self.cancel(race)
        self.assertTrue(Session.objects.get(pk=race.pk).cancelled)
        # La finestra si apre: la gara annullata resta bloccata, la pole no.
        VotingWindow.objects.filter(pk=window.pk).update(opens_at=now - timedelta(hours=1))
        with self.assertRaises(ValidationError):
            self.vote(self.ada, race, 'BBB', 'CCC', 'DDD')
        self.assertFalse(Prediction.objects.filter(session=race).exists())
        self.vote(self.ada, pole, 'AAA')
        self.assertEqual(self.picks(self.ada, pole)['pole'].driver.code, 'AAA')

    def test_monaco_podium_cancelled_pole_still_votable(self):
        self.vote_monaco(self.ada, 'AAA', ('BBB', 'CCC', 'DDD'))
        self.cancel(self.monaco_race)
        # Invio congiunto con la sola pole: salva la pole, il podio resta com'era.
        p = self.monaco_pole
        response = self.vote_post(self.users['ada'], p, pole=(p, 'EEE'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.picks(self.ada, p)['pole'].driver.code, 'EEE')
        self.assertEqual(self.picks(self.ada, self.monaco_race)['P1'].driver.code, 'BBB')
        self.assertEqual(self.revisions(self.ada, self.monaco_race), 1)
        # Un nuovo giocatore vota la sola pole.
        response = self.vote_post(self.users['bruno'], p, pole=(p, 'AAA'))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Prediction.objects.filter(member=self.bruno, session=self.monaco_race).exists())
        # Invio con anche il podio compilato: il podio annullato non cambia mai.
        r = self.monaco_race
        response = self.vote_post(self.users['ada'], p, pole=(p, 'FFF'),
                                  P1=(r, 'EEE'), P2=(r, 'CCC'), P3=(r, 'DDD'))
        # Osservato: invio respinto per intero (400), pole invariata. Il regolamento
        # non dice se salvare la sola pole o respingere: questione aperta.
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.picks(self.ada, p)['pole'].driver.code, 'EEE')
        self.assertEqual(self.picks(self.ada, r)['P1'].driver.code, 'BBB')
        self.assertEqual(self.revisions(self.ada, r), 1)
        self.assertFalse(Prediction.objects.filter(member=self.bruno, session=r).exists())
        # Alla scadenza (Q1) contano solo le pole.
        self.close(p)
        self.publish(p, 'AAA')
        self.assertEqual(self.total(self.bruno, self.monaco), 5)
        self.assertEqual(self.total(self.ada, self.monaco), 0)  # pole EEE
        self.assertIsNone(self.points(self.ada, r))

    def test_monaco_pole_cancelled_podium_still_votable(self):
        self.cancel(self.monaco_pole)
        r = self.monaco_race
        response = self.vote_post(self.users['ada'], r, P1=(r, 'BBB'), P2=(r, 'CCC'), P3=(r, 'DDD'))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Prediction.objects.filter(session=self.monaco_pole).exists())
        self.close(r)
        self.publish(r, 'BBB', 'CCC', 'DDD')
        # Podio esatto senza pole: 15, niente combinato.
        self.assertEqual(self.total(self.ada, self.monaco), 15)

    def test_cancel_does_not_reveal_votes_before_deadline(self):
        self.vote(self.ada, self.monza_race, 'BBB', 'CCC', 'DDD')
        self.vote(self.ada, self.monza_pole, 'AAA')
        self.vote(self.bruno, self.monza_race, 'EEE', 'FFF', 'AAA')
        self.cancel(self.monza_race)
        for name in ('bruno', 'ada'):  # nemmeno il gestore vede le scelte altrui
            self.client.force_login(self.users[name])
            response = self.client.get(reverse('weekend', args=[self.monza.pk]))
            self.assertEqual(response.status_code, 200)
            for group in response.context['windows']:
                self.assertFalse(group['is_closed'])
                for item in group['sessions']:
                    self.assertEqual(item['revealed'], [], name)
        data = report(self.bruno, self.season)
        self.assertFalse([p for p in data['pairs'] if p['name'] == 'ada'])
        for block in data['breakdown']:
            for row in block['rows']:
                if row['name'] == 'ada':
                    self.assertEqual(row['total'], 0)
        # Dopo la scadenza prevista i voti si vedono, ma senza punti.
        self.close(self.monza_race)
        self.client.force_login(self.users['bruno'])
        response = self.client.get(reverse('weekend', args=[self.monza.pk]))
        race = next(i for g in response.context['windows'] for i in g['sessions']
                    if i['session'].pk == self.monza_race.pk)
        ada_row = next(row for row in race['revealed'] if row['name'] == 'ada')
        self.assertEqual([e.driver.code for e in ada_row['picks']], ['BBB', 'CCC', 'DDD'])
        self.assertIsNone(ada_row['score'])

    def test_restore_before_deadline_reopens_voting(self):
        self.vote(self.ada, self.monza_race, 'BBB', 'CCC', 'DDD')
        self.vote(self.bruno, self.monza_race, 'BBB', 'CCC', 'DDD')
        self.cancel(self.monza_race)
        with self.assertRaises(ValidationError):
            self.vote(self.ada, self.monza_race, 'EEE', 'CCC', 'DDD')
        response = self.post_op(self.users['ada'], self.monza_race, 'ripristina')
        self.assertEqual(response.status_code, 302)
        self.vote(self.ada, self.monza_race, 'EEE', 'CCC', 'DDD')
        self.close(self.monza_race)
        self.publish(self.monza_race, 'BBB', 'CCC', 'DDD')
        # Ada: ultima versione EEE CCC DDD -> 3 + 4 = 7. Bruno: voto precedente all'annullamento, 15.
        self.assertEqual(self.points(self.ada, self.monza_race), 7)
        self.assertEqual(self.points(self.bruno, self.monza_race), 15)

    def test_non_manager_cannot_cancel_open_session(self):
        for user in (self.users['bruno'], self.outsider):
            self.assertEqual(self.post_op(user, self.monza_race, 'annulla').status_code, 403)
        self.assertFalse(Session.objects.get(pk=self.monza_race.pk).cancelled)
        with self.assertRaises(PermissionDenied):
            services.cancel_session(self.bruno, self.monza_race)


class UndoReplacement(A2Base):
    """Regola «Annulla sostituzione»."""

    def undo(self, user, session, entry):
        return self.post_op(user, session, 'annulla-sostituzione', entry=entry.pk)

    def test_undo_before_result_restores_driver(self):
        race = self.monza_race
        self.vote(self.ada, race, 'AAA', 'BBB', 'CCC')
        old = self.e(race, 'AAA')
        services.replace_entry(self.ada, old, {'driver': self.free.pk})
        self.assertEqual(self.undo(self.users['ada'], race, old).status_code, 302)
        old.refresh_from_db()
        self.assertTrue(old.active)
        self.assertFalse(race.entries.filter(driver=self.free).exists())
        self.assertEqual(race.entries.filter(status='active').count(), 6)
        # Il voto di Ada non è stato toccato e torna valido; nessun avviso.
        self.assertEqual(self.picks(self.ada, race)['P1'], old)
        self.client.force_login(self.users['ada'])
        page = self.client.get(reverse('weekend', args=[self.monza.pk])).content.decode()
        self.assertNotIn('non partecipa più', page)
        # Idempotente: servizio e vista.
        services.undo_replacement(self.ada, old)
        self.assertEqual(self.undo(self.users['ada'], race, old).status_code, 302)
        self.assertEqual(race.entries.count(), 6)
        # Il pilota originale è di nuovo votabile e può essere sostituito di nuovo.
        self.vote(self.bruno, race, 'AAA', 'BBB', 'CCC')
        self.close(race)
        self.publish(race, 'AAA', 'BBB', 'CCC')
        self.assertEqual(self.points(self.ada, race), 15)
        self.assertEqual(self.points(self.bruno, race), 15)

    def test_undo_withdrawal_after_closure_before_result(self):
        race = self.monza_race
        self.vote(self.ada, race, 'AAA', 'BBB', 'CCC')
        self.close(race)
        old = self.e(race, 'CCC')
        services.replace_entry(self.ada, old, {})
        services.undo_replacement(self.ada, old)
        self.assertTrue(self.e(race, 'CCC').active)
        self.publish(race, 'AAA', 'BBB', 'CCC')
        self.assertEqual(self.points(self.ada, race), 15)

    def test_undo_then_replace_again(self):
        race = self.monza_race
        old = self.e(race, 'AAA')
        services.replace_entry(self.ada, old, {'driver': self.free.pk})
        services.undo_replacement(self.ada, old)
        other = Driver.objects.create(code='YYY', name='Riserva Y')
        services.replace_entry(self.ada, self.e(race, 'AAA'), {'driver': other.pk})
        self.assertEqual(self.e(race, 'YYY').replaces, old)
        self.assertFalse(race.entries.filter(driver=self.free).exists())

    def test_undo_refused_after_official_result(self):
        race = self.monza_race
        old = self.e(race, 'EEE')
        services.replace_entry(self.ada, old, {'driver': self.free.pk})
        self.vote(self.ada, race, 'AAA', 'BBB', 'CCC')
        self.close(race)
        self.publish(race, 'AAA', 'BBB', 'CCC')
        self.assertEqual(self.undo(self.users['ada'], race, old).status_code, 400)
        with self.assertRaises(ValidationError):
            services.undo_replacement(self.ada, old)
        old.refresh_from_db()
        self.assertEqual(old.status, SessionEntry.REPLACED)
        self.assertTrue(self.e(race, 'XXX').active)
        self.assertEqual(self.points(self.ada, race), 15)

    def test_undo_refused_if_substitute_voted(self):
        race = self.monza_race
        old = self.e(race, 'AAA')
        services.replace_entry(self.ada, old, {'driver': self.free.pk})
        sub = self.e(race, 'XXX')
        services.vote(self.bruno, race.window, {
            'P1': str(sub.pk), 'P2': str(self.e(race, 'BBB').pk), 'P3': str(self.e(race, 'CCC').pk),
        })
        self.assertEqual(self.undo(self.users['ada'], race, old).status_code, 400)
        old.refresh_from_db()
        self.assertEqual(old.status, SessionEntry.REPLACED)
        self.assertEqual(self.picks(self.bruno, race)['P1'], sub)

    def test_undo_refused_if_substitute_voted_in_superseded_revision(self):
        race = self.monza_race
        old = self.e(race, 'AAA')
        services.replace_entry(self.ada, old, {'driver': self.free.pk})
        sub = self.e(race, 'XXX')
        services.vote(self.bruno, race.window, {
            'P1': str(sub.pk), 'P2': str(self.e(race, 'BBB').pk), 'P3': str(self.e(race, 'CCC').pk),
        })
        self.vote(self.bruno, race, 'DDD', 'BBB', 'CCC')  # il voto sul sostituto è superato
        self.assertNotIn(sub, self.picks(self.bruno, race).values())
        with self.assertRaises(ValidationError):
            services.undo_replacement(self.ada, old)
        old.refresh_from_db()
        self.assertEqual(old.status, SessionEntry.REPLACED)
        self.assertTrue(SessionEntry.objects.filter(pk=sub.pk).exists())
        # Nessun voto perso: entrambe le versioni restano.
        self.assertEqual(Revision.objects.filter(prediction__member=self.bruno).count(), 2)
        self.assertTrue(Pick.objects.filter(entry=sub).exists())

    def test_undo_manager_only(self):
        race = self.monza_race
        old = self.e(race, 'AAA')
        services.replace_entry(self.ada, old, {'driver': self.free.pk})
        for user in (self.users['bruno'], self.outsider):
            self.assertEqual(self.undo(user, race, old).status_code, 403)
        with self.assertRaises(PermissionDenied):
            services.undo_replacement(self.bruno, old)
        old.refresh_from_db()
        self.assertEqual(old.status, SessionEntry.REPLACED)
        self.assertTrue(race.entries.filter(driver=self.free).exists())

    def test_undo_edge_cases(self):
        race = self.monza_race
        old = self.e(race, 'AAA')
        services.replace_entry(self.ada, old, {'driver': self.free.pk})
        sub = self.e(race, 'XXX')
        # Indicare il sostituto invece del sostituito: respinto, nulla cambia.
        with self.assertRaises(ValidationError):
            services.undo_replacement(self.ada, sub)
        # Pilota mai sostituito: nessun effetto.
        services.undo_replacement(self.ada, self.e(race, 'BBB'))
        self.assertEqual(race.entries.count(), 7)
        # Iscrizione di un'altra sessione sul percorso sbagliato: 404.
        self.assertEqual(self.undo(self.users['ada'], self.monza_pole, old).status_code, 404)
        # Catena A -> X -> Y: si annulla prima l'ultima sostituzione.
        other = Driver.objects.create(code='YYY', name='Riserva Y')
        services.replace_entry(self.ada, sub, {'driver': other.pk})
        with self.assertRaises(ValidationError):
            services.undo_replacement(self.ada, old)
        services.undo_replacement(self.ada, sub)
        services.undo_replacement(self.ada, old)
        self.assertEqual(sorted(race.entries.values_list('driver__code', flat=True)), CODES)
        self.assertEqual(race.entries.filter(status='active').count(), 6)

    def test_undo_in_other_session_untouched(self):
        # La sostituzione in gara e il suo annullamento non toccano la qualifica.
        services.replace_entry(self.ada, self.e(self.monza_race, 'AAA'), {'driver': self.free.pk})
        services.replace_entry(self.ada, self.e(self.monza_pole, 'AAA'), {})
        services.undo_replacement(self.ada, self.e(self.monza_race, 'AAA'))
        self.assertTrue(self.e(self.monza_race, 'AAA').active)
        self.assertEqual(self.e(self.monza_pole, 'AAA').status, SessionEntry.WITHDRAWN)

    def test_undo_after_cancel_withdrew_result(self):
        # L'annullamento ritira il risultato ufficiale: dopo il ripristino, finché
        # non si ripubblica, la sessione non ha un risultato ufficiale.
        race = self.monza_race
        old = self.e(race, 'EEE')
        services.replace_entry(self.ada, old, {})
        self.close(race)
        self.publish(race, 'AAA', 'BBB', 'CCC')
        self.cancel(race)
        self.cancel(race, cancelled=False)
        services.undo_replacement(self.ada, old)
        self.assertTrue(self.e(race, 'EEE').active)
