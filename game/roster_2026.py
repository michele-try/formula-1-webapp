"""Griglia e calendario 2026 da OpenF1 (dati pubblici), condivisi da `demo` e `storico_2026`.

Fonte: https://api.openf1.org/v1/sessions?year=2026 e
https://api.openf1.org/v1/drivers?session_key>=11227, scaricati il 20/12/2026 in
`.local/openf1-cache/` (git-ignored). Si usano solo le sessioni Qualifying e Race.
Per rigenerare i dati sottostanti dalla cache:

    poetry run python -m game.roster_2026 .local/openf1-cache

Il comando stampa i letterali da incollare qui e verifica che in ogni weekend
qualifica e gara abbiano gli stessi iscritti.
"""
from datetime import date, datetime

# Squadra -> colore (#RRGGBB), dal campo team_colour di OpenF1.
TEAMS = {
    'Alpine': '#00A1E8',
    'Aston Martin': '#229971',
    'Audi': '#F50537',
    'Cadillac': '#909090',
    'Ferrari': '#ED1131',
    'Haas F1 Team': '#9C9FA2',
    'McLaren': '#F47600',
    'Mercedes': '#00D7B6',
    'Racing Bulls': '#6C98FF',
    'Red Bull Racing': '#4781D7',
    'Williams': '#1868DB',
}

# Sigla -> (nome completo, cognome mostrato, numero). Comprende i sostituti.
DRIVERS = {
    'ALB': ('Alexander Albon', 'Albon', 23),
    'ALO': ('Fernando Alonso', 'Alonso', 14),
    'ANT': ('Kimi Antonelli', 'Antonelli', 12),
    'BEA': ('Oliver Bearman', 'Bearman', 87),
    'BOR': ('Gabriel Bortoleto', 'Bortoleto', 5),
    'BOT': ('Valtteri Bottas', 'Bottas', 77),
    'CAM': ('Rafael Camara', 'Camara', 51),
    'COL': ('Franco Colapinto', 'Colapinto', 43),
    'GAS': ('Pierre Gasly', 'Gasly', 10),
    'HAD': ('Isack Hadjar', 'Hadjar', 6),
    'HAM': ('Lewis Hamilton', 'Hamilton', 44),
    'HIR': ('Ryo Hirakawa', 'Hirakawa', 50),
    'HUL': ('Nico Hulkenberg', 'Hulkenberg', 27),
    'LAW': ('Liam Lawson', 'Lawson', 30),
    'LEC': ('Charles Leclerc', 'Leclerc', 16),
    'LIN': ('Arvid Lindblad', 'Lindblad', 41),
    'NOR': ('Lando Norris', 'Norris', 1),
    'OCO': ('Esteban Ocon', 'Ocon', 31),
    'PER': ('Sergio Perez', 'Perez', 11),
    'PIA': ('Oscar Piastri', 'Piastri', 81),
    'RUS': ('George Russell', 'Russell', 63),
    'SAI': ('Carlos Sainz', 'Sainz', 55),
    'STR': ('Lance Stroll', 'Stroll', 18),
    'TSU': ('Yuki Tsunoda', 'Tsunoda', 22),
    'VER': ('Max Verstappen', 'Verstappen', 3),
}

# Griglia d'apertura (qualifiche d'Australia): sigla -> squadra. 22 piloti, 11 squadre.
GRID = {
    'ALB': 'Williams',
    'ALO': 'Aston Martin',
    'ANT': 'Mercedes',
    'BEA': 'Haas F1 Team',
    'BOR': 'Audi',
    'BOT': 'Cadillac',
    'COL': 'Alpine',
    'GAS': 'Alpine',
    'HAD': 'Red Bull Racing',
    'HAM': 'Ferrari',
    'HUL': 'Audi',
    'LAW': 'Racing Bulls',
    'LEC': 'Ferrari',
    'LIN': 'Racing Bulls',
    'NOR': 'McLaren',
    'OCO': 'Haas F1 Team',
    'PER': 'Cadillac',
    'PIA': 'McLaren',
    'RUS': 'Mercedes',
    'SAI': 'Williams',
    'STR': 'Aston Martin',
    'VER': 'Red Bull Racing',
}

# Cambi di formazione a metà stagione, validi dal weekend con la gara in quella
# data (UTC): sigla -> nuova squadra, oppure None se il pilota non corre più.
CHANGES = [
    (date(2026, 8, 23), {'HAD': None, 'LAW': 'Red Bull Racing', 'TSU': 'Racing Bulls'}),
    (date(2026, 9, 26), {'HAD': 'Red Bull Racing', 'LAW': 'Racing Bulls', 'TSU': None}),
    (date(2026, 11, 1), {'HIR': 'Haas F1 Team', 'OCO': None}),
    (date(2026, 11, 8), {'CAM': 'Haas F1 Team', 'HIR': None}),
]

# Weekend OpenF1 con qualifica e gara: (data della gara UTC, località, paese,
# inizio qualifica UTC, inizio gara UTC, annullato secondo OpenF1).
SCHEDULE = [
    (date(2026, 3, 8), 'Melbourne', 'Australia', '2026-03-07T05:00:00+00:00', '2026-03-08T04:00:00+00:00', False),
    (date(2026, 3, 15), 'Shanghai', 'China', '2026-03-14T07:00:00+00:00', '2026-03-15T07:00:00+00:00', False),
    (date(2026, 3, 29), 'Suzuka', 'Japan', '2026-03-28T06:00:00+00:00', '2026-03-29T05:00:00+00:00', False),
    (date(2026, 4, 12), 'Sakhir', 'Bahrain', '2026-04-11T16:00:00+00:00', '2026-04-12T15:00:00+00:00', True),
    (date(2026, 4, 19), 'Jeddah', 'Saudi Arabia', '2026-04-18T17:00:00+00:00', '2026-04-19T17:00:00+00:00', True),
    (date(2026, 5, 3), 'Miami Gardens', 'United States', '2026-05-02T20:00:00+00:00', '2026-05-03T17:00:00+00:00', False),
    (date(2026, 5, 24), 'Montréal', 'Canada', '2026-05-23T20:00:00+00:00', '2026-05-24T20:00:00+00:00', False),
    (date(2026, 6, 7), 'Monte Carlo', 'Monaco', '2026-06-06T14:00:00+00:00', '2026-06-07T13:00:00+00:00', False),
    (date(2026, 6, 14), 'Barcelona', 'Spain', '2026-06-13T14:00:00+00:00', '2026-06-14T13:00:00+00:00', False),
    (date(2026, 6, 28), 'Spielberg', 'Austria', '2026-06-27T14:00:00+00:00', '2026-06-28T13:00:00+00:00', False),
    (date(2026, 7, 5), 'Silverstone', 'United Kingdom', '2026-07-04T15:00:00+00:00', '2026-07-05T14:00:00+00:00', False),
    (date(2026, 7, 19), 'Spa-Francorchamps', 'Belgium', '2026-07-18T14:00:00+00:00', '2026-07-19T13:00:00+00:00', False),
    (date(2026, 7, 26), 'Budapest', 'Hungary', '2026-07-25T14:00:00+00:00', '2026-07-26T13:00:00+00:00', False),
    (date(2026, 8, 23), 'Zandvoort', 'Netherlands', '2026-08-22T14:00:00+00:00', '2026-08-23T13:00:00+00:00', False),
    (date(2026, 9, 6), 'Monza', 'Italy', '2026-09-05T14:00:00+00:00', '2026-09-06T13:00:00+00:00', False),
    (date(2026, 9, 13), 'Madrid', 'Spain', '2026-09-12T14:00:00+00:00', '2026-09-13T13:00:00+00:00', False),
    (date(2026, 9, 26), 'Baku', 'Azerbaijan', '2026-09-25T12:00:00+00:00', '2026-09-26T11:00:00+00:00', False),
    (date(2026, 10, 4), 'Kuala Lumpur', 'Bahrain', '2026-10-03T08:00:00+00:00', '2026-10-04T07:00:00+00:00', False),
    (date(2026, 10, 11), 'Marina Bay', 'Singapore', '2026-10-10T13:00:00+00:00', '2026-10-11T12:00:00+00:00', False),
    (date(2026, 10, 25), 'Austin', 'United States', '2026-10-24T21:00:00+00:00', '2026-10-25T20:00:00+00:00', False),
    (date(2026, 11, 1), 'Mexico City', 'Mexico', '2026-10-31T21:00:00+00:00', '2026-11-01T20:00:00+00:00', False),
    (date(2026, 11, 8), 'São Paulo', 'Brazil', '2026-11-07T18:00:00+00:00', '2026-11-08T17:00:00+00:00', False),
    (date(2026, 11, 22), 'Las Vegas', 'United States', '2026-11-21T04:00:00+00:00', '2026-11-22T04:00:00+00:00', False),
    (date(2026, 11, 29), 'Lusail', 'Qatar', '2026-11-28T18:00:00+00:00', '2026-11-29T16:00:00+00:00', False),
    (date(2026, 12, 6), 'Yas Marina', 'United Arab Emirates', '2026-12-05T14:00:00+00:00', '2026-12-06T13:00:00+00:00', False),
]


def lineup(race_date=None):
    """Iscritti del weekend con gara in `race_date`: lista di (sigla, squadra, numero).

    Senza data restituisce la griglia d'apertura.
    """
    seats = dict(GRID)
    for since, change in CHANGES:
        if race_date is not None and race_date >= since:
            seats.update(change)
    return [(code, team, DRIVERS[code][2]) for code, team in sorted(seats.items()) if team]


def weekend(race_date):
    """Orari OpenF1 del weekend con gara in `race_date`, oppure None se assente."""
    for day, location, country, quali, race, cancelled in SCHEDULE:
        if day == race_date:
            return dict(
                location=location, country=country, cancelled=cancelled,
                qualifying=datetime.fromisoformat(quali), race=datetime.fromisoformat(race),
            )
    return None


def _generate(cache):
    """Ricava i letterali del modulo dalla cache OpenF1 e controlla la coerenza."""
    import json
    from pathlib import Path

    cache = Path(cache)
    sessions = json.loads((cache / 'sessions_2026.json').read_text())
    rows = json.loads((cache / 'drivers_2026.json').read_text())
    picked = sorted(
        (s for s in sessions if s['session_name'] in ('Qualifying', 'Race')),
        key=lambda s: s['date_start'],
    )
    by_session = {}
    for row in rows:
        by_session.setdefault(row['session_key'], []).append(row)
    teams, drivers, meetings = {}, {}, {}
    for session in picked:
        entries = by_session.get(session['session_key'], [])
        roster = {}
        for row in entries:
            teams[row['team_name']] = '#' + row['team_colour'].upper()
            last = row['last_name']
            if last.isupper() and row['name_acronym'] in drivers:
                last = drivers[row['name_acronym']][1]
            name = f"{row['first_name']} {last if not last.isupper() else last.title()}"
            drivers[row['name_acronym']] = (name, name.split(' ', 1)[1], row['driver_number'])
            roster[row['name_acronym']] = row['team_name']
        meeting = meetings.setdefault(session['meeting_key'], {'rosters': []})
        meeting['rosters'].append(roster)
        meeting.update(country=session['country_name'], location=session['location'],
                       cancelled=session['is_cancelled'])
        meeting[session['session_name']] = session['date_start']
    schedule, grid, changes, previous = [], None, [], None
    for meeting in sorted(meetings.values(), key=lambda m: m['Race']):
        first, *others = meeting['rosters']
        if any(other != first for other in others):
            raise SystemExit(f"Iscritti diversi tra qualifica e gara: {meeting['location']}")
        day = datetime.fromisoformat(meeting['Race']).date()
        schedule.append((day, meeting['location'], meeting['country'], meeting['Qualifying'],
                         meeting['Race'], meeting['cancelled']))
        if grid is None:
            grid = first
        elif first != previous:
            change = {code: first.get(code) for code in sorted(set(first) | set(previous))
                      if first.get(code) != previous.get(code)}
            changes.append((day, change))
        previous = first
    print('TEAMS =', dict(sorted(teams.items())))
    print('DRIVERS =', dict(sorted(drivers.items())))
    print('GRID =', dict(sorted(grid.items())))
    print('CHANGES =', changes)
    print('SCHEDULE =', schedule)


if __name__ == '__main__':
    import sys

    _generate(sys.argv[1])
