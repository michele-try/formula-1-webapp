from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from game.models import Season, Session, SessionEntry, VotingWindow, Weekend
from game.services import enroll_managers


class Command(BaseCommand):
    help = 'Crea la stagione compile_test con cinque GP a chiusura manuale.'

    @transaction.atomic
    def handle(self, *args, **options):
        source = Session.objects.filter(weekend__season__year=2027, kind='race').order_by('weekend__round_no').first()
        if source is None:
            raise CommandError('Carica prima la griglia 2027.')
        roster = list(source.entries.filter(status=SessionEntry.ACTIVE))
        if len(roster) < 3:
            raise CommandError('La griglia 2027 deve contenere almeno tre piloti attivi.')
        season, _ = Season.objects.get_or_create(key='compile_test')
        if season.archived or season.year is not None:
            raise CommandError('Stagione compile_test incompatibile.')
        Season.objects.select_for_update().get(pk=season.pk)
        enroll_managers(season)
        created = 0
        for round_no in range(1, 6):
            weekend, new = Weekend.objects.get_or_create(
                season=season, round_no=round_no,
                defaults={'name': f'Compile GP {round_no}', 'circuit': f'Circuito test {round_no}'},
            )
            if not new:
                if set(weekend.sessions.values_list('kind', flat=True)) != {'pole', 'race'}:
                    raise CommandError(f'GP {round_no} incompleto.')
                continue
            for kind in ('pole', 'race'):
                window = VotingWindow.objects.create(opens_at=timezone.now())
                session = Session.objects.create(weekend=weekend, kind=kind, window=window)
                SessionEntry.objects.bulk_create([
                    SessionEntry(session=session, driver_id=entry.driver_id,
                                 team_id=entry.team_id, number=entry.number)
                    for entry in roster
                ])
            created += 1
        self.stdout.write(f'Stagione compile_test pronta: {created} GP nuovi, {len(roster)} piloti.')
