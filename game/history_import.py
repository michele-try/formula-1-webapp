"""Importazione dello storico 2026 dal workbook del gruppo in un database dimostrativo.

Riprende la logica dell'importatore privato del proprietario (fogli «Pronostici»,
«Risultati», «Piloti e parametri», «Punteggi_UPD_Tabella»). Nessuna macro viene
eseguita: openpyxl legge solo i valori salvati. Griglia, squadre e orari delle
sessioni arrivano da `roster_2026` (OpenF1). Gli invii non hanno orario.

Il calendario storico segue il foglio: un GP o una sessione senza esito né voti è
annullato (non disputato), i weekend presenti solo in OpenF1 non si importano e
alla fine nessuna sessione resta in attesa di risultato.
"""
import re
import uuid
from datetime import datetime, time, timedelta, timezone as dt_timezone
from pathlib import Path

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone as django_timezone

from . import models as m
from . import roster_2026
from .analytics import report
from .services import SLOTS, recalculate

YEAR = 2026
LEAGUE = 'Tra amici'
MANAGER = ('ada', 'monza25')
SHEETS = ('Pronostici', 'Risultati', 'Piloti e parametri', 'Punteggi_UPD_Tabella')
MONTHS = 'gen feb mar apr mag giu lug ago set ott nov dic'.split()
# Apertura convenzionale delle finestre: l'orario reale di apertura non è noto.
OPENING = timedelta(days=2)


class HistoryImportError(Exception):
    """Workbook incoerente o verifica dei totali fallita."""


def normalized(value):
    return str(value).strip().casefold() if value not in (None, '') else None


def split_label(label):
    label = label.strip().removeprefix('GP ')
    if ' – ' in label:
        return tuple(v.strip() for v in label.split(' – ', 1))
    if label.endswith(' Circuit.'):
        return tuple(label.removesuffix('.').split(' ', 1))
    return label, ''


def event_date(text):
    found = re.search(r'(\d+)\s+([a-z]+)\s*$', str(text).strip().lower())
    if not found:
        raise HistoryImportError(f'Data evento non riconosciuta: {text!r}')
    day, month = found.groups()
    return datetime(YEAR, 1 + MONTHS.index(month[:3]), int(day)).date()


def read_workbook(path):
    """Legge i quattro fogli e restituisce una struttura neutra, già verificata."""
    from openpyxl import load_workbook

    book = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = {name: [tuple(row) for row in book[name].values] for name in SHEETS}
    except KeyError as missing:
        raise HistoryImportError(f'Foglio mancante: {missing}') from None
    finally:
        book.close()
    votes, points = sheet['Pronostici'], sheet['Punteggi_UPD_Tabella']
    results = sheet['Risultati'][2:]
    columns = list(range(2, len(votes[0]), 4))
    names = [normalized(votes[0][j]) for j in columns]
    while names and names[-1] is None:
        names.pop()
        columns.pop()
    if (len(names) != len(set(names)) or not names
            or not all(n and re.fullmatch(r'[a-z0-9_]+', n) for n in names)):
        raise HistoryImportError('Nomi dei giocatori non validi o ripetuti nel foglio Pronostici.')
    if MANAGER[0] in names:
        raise HistoryImportError(f'Il nome {MANAGER[0]} è riservato alla gestione.')
    if [normalized(v) for v in points[1][3:3 + len(names)]] != names:
        raise HistoryImportError('Giocatori diversi tra Pronostici e Punteggi_UPD_Tabella.')
    if not len(results) == len(votes) - 2 == len(points) - 3:
        raise HistoryImportError('Numero di GP diverso tra i fogli.')
    weekends = []
    for number, (result, ballot, saved) in enumerate(zip(results, votes[2:], points[3:]), 1):
        if not (result[:2] == ballot[:2] == saved[:2] and saved[2] == number):
            raise HistoryImportError(f'Riga {number}: evento diverso tra i fogli.')
        weekends.append(dict(
            number=number, label=result[1], date=event_date(result[0]),
            result=[normalized(v) for v in result[2:6]],
            ballots={name: [normalized(v) for v in ballot[j:j + 4]]
                     for j, name in zip(columns, names)},
            points=dict(zip(names, saved[3:3 + len(names)], strict=True)),
        ))
    surnames = [normalized(row[0]) for row in sheet['Piloti e parametri'][1:] if row and row[0]]
    return dict(
        names=names, weekends=weekends, surnames=surnames,
        totals=dict(zip(names, points[0][3:3 + len(names)], strict=True)),
    )


def driver_codes():
    """Cognome (minuscolo) -> sigla, dalla rosa OpenF1."""
    codes = {}
    for code, (_, short_name, _) in roster_2026.DRIVERS.items():
        codes[short_name.casefold()] = code
    return codes


def windows_for(day, joint):
    """Finestre (pole, gara) con le chiusure ufficiali OpenF1: inizio Q1 e inizio gara."""
    schedule = roster_2026.weekend(day)
    if schedule:
        quali, race = schedule['qualifying'], schedule['race']
    else:
        # Fallback dichiarato: GP non presente in OpenF1, mezzogiorno UTC di sabato e domenica.
        race = datetime.combine(day, time(12), tzinfo=dt_timezone.utc)
        quali = race - timedelta(days=1)
    pole = m.VotingWindow.objects.create(opens_at=quali - OPENING, closes_at=quali)
    gara = pole if joint else m.VotingWindow.objects.create(opens_at=quali - OPENING, closes_at=race)
    return pole, gara, schedule


@transaction.atomic
def import_history(data, passwords):
    """Crea gruppo, account, calendario, pronostici e risultati; verifica i totali.

    `passwords` associa ogni giocatore del foglio alla sua password. Restituisce un
    riepilogo con i conteggi. Qualunque differenza annulla l'intera transazione.
    """
    User = get_user_model()
    league = m.League.objects.create(name=LEAGUE)
    ada = m.Membership.objects.create(
        user=User.objects.create_user(MANAGER[0], password=MANAGER[1]), league=league, manager=True,
    )
    league.owner = ada.user
    league.save(update_fields=['owner'])
    members = {
        name: m.Membership.objects.create(
            user=User.objects.create_user(name, password=passwords[name]), league=league,
        )
        for name in data['names']
    }
    season = m.Season.objects.create(year=YEAR, archived=False)
    m.SeasonMembership.objects.bulk_create([
        m.SeasonMembership(season=season, member=member) for member in [ada, *members.values()]
    ])
    teams = {name: m.Team.objects.create(name=name, color=color)
             for name, color in roster_2026.TEAMS.items()}
    drivers = {code: m.Driver.objects.create(code=code, name=name, short_name=short)
               for code, (name, short, _) in roster_2026.DRIVERS.items()}
    codes = driver_codes()
    unknown = sorted({s for s in data['surnames'] if s not in codes})
    if unknown:
        raise HistoryImportError(f'{len(unknown)} piloti del foglio non presenti nella rosa OpenF1.')
    last_team = dict(roster_2026.GRID)

    summary = dict(players=len(members), weekends=0, sessions=0, closed=0, cancelled=0,
                   predictions=0, picks=0, results=0, entries=0, withdrawn=0, duplicates=0,
                   fallback=0, openf1_mismatch=[], sheet_cancelled=[])
    for gp in data['weekends']:
        name, circuit = split_label(gp['label'])
        weekend = m.Weekend.objects.create(season=season, round_no=gp['number'], name=name,
                                           circuit=circuit, event_date=gp['date'])
        summary['weekends'] += 1
        joint = name.casefold() == 'monaco'
        pole_window, race_window, schedule = windows_for(gp['date'], joint)
        summary['fallback'] += schedule is None
        lineup = roster_2026.lineup(gp['date'])
        for code, team, _ in lineup:
            last_team[code] = team
        batches = {player: uuid.uuid4() for player in members}
        for kind, offset, window in (('pole', 0, pole_window), ('race', 1, race_window)):
            slots = SLOTS[kind]
            actual = gp['result'][offset:offset + len(slots)]
            picked = {player: ballot[offset:offset + len(slots)]
                      for player, ballot in gp['ballots'].items()}
            voted = any(any(v) for v in picked.values())
            # Il foglio è la fonte del calendario storico (decisione del proprietario,
            # 20/12/2026): una sessione senza esito né voti non è stata disputata ed
            # è annullata, qualunque cosa dica OpenF1. Con dati nel foglio si importa
            # anche se OpenF1 la dà annullata.
            cancelled = not any(actual) and not voted
            openf1_cancelled = bool(schedule and schedule['cancelled'])
            if openf1_cancelled and not cancelled:
                summary['openf1_mismatch'].append(f'R{gp["number"]} {kind}')
            if cancelled and not openf1_cancelled:
                summary['sheet_cancelled'].append(f'R{gp["number"]} {kind}')
            if voted and not any(actual):
                # Resterebbe «in attesa»: lo storico è chiuso, quindi è un foglio incoerente.
                raise HistoryImportError(f'R{gp["number"]}: voti {kind} senza risultato.')
            session = m.Session.objects.create(weekend=weekend, window=window, kind=kind,
                                               cancelled=cancelled)
            summary['sessions'] += 1
            summary['cancelled'] += cancelled
            entries = {}
            for code, team, number in lineup:
                entries[code] = m.SessionEntry.objects.create(
                    session=session, driver=drivers[code], team=teams[team], number=number,
                )

            def entry(surname, *, result=False):
                if surname not in codes:
                    raise HistoryImportError(f'R{gp["number"]}: pilota non in rosa.')
                code = codes[surname]
                if code not in entries:
                    if result:
                        raise HistoryImportError(f'R{gp["number"]}: risultato con un pilota non iscritto.')
                    # Voto su un pilota che non corre quel weekend: resta, non vale punti.
                    entries[code] = m.SessionEntry.objects.create(
                        session=session, driver=drivers[code], team=teams[last_team[code]],
                        number=roster_2026.DRIVERS[code][2], status=m.SessionEntry.WITHDRAWN,
                    )
                    summary['withdrawn'] += 1
                return entries[code]

            if any(actual):
                if not all(actual):
                    raise HistoryImportError(f'R{gp["number"]}: risultato {kind} incompleto.')
                version = m.ResultVersion.objects.create(session=session, author=ada)
                m.SessionResult.objects.bulk_create([
                    m.SessionResult(version=version, slot=slot, entry=entry(v, result=True))
                    for slot, v in zip(slots, actual, strict=True)
                ])
                summary['results'] += 1
            for player, values in picked.items():
                if not any(values):
                    continue
                prediction = m.Prediction.objects.create(session=session, member=members[player])
                revision = m.Revision.objects.create(
                    prediction=prediction, submitted_at=None,
                    batch_id=batches[player] if joint else uuid.uuid4(),
                    partial_confirmed=not all(values),
                )
                picks, seen = [], set()
                for slot, value in zip(slots, values, strict=True):
                    if value is None:
                        continue
                    duplicate = value in seen
                    summary['duplicates'] += duplicate
                    picks.append(m.Pick(revision=revision, slot=slot, entry=entry(value),
                                        historical_duplicate=duplicate))
                    seen.add(value)
                m.Pick.objects.bulk_create(picks)
                summary['predictions'] += 1
                summary['picks'] += len(picks)
            summary['entries'] += len(entries)
        recalculate(weekend)

    summary['comparisons'] = verify(ada, season, data)
    stats = report(ada, season)
    now = django_timezone.now()
    summary['closed'] = sum(
        s.window.deadline <= now
        for s in m.Session.objects.filter(weekend__season=season).select_related('window')
    )
    summary['official'] = stats['official_count']
    summary['pending'] = stats['pending']
    if summary['pending'] or summary['closed'] != summary['sessions']:
        raise HistoryImportError(
            f"Sessioni in attesa {summary['pending']}, da chiudere "
            f"{summary['sessions'] - summary['closed']}: lo storico deve essere tutto chiuso."
        )
    summary['timed'], summary['sent'] = stats['timed'], stats['sent']
    summary['season'] = season
    return summary


def verify(ada, season, data):
    """Confronta i punti calcolati con quelli salvati nel foglio. Restituisce i confronti."""
    stats = report(ada, season)
    comparisons, errors = 0, []
    by_round = {gp['weekend'].round_no: gp for gp in stats['breakdown']}
    if len(by_round) != len(data['weekends']):
        raise HistoryImportError(
            f'GP chiusi nel dettaglio: {len(by_round)} invece di {len(data["weekends"])}.'
        )
    for gp in data['weekends']:
        actual = {row['name']: row['total'] for row in by_round[gp['number']]['rows']}
        for name, expected in gp['points'].items():
            comparisons += 1
            if actual.get(name) != (expected or 0):
                errors.append(f'R{gp["number"]}')
        comparisons += 1
        if actual.get(MANAGER[0], 0) != 0:
            errors.append(f'R{gp["number"]} gestione')
    ranking = {row['name']: row['total'] for row in stats['ranking']}
    for name, expected in data['totals'].items():
        comparisons += 1
        if ranking.get(name) != (expected or 0):
            errors.append(f'totale {len(errors)}')
    comparisons += 1
    if sum(row['points'] for row in stats['productive']) != sum(v or 0 for v in data['totals'].values()):
        errors.append('punti per pilota')
    comparisons += 1
    if stats['timed'] != 0:
        errors.append('orari di invio inattesi')
    if errors:
        raise HistoryImportError(
            f'{len(errors)} differenze su {comparisons} confronti: {", ".join(errors[:10])}.'
        )
    return comparisons


def refusal(vendor, name, explicit, base_dir):
    """Motivo per non importare sul database in uso, oppure None.

    Si importa solo su SQLite, sul file indicato esplicitamente in DEMO_SQLITE_PATH,
    mai sul database della partita vera (`gruppo.sqlite3`).
    """
    if vendor != 'sqlite':
        return 'lo storico si importa solo su un file SQLite dimostrativo'
    if not explicit:
        return 'indica il database con DEMO_SQLITE_PATH'
    target = Path(str(name)).resolve()
    if target != Path(explicit).resolve():
        return 'il database in uso non è quello indicato in DEMO_SQLITE_PATH'
    if target.name.lower().startswith('gruppo') or target == (Path(base_dir) / 'gruppo.sqlite3').resolve():
        return 'gruppo.sqlite3 è il database della partita vera'
    if target == (Path(base_dir) / 'demo.sqlite3').resolve():
        return 'demo.sqlite3 è riservato alla demo'
    return None
