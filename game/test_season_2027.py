from datetime import datetime, timezone
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from game.models import Driver, Season, Session, SessionEntry, Team, VotingWindow, Weekend


class Season2027Tests(TestCase):
    def run_import(self, **kwargs):
        call_command('stagione_2027', stdout=StringIO(), **kwargs)

    def test_calendar_and_grid(self):
        self.run_import()
        self.assertEqual(Weekend.objects.count(), 24)
        self.assertEqual(Session.objects.count(), 48)
        self.assertEqual(VotingWindow.objects.count(), 47)
        self.assertEqual(Driver.objects.count(), 22)
        self.assertEqual(Team.objects.count(), 11)
        self.assertEqual(SessionEntry.objects.count(), 48 * 22)
        opener = Weekend.objects.get(round_no=1)
        self.assertEqual(opener.sessions.get(kind='pole').window.deadline,
                         datetime(2027, 3, 13, 16, tzinfo=timezone.utc))
        self.assertEqual(opener.sessions.get(kind='race').window.deadline,
                         datetime(2027, 3, 14, 15, tzinfo=timezone.utc))
        monaco = Weekend.objects.get(name='Monaco')
        self.assertEqual(monaco.sessions.get(kind='pole').window_id,
                         monaco.sessions.get(kind='race').window_id)
        self.assertEqual(monaco.sessions.get(kind='race').window.deadline,
                         datetime(2027, 6, 5, 14, tzinfo=timezone.utc))
        vegas = Weekend.objects.get(name='Las Vegas')
        self.assertEqual(vegas.sessions.get(kind='race').window.deadline,
                         datetime(2027, 11, 21, 4, tzinfo=timezone.utc))
        self.assertEqual(set(opener.sessions.get(kind='pole').entries.filter(
            driver__code__in=['CAM', 'NOR']).values_list('driver__code', 'number')),
            {('CAM', 50), ('NOR', 4)})
        self.assertFalse(Driver.objects.filter(code='OCO').exists())

    def test_dry_run_does_not_save(self):
        self.run_import(dry_run=True)
        self.assertFalse(Season.objects.exists())
        self.assertFalse(Driver.objects.exists())

    def test_rerun_preserves_manual_changes(self):
        self.run_import()
        driver = Driver.objects.get(code='CAM')
        driver.short_name = 'Camara'
        driver.save()
        team = Team.objects.get(name='Ferrari')
        team.color = '#123456'
        team.save()
        entry = SessionEntry.objects.filter(driver=driver).first()
        entry.status = SessionEntry.WITHDRAWN
        entry.save()
        self.run_import()
        driver.refresh_from_db()
        team.refresh_from_db()
        entry.refresh_from_db()
        self.assertEqual(driver.short_name, 'Camara')
        self.assertEqual(team.color, '#123456')
        self.assertEqual(entry.status, SessionEntry.WITHDRAWN)
        self.assertEqual(SessionEntry.objects.count(), 48 * 22)
        self.assertEqual(VotingWindow.objects.count(), 47)

    def test_conflicting_weekend_rolls_everything_back(self):
        season = Season.objects.create(year=2027)
        Weekend.objects.create(season=season, round_no=5, name='Demo', circuit='Demo')
        with self.assertRaises(CommandError):
            self.run_import()
        self.assertEqual(Weekend.objects.count(), 1)
        self.assertFalse(Driver.objects.exists())
        self.assertFalse(VotingWindow.objects.exists())
