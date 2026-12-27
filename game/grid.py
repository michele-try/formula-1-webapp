"""Griglia di partenza della gara, scaricata da Jolpica o da OpenF1.

Jolpica pubblica la griglia insieme al risultato e comprende le correzioni finali;
OpenF1 la offre già dopo la qualifica. Il weekend si riconosce dalla data della gara,
mai dal numero di round, perché i calendari differiscono. Le richieste contengono
soltanto l'anno e gli identificativi della fonte.
"""
import json
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date, timedelta
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext

from . import services
from .models import GridPosition, SessionEntry
from .scoring import RULES

JOLPICA = 'https://api.jolpi.ca/ergast/f1'
OPENF1 = 'https://api.openf1.org/v1'
HEADERS = {'User-Agent': 'python-client/1.0', 'Accept': 'application/json'}
TIMEOUT = 10
# Il pulsante attende in tutto al massimo 20 s: gunicorn interrompe a 30.
BUDGET = 20
_until = ContextVar('until', default=None)
MAX_BYTES = 5_000_000
PAGE = 100
MAX_ROWS = 3000
PAUSE = 0.3  # tra una pagina e l'altra, entro i limiti di Jolpica
TOLERANCE = timedelta(days=1)
MAX_POSITION = 99


class GridError(ValidationError):
    """Griglia non ricavabile: il messaggio è pensato per il gestore."""


class SourceError(GridError):
    """Fonte irraggiungibile o con una risposta non valida."""

    def __init__(self, source):
        super().__init__(gettext(
            '%(source)s non risponde o ha inviato dati non validi. Riprova più tardi.') % {'source': source})


@dataclass
class Race:
    day: date
    name: str
    places: list  # coppie (sigla, posizione); posizione None = senza posto in griglia
    round_no: int = 0
    qualifying: dict = field(default_factory=dict)  # sigla: posizione in qualifica, se nota


@dataclass
class Saved:
    count: int
    changed: bool
    missing: list  # sigle dei partecipanti senza posizione
    qualifying: bool  # almeno una posizione di qualifica nota


# --- Rete ----------------------------------------------------------------

def fetch(url, params):
    # Il timeout di urlopen vale per ogni attesa: una risposta a gocce non scadrebbe mai.
    now = time.monotonic()
    until = min(now + TIMEOUT, _until.get() or now + TIMEOUT)
    if until <= now:
        raise TimeoutError('Tempo esaurito')
    body = bytearray()
    with urlopen(Request(f'{url}?{urlencode(params)}', headers=HEADERS), timeout=until - now) as response:
        while chunk := response.read1(65536):
            body += chunk
            if len(body) > MAX_BYTES:
                raise ValueError('Risposta troppo grande')
            if time.monotonic() > until:
                raise TimeoutError('Tempo esaurito')
    return json.loads(body)


def number(value):
    """Intero non negativo, anche scritto come testo; ogni altro valore è un errore."""
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) < 10:
        value = int(value)
    if type(value) is not int or value < 0:
        raise ValueError(f'Numero non valido: {value!r}')
    return value


def text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'Testo non valido: {value!r}')
    return value.strip()


def jolpica_rows(path, key):
    """Coppie (gara, riga) di tutte le pagine. Le pagine contano le righe: una gara può stare su due."""
    offset, total = 0, None
    try:
        while total is None or offset < total:
            if offset:
                time.sleep(PAUSE)
            data = fetch(f'{JOLPICA}/{path}.json', {'limit': PAGE, 'offset': offset})['MRData']
            count = number(data['total'])
            if count > MAX_ROWS or total not in (None, count):
                raise ValueError('Numero di righe incoerente')
            total, rows = count, 0
            for item in data['RaceTable']['Races']:
                for row in item[key]:
                    yield item, row
                    rows += 1
            if not rows and offset < total:
                raise ValueError('Pagina senza righe')
            offset += rows
        if offset != total:
            raise ValueError('Righe in eccesso')
    except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise SourceError('Jolpica') from error


def jolpica_races(year):
    """Gare disputate nell'anno, senza le qualifiche."""
    races = {}
    try:
        for item, result in jolpica_rows(f'{year}/results', 'Results'):
            round_no = number(item['round'])
            race = races.setdefault(round_no, Race(
                date.fromisoformat(item['date']), text(item['raceName']), [], round_no))
            # Zero: partenza dalla pit lane, senza posto in griglia.
            race.places.append((text(result['Driver']['code']).upper(), number(result['grid']) or None))
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise SourceError('Jolpica') from error
    return list(races.values())


def add_qualifying(year, races, path=None):
    """Completa le gare con la classifica della qualifica; path limita la richiesta a una gara."""
    by_round = {race.round_no: race for race in races}
    try:
        for item, row in jolpica_rows(path or f'{year}/qualifying', 'QualifyingResults'):
            race = by_round.get(number(item['round']))
            if race:
                race.qualifying[text(row['Driver']['code']).upper()] = number(row['position'])
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise SourceError('Jolpica') from error


def openf1_rows(path, **params):
    try:
        data = fetch(f'{OPENF1}/{path}', params)
    except HTTPError as error:
        # Senza dati OpenF1 risponde 404 con un dettaglio; ogni altro errore è un guasto.
        if error.code != 404:
            raise
        with error:
            data = json.loads(error.read(MAX_BYTES))
    if isinstance(data, dict) and data.get('detail') == 'No results found.':
        return []
    if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
        raise ValueError('Risposta inattesa')
    return data


def openf1_places(day):
    """Griglia e classifica della qualifica del weekend con la gara in quella data."""
    try:
        sessions = openf1_rows('sessions', year=day.year)
        race = find_race([
            (date.fromisoformat(row['date_start'][:10]), row) for row in sessions
            if row['session_name'] == 'Race' and not row.get('is_cancelled')
        ], day)
        if race is None:
            return None, {}
        qualifying = [
            number(row['session_key']) for row in sessions
            if row['session_name'] == 'Qualifying' and not row.get('is_cancelled')
            and row['meeting_key'] == race['meeting_key']
        ]
        if len(qualifying) != 1:
            return [], {}
        rows = openf1_rows('starting_grid', session_key=qualifying[0])
        if not rows:
            return [], {}
        codes = {
            number(row['driver_number']): text(row['name_acronym']).upper()
            for row in openf1_rows('drivers', session_key=qualifying[0])
        }
        return [
            (codes[number(row['driver_number'])],
             None if row['position'] is None else number(row['position']) or None)
            for row in rows
        ], {
            codes[number(row['driver_number'])]: number(row['position'])
            for row in openf1_rows('session_result', session_key=qualifying[0]) if row['position'] is not None
        }
    except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise SourceError('OpenF1') from error


# --- Abbinamento e salvataggio -------------------------------------------

def find_race(candidates, day):
    """La sola gara entro un giorno dalla data; None se manca, errore se sono più d'una."""
    found = [item for when, item in candidates if abs(when - day) <= TOLERANCE]
    if len(found) > 1:
        raise GridError(gettext('Più gare intorno al %(date)s: griglia non abbinata.') % {
            'date': date_format(day, 'SHORT_DATE_FORMAT')})
    return found[0] if found else None


def store(session, places, qualifying=None):
    """Sostituisce l'intera griglia, o non cambia nulla. Va chiamata in una transazione.

    Con regole che contano i guadagni ricalcola i punti del weekend. Un pilota
    senza posizione di qualifica nella risposta conserva quella già salvata.

    Vale ogni iscrizione della gara, anche di chi poi non ha partecipato: se la fonte
    gli dà un posto lo ha avuto davvero, e la sigla è unica nella sessione. Il posto
    non passa mai al sostituto.
    """
    codes = [code for code, _ in places]
    positions = {code: position for code, position in places if position is not None}
    if (not positions or len(set(codes)) != len(codes) or len(set(positions.values())) != len(positions)
            or not all(1 <= position <= MAX_POSITION for position in positions.values())):
        raise GridError(gettext('La griglia ricevuta è vuota o incoerente. Nessuna modifica salvata.'))
    entries = {entry.driver.code: entry for entry in session.entries.select_related('driver')}
    unknown = sorted(set(codes) - set(entries))
    if unknown:
        raise GridError(gettext(
            'Piloti in griglia ma non tra i partecipanti alla gara: %(codes)s. '
            'Aggiorna i partecipanti e riprova. Nessuna modifica salvata.') % {'codes': ', '.join(unknown)})
    missing = sorted(code for code, entry in entries.items() if entry.active and code not in positions)
    # Qualche assenza è normale; con meno posti di metà dei partecipanti la risposta è incompleta.
    if 2 * len(positions) < sum(entry.active for entry in entries.values()):
        raise GridError(gettext('La griglia ricevuta è vuota o incoerente. Nessuna modifica salvata.'))
    current = {pk: (position, start) for pk, position, start in session.grid_positions.values_list(
        'entry_id', 'position', 'qualifying')}
    wanted = {
        entries[code].pk: (position, (qualifying or {}).get(code)
                           or current.get(entries[code].pk, (None, None))[1])
        for code, position in positions.items()
    }
    if wanted != current:
        session.grid_positions.all().delete()
        GridPosition.objects.bulk_create([
            GridPosition(session=session, entry_id=pk, position=position, qualifying=start)
            for pk, (position, start) in wanted.items()
        ])
        if RULES[session.weekend.season.scoring_rules].gains:
            services.recalculate(session.weekend)
    return Saved(len(wanted), wanted != current, missing, any(start for _, start in wanted.values()))


def pole_closed(weekend, now):
    return any(
        session.kind == 'pole' and (
            weekend.season.archived or (session.window.deadline is not None and session.window.deadline <= now))
        for session in weekend.sessions.all()
    )


def check_downloadable(member, session):
    """Unica regola per il pulsante, prima della rete e di nuovo prima di salvare."""
    if not member.manager:
        raise PermissionDenied
    weekend = session.weekend
    if session.kind != 'race' or weekend.season.year is None:
        raise GridError(gettext('Griglia non prevista per questa sessione.'))
    if weekend.season.archived:
        raise GridError(gettext('La stagione è archiviata.'))
    if session.cancelled:
        raise GridError(gettext('Sessione annullata.'))
    if not pole_closed(weekend, timezone.now()):
        raise GridError(gettext('La griglia si scarica dopo la chiusura della pole.'))
    if weekend.event_date is None:
        raise GridError(gettext('Il GP non ha una data: griglia non abbinabile.'))


def find_places(day, has_grid):
    """Coppie (sigla, posizione), qualifica e nome della fonte: Jolpica, altrimenti OpenF1."""
    down = None
    try:
        race = find_race([(race.day, race) for race in jolpica_races(day.year)], day)
        if race:
            add_qualifying(day.year, [race], f'{day.year}/{race.round_no}/qualifying')
            return race.places, race.qualifying, 'Jolpica'
    except SourceError as error:
        # OpenF1 potrebbe perdere le correzioni finali già salvate.
        if has_grid:
            raise GridError(gettext(
                'Jolpica non risponde: la griglia già salvata resta invariata. Riprova più tardi.')) from error
        down = error
    places, qualifying = openf1_places(day)
    if places:
        return places, qualifying, 'OpenF1'
    if down:
        raise down
    if places is None:
        raise GridError(gettext('Nessuna gara trovata intorno al %(date)s: controlla la data del GP.') % {
            'date': date_format(day, 'SHORT_DATE_FORMAT')})
    raise GridError(gettext('La griglia non è ancora pubblicata. Riprova più tardi.'))


def download(member, session):
    """Scarica e salva la griglia per il gestore; restituisce il messaggio di esito."""
    check_downloadable(member, session)
    has_grid = session.grid_positions.exists()
    day = session.weekend.event_date
    token = _until.set(time.monotonic() + BUDGET)
    try:
        places, qualifying, source = find_places(day, has_grid)
    finally:
        _until.reset(token)
    with transaction.atomic():
        weekend = services.lock_weekend(member, session.weekend_id, manager=True)
        session = weekend.sessions.select_for_update().get(pk=session.pk)
        check_downloadable(member, session)
        if weekend.event_date != day or (not has_grid and session.grid_positions.exists()):
            raise GridError(gettext('Il GP è cambiato durante lo scaricamento. Riprova.'))
        saved = store(session, places, qualifying)
    values = {'count': saved.count, 'source': source}
    if saved.changed:
        message = gettext('Griglia salvata: %(count)s posizioni da %(source)s.') % values
    else:
        message = gettext('Griglia già aggiornata: %(count)s posizioni da %(source)s.') % values
    if saved.missing:
        message += ' ' + gettext('Senza posizione: %(codes)s.') % {'codes': ', '.join(saved.missing)}
    rule = RULES[session.weekend.season.scoring_rules]
    if not saved.qualifying and rule.gains and rule.halve_penalized:
        message += ' ' + gettext('Posizioni di qualifica non disponibili: le penalità non dimezzano i guadagni.')
    if source == 'OpenF1':
        message += ' ' + gettext('Dopo la gara scaricala di nuovo per le correzioni finali.')
    return message


# --- Pagina del weekend ---------------------------------------------------

def weekend_context(member, weekend):
    """`grid` per il riquadro e `grid_session` per il pulsante; None = non mostrare."""
    hidden = {'grid': None, 'grid_session': None}
    season = weekend.season
    race = next((session for session in weekend.sessions.all() if session.kind == 'race'), None)
    if race is None or race.cancelled or season.year is None or not pole_closed(weekend, timezone.now()):
        return hidden
    places = [{
        'position': row.position, 'column': (row.position + 1) // 2,
        'back': row.position % 2 == 0, 'entry': row.entry,
    } for row in race.grid_positions.select_related('entry__driver', 'entry__team').order_by('position')]
    if season.archived and not places:
        return hidden
    return {
        'grid': {'places': places, 'columns': max((place['column'] for place in places), default=0)},
        'grid_session': race if member.manager and not season.archived else None,
    }
