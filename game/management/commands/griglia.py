from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from game.grid import GridError, add_qualifying, find_race, jolpica_races, store
from game.models import Season, Session, Weekend


class Command(BaseCommand):
    help = ('Carica da Jolpica le griglie di partenza delle gare disputate, anche nelle stagioni '
            'archiviate. Si può rilanciare: sostituisce solo le griglie cambiate.')

    def add_arguments(self, parser):
        parser.add_argument('--anno', type=int, nargs='+', required=True, help='Una o più stagioni, per esempio 2025 2026.')
        parser.add_argument('--dry-run', action='store_true', help='Verifica completa senza salvare.')

    def handle(self, *args, anno, dry_run, **kwargs):
        years = sorted(set(anno))
        seasons = {season.year: season for season in Season.objects.filter(year__in=years)}
        absent = [str(year) for year in years if year not in seasons]
        if absent:
            raise CommandError(f"Stagioni assenti: {', '.join(absent)}. Nessun dato scritto.")
        self.stdout.write(f"Database: {Path(str(connection.settings_dict['NAME'])).name}")
        failed = []
        for year in years:
            failed += self.load(seasons[year], dry_run)
        if dry_run:
            self.stdout.write('Simulazione: nessun dato scritto.')
        if failed:
            raise CommandError(f"Non caricati: {', '.join(failed)}.")

    def load(self, season, dry_run):
        out = self.stdout.write
        try:
            races = jolpica_races(season.year)
            add_qualifying(season.year, races)
        except GridError as error:
            out(f"{season.year}: {' '.join(error.messages)}")
            return [str(season.year)]
        failed, matched, counts = [], [], {'nuova': 0, 'aggiornata': 0, 'invariata': 0, 'saltata': 0}
        sessions = Session.objects.filter(
            weekend__season=season, kind='race',
        ).select_related('weekend').order_by('weekend__round_no')
        for session in sessions:
            weekend = session.weekend
            label = f'{season.year} {weekend.round_no:02d} {weekend.name}'
            race, reason = None, None
            try:
                if weekend.event_date is None:
                    reason = 'GP senza data'
                else:
                    race = find_race([(race.day, race) for race in races], weekend.event_date)
                    if race is None:
                        reason = f'nessuna gara di Jolpica intorno al {weekend.event_date}'
                    else:
                        matched.append(id(race))
                if session.cancelled:
                    reason = 'gara annullata nel database'
                if reason:
                    counts['saltata'] += 1
                    out(f'{label}: saltata, {reason}.')
                    continue
                with transaction.atomic():
                    # Stesso blocco delle altre operazioni sul weekend: la griglia può cambiare i punti.
                    Weekend.objects.select_for_update().get(pk=weekend.pk)
                    session = Session.objects.select_for_update().get(pk=session.pk)
                    before = session.grid_positions.exists()
                    saved = store(session, race.places, race.qualifying)
                    if dry_run:
                        transaction.set_rollback(True)
            except GridError as error:
                failed.append(label)
                out(f"{label}: NON CARICATA. {' '.join(error.messages)}")
                continue
            state = 'invariata' if not saved.changed else 'aggiornata' if before else 'nuova'
            counts[state] += 1
            missing = f" Senza posizione: {', '.join(saved.missing)}." if saved.missing else ''
            out(f'{label}: {state}, {saved.count} posizioni.{missing}')
        for race in races:
            if id(race) not in matched:
                out(f'{season.year}: gara di Jolpica senza GP corrispondente: {race.day} {race.name}.')
        out(f'{season.year}: ' + ', '.join(f'{name} {count}' for name, count in counts.items())
            + f', non caricata {len(failed)}.')
        return failed
