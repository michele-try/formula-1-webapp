from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from game import roster_2026
from game.models import (Driver, League, Membership, Season, SeasonMembership, Session, SessionEntry,
                         Team, VotingWindow, Weekend)


class Command(BaseCommand):
    help = 'Inizializza il campionato locale su un database vuoto.'

    @transaction.atomic
    def handle(self, *args, **kwargs):
        if League.objects.exists() or get_user_model().objects.exists() or Season.objects.exists():
            raise CommandError('Database già inizializzato. Dati lasciati invariati.')
        league = League.objects.create(name='Tra amici')
        for name, password in [('ada', 'monza25'), ('bruno', 'monaco15')]:
            user = get_user_model().objects.create_user(name, password=password)
            if name == 'ada':
                league.owner = user
                league.save(update_fields=['owner'])
            Membership.objects.create(user=user, league=league, manager=name == 'ada')
        season = Season.objects.create(year=2027)
        SeasonMembership.objects.bulk_create([
            SeasonMembership(season=season, member=member) for member in Membership.objects.filter(league=league)
        ])
        # Griglia completa 2026 da OpenF1: 22 piloti, 11 squadre con i loro colori.
        teams = {name: Team.objects.create(name=name, color=color)
                 for name, color in roster_2026.TEAMS.items()}
        roster = []
        for code, team, number in roster_2026.lineup():
            name, short_name, _ = roster_2026.DRIVERS[code]
            driver = Driver.objects.create(code=code, name=name, short_name=short_name)
            roster.append((teams[team], number, driver))
        now = timezone.now().replace(second=0, microsecond=0)
        for i, (name, circuit) in enumerate([
            ('Monza', 'Autodromo Nazionale Monza'), ('Monaco', 'Circuit de Monaco')
        ]):
            weekend = Weekend.objects.create(season=season, round_no=i+1, name=name, circuit=circuit)
            for day, kind in enumerate(['pole', 'race']):
                if not (i == 1 and day == 1):
                    window = VotingWindow.objects.create(
                        opens_at=now - timedelta(hours=1),
                        closes_at=now + timedelta(days=2 + i*7 + day))
                session = Session.objects.create(weekend=weekend, kind=kind, window=window)
                for team, number, driver in roster:
                    SessionEntry.objects.create(session=session, team=team, number=number, driver=driver)
        self.stdout.write('Demo pronta. Due giocatori, due GP.')
