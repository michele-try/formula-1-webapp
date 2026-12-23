"""Importa il foglio storico 2025 in un gruppo già esistente."""
from pathlib import Path
from uuid import uuid4

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from openpyxl import load_workbook

from game import models as m
from game.history_import import event_date, normalized
from game.roster_2026 import DRIVERS, TEAMS
from game.services import SLOTS, recalculate

# Formazioni ufficiali F1 2025, con i cambi di Suzuka e Imola.
# https://www.formula1.com/en/results/2025/drivers
# https://www.formula1.com/en/latest/article/all-the-2025-f1-driver-numbers-confirmed-in-full.MQatOGQ4HR0i8kg4lPkP4
GRID = {
    'Williams': ('ALB', 'SAI'), 'Aston Martin': ('ALO', 'STR'),
    'Mercedes': ('ANT', 'RUS'), 'Haas F1 Team': ('BEA', 'OCO'),
    'Kick Sauber': ('BOR', 'HUL'), 'Alpine': ('DOO', 'GAS'),
    'Racing Bulls': ('HAD', 'TSU'), 'Ferrari': ('HAM', 'LEC'),
    'Red Bull Racing': ('LAW', 'VER'), 'McLaren': ('NOR', 'PIA'),
}
DRIVER_INFO = {**DRIVERS, 'DOO': ('Jack Doohan', 'Doohan', 7),
               'BOR': ('Gabriel Bortoleto', 'Bortoleto', 5),
               'NOR': ('Lando Norris', 'Norris', 4),
               'VER': ('Max Verstappen', 'Verstappen', 1)}


def load_rows(path):
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        votes = list(book['Pronostici'].values)
        results = list(book['Risultati'].values)[2:]
        points = list(book['Punteggi'].values)
        parameters = dict((row[3], row[4]) for row in book['Piloti e parametri'].values
                          if len(row) >= 5 and row[3])
    finally:
        book.close()
    expected = {'POLEMAN': 5, '1°_classificato_GP': 4, '2°_classificato_GP': 2,
                '3°_classificato_GP': 1, 'TOT_GP': 7, 'Bonus_Podio': 3, 'Bonus_TUTTO': 5}
    if any(parameters.get(key) != value for key, value in expected.items()):
        raise CommandError('Parametri del punteggio diversi dal regolamento 2025.')
    columns = [i for i in range(2, len(votes[0]), 4) if votes[0][i]]
    names = [normalized(votes[0][i]) for i in columns]
    if (not names or len(set(names)) != len(names)
            or names != [normalized(name) for name in points[1][3:]]
            or len(results) != len(votes) - 2 or len(results) != len(points) - 2):
        raise CommandError('Intestazioni o numero di eventi incoerenti.')
    rows = []
    for number, (result, ballot, saved) in enumerate(zip(results, votes[2:], points[2:]), 1):
        if result[:2] != ballot[:2] or saved[:3] != (*result[:2], number):
            raise CommandError(f'GP {number}: intestazioni incongruenti.')
        actual = tuple(map(normalized, result[2:6]))
        if not all(actual) or len(set(actual[1:])) != 3:
            raise CommandError(f'GP {number}: risultato incompleto o duplicato.')
        rows.append((result[1][3:].strip(), event_date(result[0]).replace(year=2025), actual,
                     {name: tuple(map(normalized, ballot[i:i+4])) for name, i in zip(names, columns)},
                     dict(zip(names, saved[3:], strict=True))))
    return names, rows


def lineup(number):
    roster = {code: team for team, codes in GRID.items() for code in codes}
    if number >= 3:
        roster.update(LAW='Racing Bulls', TSU='Red Bull Racing')
    if number >= 7:
        del roster['DOO']
        roster['COL'] = 'Alpine'
    return roster


@transaction.atomic
def merge(names, rows, aliases):
    if m.Season.objects.filter(year=2025).exists():
        raise CommandError('La stagione 2025 esiste già.')
    league = m.League.objects.get()
    manager = m.Membership.objects.get(league=league, manager=True)
    members = {}
    for name in names:
        member = m.Membership.objects.filter(league=league, user__username__iexact=aliases.get(name, name),
                                             active=True, user__is_active=True).first()
        if member is None or member.manager or member.pk in {item.pk for item in members.values()}:
            raise CommandError('Associazione dei giocatori assente, duplicata o non valida.')
        members[name] = member
    season = m.Season.objects.create(year=2025, archived=True, scoring_rules='2025')
    m.SeasonMembership.objects.bulk_create([
        m.SeasonMembership(season=season, member=member) for member in members.values()
    ])
    codes = {short.casefold(): code for code, (_, short, _) in DRIVER_INFO.items()}
    drivers, teams = {}, {}
    for code in set().union(*(lineup(i) for i in range(1, len(rows)+1))):
        full, short, _ = DRIVER_INFO[code]
        drivers[code], _ = m.Driver.objects.get_or_create(code=code, defaults={'name': full, 'short_name': short})
    for name in GRID:
        teams[name], _ = m.Team.objects.get_or_create(name=name, defaults={'color': TEAMS.get(name, '#00e701')})
    predictions = picks = comparisons = 0
    for number, (name, day, actual, ballots, expected) in enumerate(rows, 1):
        weekend = m.Weekend.objects.create(season=season, round_no=number, name=name,
                                           circuit='Barcelona' if name == 'Spagna' else '', event_date=day)
        pole_window = m.VotingWindow.objects.create()
        race_window = pole_window if name.casefold() == 'monaco' else m.VotingWindow.objects.create()
        batches = {player: uuid4() for player in names}
        roster = lineup(number)
        for kind, window, start in [('pole', pole_window, 0), ('race', race_window, 1)]:
            slots = SLOTS[kind]
            session = m.Session.objects.create(weekend=weekend, kind=kind, window=window)
            entries = {code: m.SessionEntry.objects.create(session=session, driver=drivers[code],
                        team=teams[team], number=DRIVER_INFO[code][2]) for code, team in roster.items()}

            def entry(surname):
                code = codes.get(surname)
                if code not in entries:
                    raise CommandError(f'GP {number}: pilota sconosciuto o assente dalla formazione.')
                return entries[code]

            version = m.ResultVersion.objects.create(session=session, author=manager)
            m.SessionResult.objects.bulk_create([
                m.SessionResult(version=version, slot=slot, entry=entry(surname))
                for slot, surname in zip(slots, actual[start:start+len(slots)], strict=True)
            ])
            for player, ballot in ballots.items():
                values = ballot[start:start+len(slots)]
                if not any(values):
                    continue
                prediction = m.Prediction.objects.create(member=members[player], session=session)
                revision = m.Revision.objects.create(prediction=prediction, submitted_at=None,
                    batch_id=batches[player] if pole_window == race_window else uuid4(),
                    partial_confirmed=not all(values))
                seen = set()
                for slot, value in zip(slots, values, strict=True):
                    if value is not None:
                        m.Pick.objects.create(revision=revision, slot=slot, entry=entry(value),
                                              historical_duplicate=value in seen)
                        seen.add(value)
                        picks += 1
                predictions += 1
        recalculate(weekend)
        totals = {member.pk: 0 for member in members.values()}
        for score in m.SessionScore.objects.filter(prediction__session__weekend=weekend).select_related('prediction'):
            totals[score.prediction.member_id] += score.points
        for player, points in expected.items():
            if totals[members[player].pk] != points:
                raise CommandError(f'GP {number}: punteggio calcolato diverso dal foglio.')
            comparisons += 1
    return len(rows), predictions, picks, comparisons


class Command(BaseCommand):
    help = 'Unisce il 2025 al gruppo esistente, verificando ogni punteggio del foglio.'

    def add_arguments(self, parser):
        parser.add_argument('workbook', type=Path)
        parser.add_argument('--alias', action='append', default=[], metavar='FOGLIO=ACCOUNT')

    def handle(self, *args, workbook, alias, **options):
        try:
            aliases = dict(item.casefold().split('=', 1) for item in alias)
            names, rows = load_rows(workbook)
            if set(aliases) - set(names):
                raise CommandError('Alias per giocatori non presenti nel foglio.')
            weekends, predictions, picks, comparisons = merge(names, rows, aliases)
        except (OSError, KeyError, ValueError, m.League.DoesNotExist, m.League.MultipleObjectsReturned,
                m.Membership.DoesNotExist, m.Membership.MultipleObjectsReturned) as error:
            raise CommandError('Importazione non riuscita: verificare il workbook e il gruppo.') from error
        self.stdout.write(self.style.SUCCESS(
            f'2025 importato: {len(names)} giocatori, {weekends} GP, {predictions} pronostici, '
            f'{picks} scelte, {comparisons} punteggi verificati.'))
