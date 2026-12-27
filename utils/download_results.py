#!/usr/bin/env python
"""Salva le classifiche di tutte le sessioni di F1 in un database locale per le analisi.

    python utils/download_results.py [--anni 2025 2026] [--tempi-fp3]

Scrive ``utils/f1_results_for_analysis.sqlite``, separato dal gioco e fuori da Git.
Si può rilanciare: scarica solo le sessioni che mancano. Non legge né modifica il server.

Quello che c'è già sul PC viene copiato e non riscaricato:
- FP3 da ``database_2026_test/fp3_openf1.json`` (posizione e distacco; il tempo
  non c'è: ``--tempi-fp3`` scarica anche quello);
- calendario e piloti 2026 da ``.local/openf1-cache``;
- griglie di partenza delle gare da ``gruppo.sqlite3``.
Il resto viene da OpenF1; giri veloci di gara e sprint, e griglie sprint, da Jolpica.

Tempi e distacchi sono in secondi. La vista ``classifiche`` unisce sessioni e risultati.
"""

import argparse
import json
import sqlite3
import time
import urllib.error
import urllib.request
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
DB = Path(__file__).resolve().parent / 'f1_results_for_analysis.sqlite'
GAME_DB = PROJECT / 'gruppo.sqlite3'
FP3_CACHE = PROJECT / 'database_2026_test' / 'fp3_openf1.json'
OPENF1_CACHE = PROJECT / '.local' / 'openf1-cache'
OPENF1 = 'https://api.openf1.org/v1'
JOLPICA = 'https://api.jolpi.ca/ergast/f1'
PAUSE = 2.2  # OpenF1 accetta 30 richieste al minuto
CHUNK = 40  # sessioni per richiesta
KINDS = {
    'Practice 1': 'FP1', 'Practice 2': 'FP2', 'Practice 3': 'FP3', 'Sprint Qualifying': 'Qualifica sprint',
    'Sprint Shootout': 'Qualifica sprint', 'Sprint': 'Sprint', 'Qualifying': 'Qualifica', 'Race': 'Gara',
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessioni (
    session_key INTEGER PRIMARY KEY, anno INTEGER NOT NULL, data_gara TEXT NOT NULL,
    paese TEXT NOT NULL, circuito TEXT NOT NULL, sessione TEXT NOT NULL, inizio_utc TEXT NOT NULL,
    fonte TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS risultati (
    session_key INTEGER NOT NULL REFERENCES sessioni, sigla TEXT NOT NULL, pilota TEXT, numero INTEGER, squadra TEXT,
    posizione INTEGER, griglia INTEGER, miglior_tempo REAL, q1 REAL, q2 REAL, q3 REAL,
    tempo_totale REAL, distacco REAL, giri_distacco INTEGER, giri INTEGER, punti REAL,
    ritirato INTEGER, non_partito INTEGER, squalificato INTEGER,
    PRIMARY KEY (session_key, sigla)
);
CREATE VIEW IF NOT EXISTS classifiche AS
SELECT s.anno, s.data_gara, s.paese, s.circuito, s.sessione, r.*
FROM sessioni s JOIN risultati r USING (session_key)
ORDER BY s.inizio_utc, r.posizione IS NULL, r.posizione;
"""


def fetch(url, attempts=4):
    """JSON della risposta; lista vuota se la fonte non ha dati (404). Dopo un 429 aspetta e riprova."""
    request = urllib.request.Request(url, headers={'User-Agent': 'python-client/1.0', 'Accept': 'application/json'})
    for attempt in range(1, attempts + 1):
        time.sleep(PAUSE)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return []
            if error.code != 429 or attempt == attempts:
                raise
            time.sleep(60)


def by_session(endpoint, keys):
    """Righe di OpenF1 per sessione, con più sessioni in ogni richiesta."""
    rows = {}
    for start in range(0, len(keys), CHUNK):
        query = '&'.join(f'session_key={key}' for key in keys[start:start + CHUNK])
        for row in fetch(f'{OPENF1}/{endpoint}?{query}'):
            rows.setdefault(row['session_key'], []).append(row)
    return rows


def cached(name):
    path = OPENF1_CACHE / name
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else []


def near(day, other):
    """Le fonti usano l'ora UTC o quella locale: la data può differire di un giorno."""
    return abs((date.fromisoformat(day) - date.fromisoformat(other)).days) <= 1


def calendar(year, now):
    """Sessioni già concluse della stagione, senza test e annullate, con la data della gara."""
    rows, path = cached(f'sessions_{year}.json'), OPENF1_CACHE / f'sessions_{year}.json'
    # La copia locale basta solo se è stata salvata a stagione finita.
    if not rows or max(row['date_end'] for row in rows) > datetime.fromtimestamp(
            path.stat().st_mtime, timezone.utc).isoformat():
        rows = fetch(f'{OPENF1}/sessions?year={year}')
    rows = [row for row in rows if row['session_name'] in KINDS and not row.get('is_cancelled')]
    races = {row['meeting_key']: row['date_start'][:10] for row in rows if row['session_name'] == 'Race'}
    limit = now - timedelta(minutes=30)  # prima OpenF1 è a pagamento
    return [{**row, 'race_day': races[row['meeting_key']]} for row in rows
            if row['meeting_key'] in races and datetime.fromisoformat(row['date_end']) < limit]


def result(row):
    """Una riga di OpenF1 con i nomi delle nostre colonne."""
    duration, gap = row.get('duration'), row.get('gap_to_leader')
    phases = duration if isinstance(duration, list) else None
    if phases:
        duration = None
        gap = next((value for value in reversed(gap or []) if value is not None), None)
    laps_down = int(gap.strip('+').split()[0]) if isinstance(gap, str) else None  # «+1 LAP»
    return {
        'posizione': row['position'], 'durata': duration, 'fasi': (phases or []) + [None] * (3 - len(phases or [])),
        'distacco': None if laps_down else gap, 'giri_distacco': laps_down, 'giri': row.get('number_of_laps'),
        'punti': row.get('points'), 'ritirato': row.get('dnf'), 'non_partito': row.get('dns'),
        'squalificato': row.get('dsq'),
    }


def practice(rows):
    """Prove libere: toglie i tempi impossibili.

    OpenF1 attribuisce a chi non ha un tempo quello del primo, con distacco 0, ma lo lascia in fondo.
    """
    slowest = 0
    for row in sorted(rows, key=lambda row: (row['posizione'] is None, row['posizione'])):
        if row['distacco'] is None or row['posizione'] is None:
            continue
        if row['distacco'] < slowest:
            row['durata'] = row['distacco'] = None
        else:
            slowest = row['distacco']


def save(conn, session, rows, drivers, source):
    """rows: {sigla: risultato}. Sessione e classifica entrano insieme."""
    kind = KINDS[session['session_name']]
    if kind.startswith('FP'):
        practice(rows.values())
    with conn:
        conn.execute('INSERT INTO sessioni VALUES (?, ?, ?, ?, ?, ?, ?, ?)', (
            session['session_key'], session['year'], session['race_day'], session['country_name'],
            session['circuit_short_name'], kind, session['date_start'], source))
        for code, row in rows.items():
            driver, race = drivers.get(code, {}), kind in ('Sprint', 'Gara')
            laps = [value for value in row['fasi'] if value is not None]
            conn.execute(f"INSERT INTO risultati VALUES ({', '.join('?' * 19)})", (
                session['session_key'], code, driver.get('full_name'), driver.get('driver_number'),
                driver.get('team_name'), row['posizione'], None,
                None if race else min(laps) if laps else row['durata'], *row['fasi'],
                row['durata'] if race else None, row['distacco'], row['giri_distacco'], row['giri'], row['punti'],
                row['ritirato'], row['non_partito'], row['squalificato']))


def copied_fp3(day):
    """FP3 già scaricata da rule_exploration.py, oppure None."""
    data = json.loads(FP3_CACHE.read_text(encoding='utf-8')) if FP3_CACHE.is_file() else {}
    found = [item['piloti'] for key, item in data.items() if near(key, day) and item['piloti']]
    if len(found) != 1:
        return None
    return {code: result({'position': place, 'gap_to_leader': gap}) for code, (place, gap) in found[0].items()}


def copied_grids():
    """Griglie già salvate nel gioco: {data della gara: {sigla: posizione}}."""
    grids = {}
    if GAME_DB.is_file():
        with closing(sqlite3.connect(f'{GAME_DB.as_uri()}?mode=ro', uri=True)) as conn:
            for day, code, place in conn.execute("""
                    SELECT w.event_date, d.code, g.position FROM game_gridposition g
                    JOIN game_session x ON x.id = g.session_id AND x.kind = 'race'
                    JOIN game_weekend w ON w.id = x.weekend_id JOIN game_season s ON s.id = w.season_id
                    JOIN game_sessionentry e ON e.id = g.entry_id JOIN game_driver d ON d.id = e.driver_id
                    WHERE s.year IS NOT NULL AND w.event_date IS NOT NULL"""):
                grids.setdefault(day, {})[code] = place
    return grids


def seconds(lap):
    """«1:35.101» in secondi."""
    minutes, _, rest = lap.rpartition(':')
    return round(int(minutes or 0) * 60 + float(rest), 3)


def complete_races(conn, year):
    """Aggiunge griglia e giro più veloce a gare e sprint che non hanno ancora i giri veloci."""
    for kind, path, field in (('Gara', 'results', 'Results'), ('Sprint', 'sprint', 'SprintResults')):
        missing = conn.execute("""
            SELECT s.session_key, s.data_gara FROM sessioni s JOIN risultati r USING (session_key)
            WHERE s.anno = ? AND s.sessione = ? GROUP BY 1 HAVING COUNT(r.miglior_tempo) = 0""", (year, kind)).fetchall()
        if not missing:
            continue
        found, offset, total = {}, 0, 1
        while offset < total:
            data = fetch(f'{JOLPICA}/{year}/{path}.json?limit=100&offset={offset}')['MRData']
            total, page = int(data['total']), 0
            for race in data['RaceTable']['Races']:
                found.setdefault(race['date'], []).extend(race[field])
                page += len(race[field])
            if not page:
                break
            offset += page
        copied = copied_grids() if kind == 'Gara' else {}
        with conn:
            for key, day in missing:
                for race in (rows for other, rows in found.items() if near(other, day)):
                    conn.executemany('UPDATE risultati SET griglia = ?, miglior_tempo = ? WHERE session_key = ? AND sigla = ?', [
                        (int(row['grid']) or None,  # 0 = partenza dalla pit lane
                         seconds(row['FastestLap']['Time']['time']) if row.get('FastestLap', {}).get('Time') else None,
                         key, row['Driver']['code']) for row in race])
                for grid in (rows for other, rows in copied.items() if near(other, day)):
                    conn.executemany('UPDATE risultati SET griglia = ? WHERE session_key = ? AND sigla = ?',
                                     [(place, key, code) for code, place in grid.items()])


def download(conn, year, fp3_times=False, now=None):
    saved = {key for key, in conn.execute('SELECT session_key FROM sessioni WHERE fonte = ? OR ? = 0',
                                          ('OpenF1', fp3_times))}
    sessions = [row for row in calendar(year, now or datetime.now(timezone.utc)) if row['session_key'] not in saved]
    copies = {} if fp3_times else {
        row['session_key']: copy for row in sessions
        if row['session_name'] == 'Practice 3' and (copy := copied_fp3(row['race_day']))}
    wanted = {row['session_key'] for row in sessions}
    drivers = {}
    for row in cached(f'drivers_{year}.json'):
        if row['session_key'] in wanted:
            drivers.setdefault(row['session_key'], []).append(row)
    drivers |= by_session('drivers', sorted(wanted - drivers.keys()))
    results = by_session('session_result', sorted(wanted - copies.keys()))
    for session in sessions:
        key = session['session_key']
        people = {row['name_acronym']: row for row in drivers.get(key, [])}
        codes = {row['driver_number']: code for code, row in people.items()}
        rows = copies.get(key) or {codes.get(row['driver_number'], str(row['driver_number'])): result(row)
                                   for row in results.get(key, [])}
        if not rows:
            print(f"{session['race_day']} {session['circuit_short_name']}, {session['session_name']}: nessun risultato.")
            continue
        if fp3_times:
            with conn:  # sostituisce la FP3 copiata, senza tempi
                conn.execute('DELETE FROM risultati WHERE session_key = ?', (key,))
                conn.execute('DELETE FROM sessioni WHERE session_key = ?', (key,))
        save(conn, session, rows, people, 'copia locale' if key in copies else 'OpenF1')
    complete_races(conn, year)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Salva le classifiche di tutte le sessioni di F1 per le analisi.')
    parser.add_argument('--anni', type=int, nargs='+', default=[2025, 2026], metavar='ANNO',
                        help='Stagioni da scaricare (predefinito: 2025 2026).')
    parser.add_argument('--tempi-fp3', action='store_true',
                        help='Riscarica da OpenF1 le FP3 copiate dal PC, che non hanno i tempi sul giro.')
    args = parser.parse_args(argv)
    with closing(sqlite3.connect(DB)) as conn:
        conn.executescript(SCHEMA)
        for year in sorted(set(args.anni)):
            download(conn, year, args.tempi_fp3)
        print(f'Database: {DB}')
        for row in conn.execute("""
                SELECT anno, sessione, COUNT(DISTINCT session_key), COUNT(*), COUNT(miglior_tempo)
                FROM classifiche GROUP BY 1, 2 ORDER BY 1, MIN(session_key)"""):
            print('{} {:<17} {:>3} sessioni {:>4} risultati {:>4} con miglior tempo'.format(*row))


if __name__ == '__main__':
    main()
