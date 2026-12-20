from importlib import import_module
from io import StringIO

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase

from game.models import DEFAULT_TEAM_COLOR, Driver, SessionEntry, Team, surname_from
from game.roster_2026 import TEAMS

migration = import_module('game.migrations.0004_display_fields')


class SurnameTests(TestCase):
    def test_surname_rules(self):
        for fn in (surname_from, migration.surname):
            with self.subTest(fn=fn.__module__):
                self.assertEqual(fn('Charles Leclerc', 'LEC'), 'Leclerc')
                self.assertEqual(fn('Nyck de Vries', 'DEV'), 'de Vries')
                self.assertEqual(fn('Giedo van der Garde', 'VDG'), 'van der Garde')
                self.assertEqual(fn('Lucas di Grassi', 'DIG'), 'di Grassi')
                self.assertEqual(fn('Andrea Kimi Antonelli', 'ANT'), 'Antonelli')
                self.assertEqual(fn('Verstappen', 'VER'), 'Verstappen')
                # Una particella iniziale resta nome di battesimo, non cognome.
                self.assertEqual(fn('de Rossi', 'DER'), 'Rossi')
                self.assertEqual(fn('  ', 'XXX'), 'XXX')
                self.assertEqual(fn('', 'XXX'), 'XXX')

    def test_save_fills_short_name(self):
        self.assertEqual(Driver.objects.create(code='LEC', name='Charles Leclerc').short_name, 'Leclerc')
        self.assertEqual(Driver.objects.create(code='NNN', name='').short_name, 'NNN')
        kept = Driver.objects.create(code='ANT', name='Andrea Kimi Antonelli', short_name='Kimi')
        self.assertEqual(kept.short_name, 'Kimi')

    def test_empty_short_name_rejected_by_database(self):
        Driver.objects.create(code='AAA', name='Pilota A')
        with transaction.atomic(), self.assertRaises(IntegrityError):
            Driver.objects.filter(code='AAA').update(short_name='')


class ColorTests(TestCase):
    def test_team_color_default_and_validation(self):
        team = Team.objects.create(name='Scuderia')
        self.assertEqual(team.color, DEFAULT_TEAM_COLOR)
        team.color = '#e8002D'
        team.full_clean()
        for bad in ['E8002D', '#E8002', '#GGGGGG', 'red', '#E8002DD']:
            team.color = bad
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                team.full_clean()

    def test_entry_color(self):
        team = Team.objects.create(name='Ferrari', color='#E8002D')
        driver = Driver.objects.create(code='LEC', name='Charles Leclerc')
        self.assertEqual(SessionEntry(driver=driver, team=team).color, '#E8002D')
        self.assertEqual(SessionEntry(driver=driver, team=None).color, DEFAULT_TEAM_COLOR)

    def test_migration_color_table_is_valid(self):
        for name, color in migration.TEAM_COLORS.items():
            with self.subTest(name=name):
                Team(name=name, color=color).full_clean()


class DemoDisplayTests(TestCase):
    def test_demo_sets_short_names_and_colors(self):
        call_command('demo', stdout=StringIO())
        self.assertEqual(Driver.objects.get(code='ANT').short_name, 'Antonelli')
        self.assertEqual(Driver.objects.get(code='LEC').short_name, 'Leclerc')
        self.assertFalse(Driver.objects.filter(short_name='').exists())
        self.assertEqual(Team.objects.get(name='Ferrari').color, TEAMS['Ferrari'])
        self.assertEqual(Team.objects.count(), 11)
        self.assertEqual(Driver.objects.count(), 22)
        self.assertFalse(Team.objects.filter(color=DEFAULT_TEAM_COLOR).exists())
        for team in Team.objects.all():
            team.full_clean()
