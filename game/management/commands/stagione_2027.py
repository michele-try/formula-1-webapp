from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from game import roster_2027
from game.models import Driver, Season, Session, SessionEntry, Team, VotingWindow, Weekend
from game.services import enroll_managers


class Command(BaseCommand):
    help = 'Importa calendario e griglia ufficiali 2027, senza sovrascrivere i GP esistenti.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Verifica l’importazione senza salvare i dati.')

    @transaction.atomic
    def handle(self, *args, **options):
        season, _ = Season.objects.get_or_create(year=2027, defaults={'scoring_rules': '2027'})
        if season.archived:
            raise CommandError('La stagione 2027 è archiviata.')
        # Serializza importazioni concorrenti della stessa stagione anche su PostgreSQL.
        Season.objects.select_for_update().get(pk=season.pk)
        enroll_managers(season)
        teams = {
            name: Team.objects.get_or_create(name=name, defaults={'color': color})[0]
            for name, color in roster_2027.TEAMS.items()
        }
        roster = []
        for code, team in roster_2027.GRID.items():
            name, short_name, number = roster_2027.DRIVERS[code]
            driver, _ = Driver.objects.get_or_create(code=code, defaults={'name': name, 'short_name': short_name})
            roster.append((driver, teams[team], number))

        created = 0
        for number, name, circuit, day, opening, qualifying, race in roster_2027.weekends():
            weekend, new = Weekend.objects.get_or_create(
                season=season, round_no=number,
                defaults={'name': name, 'circuit': circuit, 'event_date': day},
            )
            if not new:
                if weekend.event_date != day or weekend.circuit != circuit:
                    raise CommandError(f'GP {number} esistente con data o circuito diverso. Importazione annullata.')
                if set(weekend.sessions.values_list('kind', flat=True)) != {'pole', 'race'}:
                    raise CommandError(f'GP {number} incompleto. Importazione annullata.')
                # Mantiene finestre già rettificate, partecipanti, voti e risultati.
                continue
            pole_window = VotingWindow.objects.create(opens_at=opening, closes_at=qualifying)
            race_window = pole_window if name == 'Monaco' else VotingWindow.objects.create(
                opens_at=opening, closes_at=race,
            )
            for kind, window in [('pole', pole_window), ('race', race_window)]:
                session = Session.objects.create(weekend=weekend, kind=kind, window=window)
                SessionEntry.objects.bulk_create([
                    SessionEntry(session=session, driver=driver, team=team, number=number)
                    for driver, team, number in roster
                ])
            created += 1

        if options['dry_run']:
            transaction.set_rollback(True)
            self.stdout.write('Simulazione: dati lasciati invariati.')
        self.stdout.write(f'{created} GP nuovi, {len(roster_2027.SCHEDULE) - created} GP già presenti; '
                          f'{len(roster)} piloti nella griglia iniziale.')
        self.stdout.write('Verificare le finestre prima del weekend, soprattutto il giro di formazione. '
                          'Colori provvisori 2026; apertura proposta giovedì alle 18:00 (Europe/Vienna).')
