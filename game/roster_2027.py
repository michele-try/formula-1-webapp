"""Calendario e griglia ufficiali 2027, verificati il 20 dicembre 2026.

Calendario: https://www.formula1.com/en/racing/2027
Orari locali (9 dicembre): https://www.formula1.com/en/latest/article/official-grand-prix-start-times-for-2027-f1-season-confirmed.1rQfmyNMmlfKoSXqRXuP6G.1rQfmyNMmlfKoSXqRXuP6G
Iscrizioni FIA (18 dicembre): https://www.fia.com/sites/default/files/2027_f1_entry_list_0.pdf
I colori delle livree 2027 non sono ancora disponibili; si parte dalla palette
2026, modificabile dal gestore. La griglia è quella iniziale, da aggiornare
in caso di cambi per le singole sessioni.
"""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import roster_2026

TEAMS = roster_2026.TEAMS.copy()
GRID = {**roster_2026.GRID, 'CAM': 'Haas F1 Team'}
del GRID['OCO']
DRIVERS = {code: roster_2026.DRIVERS[code] for code in GRID}
DRIVERS.update({
    'ANT': ('Andrea Kimi Antonelli', 'Antonelli', 12),
    'CAM': ('Rafael Câmara', 'Câmara', 50),
    'HUL': ('Nico Hülkenberg', 'Hülkenberg', 27),
    'NOR': ('Lando Norris', 'Norris', 4),
    'PER': ('Sergio Pérez', 'Pérez', 11),
})

# Data locale della gara, GP, circuito, fuso IANA, ora locale di qualifica e gara.
# Le qualifiche della gara lunga sono sempre il giorno precedente la gara.
SCHEDULE = [
    ('2027-03-14', 'Bahrain', 'Bahrain International Circuit', 'Asia/Bahrain', 19, 18),
    ('2027-03-21', 'Arabia Saudita', 'Jeddah Corniche Circuit', 'Asia/Riyadh', 20, 21),
    ('2027-04-04', 'Australia', 'Albert Park Circuit', 'Australia/Melbourne', 16, 15),
    ('2027-04-11', 'Giappone', 'Suzuka Circuit', 'Asia/Tokyo', 15, 15),
    ('2027-04-18', 'Cina', 'Shanghai International Circuit', 'Asia/Shanghai', 16, 15),
    ('2027-05-02', 'Miami', 'Miami International Autodrome', 'America/New_York', 16, 16),
    ('2027-05-23', 'Canada', 'Circuit Gilles Villeneuve', 'America/Toronto', 16, 15),
    ('2027-06-06', 'Monaco', 'Circuit de Monaco', 'Europe/Monaco', 16, 15),
    ('2027-06-20', 'Portogallo', 'Autódromo Internacional do Algarve', 'Europe/Lisbon', 16, 15),
    ('2027-07-04', 'Gran Bretagna', 'Silverstone Circuit', 'Europe/London', 16, 15),
    ('2027-07-11', 'Austria', 'Red Bull Ring', 'Europe/Vienna', 16, 15),
    ('2027-07-25', 'Belgio', 'Circuit de Spa-Francorchamps', 'Europe/Brussels', 16, 15),
    ('2027-08-01', 'Ungheria', 'Hungaroring', 'Europe/Budapest', 16, 15),
    ('2027-09-05', 'Italia', 'Autodromo Nazionale Monza', 'Europe/Rome', 16, 15),
    ('2027-09-12', 'Spagna', 'Madring', 'Europe/Madrid', 16, 15),
    ('2027-09-26', 'Azerbaigian', 'Baku City Circuit', 'Asia/Baku', 16, 15),
    ('2027-10-03', 'Turchia', 'Istanbul Park', 'Europe/Istanbul', 16, 15),
    ('2027-10-10', 'Singapore', 'Marina Bay Street Circuit', 'Asia/Singapore', 21, 20),
    ('2027-10-24', 'Austin', 'Circuit of the Americas', 'America/Chicago', 16, 15),
    ('2027-10-31', 'Messico', 'Autódromo Hermanos Rodríguez', 'America/Mexico_City', 15, 14),
    ('2027-11-07', 'Brasile', 'Interlagos', 'America/Sao_Paulo', 15, 14),
    ('2027-11-20', 'Las Vegas', 'Las Vegas Strip Circuit', 'America/Los_Angeles', 20, 20),
    ('2027-12-05', 'Qatar', 'Lusail International Circuit', 'Asia/Qatar', 21, 19),
    ('2027-12-12', 'Abu Dhabi', 'Yas Marina Circuit', 'Asia/Dubai', 18, 17),
]


def weekends():
    for number, (day, name, circuit, zone, qualifying_hour, race_hour) in enumerate(SCHEDULE, 1):
        event_date = date.fromisoformat(day)
        tz = ZoneInfo(zone)
        qualifying = datetime.combine(event_date - timedelta(days=1), time(qualifying_hour), tz)
        race = datetime.combine(event_date, time(race_hour), tz)
        # Proposta di apertura: giovedì alle 18:00 nel fuso del gruppo.
        opening_date = event_date - timedelta(days=(event_date.weekday() - 3) % 7)
        opening = datetime.combine(opening_date, time(18), ZoneInfo('Europe/Vienna'))
        yield number, name, circuit, event_date, opening, qualifying, race
