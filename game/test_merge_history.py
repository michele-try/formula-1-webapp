import json
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TransactionTestCase

from game import models as m
from game.services import recalculate


class MergeHistoryTests(TransactionTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = Path(temp.name) / 'source.sqlite3'
        self.mapping = Path(temp.name) / 'mapping.json'
        User = get_user_model()
        historic = m.League.objects.create(name='Storico')
        author = m.Membership.objects.create(user=User.objects.create_user('gestore-storico'), league=historic, manager=True)
        player = m.Membership.objects.create(user=User.objects.create_user('partecipante-storico'), league=historic)
        m.Membership.objects.create(user=User.objects.create_user('solo-storico', password='storico'), league=historic)
        season = m.Season.objects.create(year=2026)
        weekend = m.Weekend.objects.create(season=season, round_no=1, name='Monaco', circuit='Monaco')
        close = datetime(2026, 6, 1, tzinfo=timezone.utc)
        window = m.VotingWindow.objects.create(opens_at=close - timedelta(days=1), closes_at=close)
        pole = m.Session.objects.create(weekend=weekend, kind='pole', window=window)
        m.Session.objects.create(weekend=weekend, kind='race', window=window, cancelled=True)
        driver = m.Driver.objects.create(code='ABC', name='Nome Cognome')
        team = m.Team.objects.create(name='Squadra', color='#112233')
        entry = m.SessionEntry.objects.create(session=pole, driver=driver, team=team, number=1)
        prediction = m.Prediction.objects.create(session=pole, member=player)
        revision = m.Revision.objects.create(prediction=prediction, submitted_at=None, batch_id=uuid4())
        m.Pick.objects.create(revision=revision, entry=entry, slot='pole')
        version = m.ResultVersion.objects.create(session=pole, author=author)
        m.SessionResult.objects.create(version=version, entry=entry, slot='pole')
        recalculate(weekend)
        with closing(sqlite3.connect(self.source)) as source:
            connection.connection.backup(source)
            # Simula lo schema della copia storica prima della migrazione 0005.
            source.execute('ALTER TABLE game_membership DROP COLUMN historical_only')
            source.execute('ALTER TABLE game_season DROP COLUMN scoring_rules')
            source.commit()
        call_command('flush', interactive=False, verbosity=0)
        dest = m.League.objects.create(name='Partita')
        self.manager = m.Membership.objects.create(user=User.objects.create_user('gestore-reale'), league=dest, manager=True)
        self.player = m.Membership.objects.create(user=User.objects.create_user('nuovo-nome', password='reale'), league=dest)
        self.driver = m.Driver.objects.create(code='ABC', name='Nome Cognome', short_name='Corretto')
        self.team = m.Team.objects.create(name='Squadra', color='#abcdef')
        self.season = m.Season.objects.create(year=2027)
        self.weekend = m.Weekend.objects.create(season=self.season, round_no=1, name='Bahrain', circuit='Bahrain')
        self.mapping.write_text(json.dumps({'gestore-storico': 'gestore-reale',
                                           'partecipante-storico': 'nuovo-nome', 'solo-storico': 'solo-storico'}))

    def run_merge(self, **kwargs):
        return call_command('unisci_storico_2026', self.source, mappa=self.mapping, stdout=StringIO(), **kwargs)

    def test_merge_preserves_identity_and_2027(self):
        before = self.source.read_bytes()
        self.run_merge(crea_account=True)
        imported = m.Season.objects.get(year=2026)
        self.assertTrue(imported.archived)
        prediction = m.Prediction.objects.get(session__weekend__season=imported)
        self.assertEqual(prediction.member_id, self.player.pk)
        self.assertEqual(prediction.sessionscore.points, 5)
        self.assertEqual(m.ResultVersion.objects.get().author_id, self.manager.pk)
        self.assertEqual(m.Session.objects.filter(weekend__season=imported).first().window_id,
                         m.Session.objects.filter(weekend__season=imported).last().window_id)
        self.assertTrue(m.Weekend.objects.filter(pk=self.weekend.pk, season=self.season).exists())
        self.player.user.refresh_from_db()
        self.assertTrue(self.player.user.check_password('reale'))
        self.assertEqual(m.Driver.objects.get(pk=self.driver.pk).short_name, 'Corretto')
        self.assertEqual(m.Team.objects.get(pk=self.team.pk).color, '#abcdef')
        new = m.Membership.objects.get(user__username='solo-storico')
        self.assertTrue(new.historical_only and new.active and new.user.is_active)
        self.assertFalse(new.user.has_usable_password() or new.manager)
        self.assertEqual(self.source.read_bytes(), before)
        with self.assertRaises(CommandError):
            self.run_merge(crea_account=True)
        self.assertEqual(m.Prediction.objects.count(), 1)

    def test_dry_run_and_reject_missing_account(self):
        self.run_merge(crea_account=True, dry_run=True)
        self.assertFalse(m.Season.objects.filter(year=2026).exists())
        self.assertEqual(m.Membership.objects.count(), 2)
        with self.assertRaises(CommandError):
            self.run_merge()
        self.assertFalse(m.Season.objects.filter(year=2026).exists())

    def test_enable_new_players_preserves_password_but_excludes_historical_manager(self):
        self.mapping.write_text(json.dumps({
            'gestore-storico': 'autore-storico',
            'partecipante-storico': 'nuovo-nome',
            'solo-storico': 'solo-storico',
        }))
        self.run_merge(crea_account=True, abilita_storici=True)
        player = m.Membership.objects.get(user__username='solo-storico')
        self.assertFalse(player.historical_only or player.manager)
        self.assertTrue(player.user.check_password('storico'))
        author = m.Membership.objects.get(user__username='autore-storico')
        self.assertTrue(author.historical_only)
        self.assertFalse(author.manager or author.user.has_usable_password())
        self.player.user.refresh_from_db()
        self.assertTrue(self.player.user.check_password('reale'))

    def test_reject_score_disagreement(self):
        with closing(sqlite3.connect(self.source)) as source:
            source.execute('UPDATE game_sessionscore SET base=99')
            source.commit()
        with self.assertRaises(CommandError):
            self.run_merge(crea_account=True)
        self.assertFalse(m.Season.objects.filter(year=2026).exists())
        self.assertEqual(m.Membership.objects.count(), 2)

    def test_inventory_lists_names_without_writing(self):
        output = StringIO()
        call_command('unisci_storico_2026', self.source, inventario=True, stdout=output)
        self.assertIn('partecipante-storico', output.getvalue())
        self.assertIn('nuovo-nome', output.getvalue())
        self.assertNotIn('pbkdf2', output.getvalue())
        self.assertFalse(m.Season.objects.filter(year=2026).exists())
