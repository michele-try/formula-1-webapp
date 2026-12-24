#!/usr/bin/env python
"""Consulta un database SQLite del gioco e gestisce le password degli utenti.

    python scripts/run_read_database.py read_database gruppo.sqlite3 [--tabella T] [--righe N] [--senza-pausa]
    python scripts/run_read_database.py list_users gruppo.sqlite3
    python scripts/run_read_database.py recover_user_password gruppo.sqlite3 [UTENTE]
    python scripts/run_read_database.py recover_user_password gruppo.sqlite3 UTENTE --reset

Il database contiene solo l'hash delle password, da cui non si può risalire al
testo. ``recover_user_password`` mostra perciò la password del file credenziali,
se è ancora quella valida. Con ``--reset`` ne genera una nuova e la stampa.
Solo ``--reset`` scrive nel database.
"""

import argparse
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
CREDENTIALS = PROJECT / '.local' / 'storico-2026-credenziali.json'


def connect(db):
    """Apre in sola lettura: un percorso sbagliato non crea un database vuoto."""
    return closing(sqlite3.connect(f'{db.as_uri()}?mode=ro', uri=True))


def setup_django(settings):
    os.environ['DJANGO_SETTINGS_MODULE'] = settings
    if str(PROJECT) not in sys.path:
        sys.path.insert(0, str(PROJECT))
    import django
    django.setup()


def read_users(db, username=None):
    query = 'SELECT username, password, is_active, last_login FROM auth_user'
    with connect(db) as conn:
        if username is None:
            return conn.execute(f'{query} ORDER BY username').fetchall()
        users = conn.execute(f'{query} WHERE username = ?', (username,)).fetchall()
    if not users:
        raise SystemExit(f'Utente «{username}» non trovato. Usa list_users per l\'elenco.')
    return users


def read_database(args):
    import pandas as pd

    with connect(args.database) as conn:
        tables = [name for name, in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        if args.tabella:
            if args.tabella not in tables:
                raise SystemExit(f'Tabella «{args.tabella}» non trovata. Disponibili: {", ".join(tables)}')
            tables = [args.tabella]
        for position, table in enumerate(tables):
            cursor = conn.execute(f'SELECT * FROM "{table}" LIMIT ?', (args.righe,))
            frame = pd.DataFrame(cursor.fetchall(), columns=[col[0] for col in cursor.description])
            total = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            print(f"\nTabella '{table}': {len(frame)} righe su {total}")
            print(f'Colonne: {", ".join(frame.columns)}')
            if len(frame):
                print(frame.to_string(index=False, max_colwidth=40))
            if not args.senza_pausa and sys.stdin.isatty() and position < len(tables) - 1:
                input('\nPremi Invio per la tabella successiva...')


def list_users(args):
    for username, _, active, last_login in read_users(args.database):
        state = 'attivo' if active else 'disattivato'
        print(f'{username:<20} {state:<12} ultimo accesso (UTC): {(last_login or "mai")[:16]}')


def saved_credentials(path):
    if not path.is_file():
        print(f'File credenziali non trovato: {path}', file=sys.stderr)
        return {}
    try:
        saved = json.loads(path.read_text())
    except (OSError, ValueError) as error:
        raise SystemExit(f'File credenziali illeggibile: {path} ({error})') from None
    if not isinstance(saved, dict):
        raise SystemExit(f'File credenziali non valido: {path} deve associare utenti e password.')
    return saved


def recover_user_password(args):
    users = read_users(args.database, args.utente)
    if args.reset:
        # Le impostazioni del tunnel rifiutano i database demo.
        os.environ['F1_GRUPPO_DB'] = str(args.database)
        from django.core.exceptions import ImproperlyConfigured
        from django.core.management import CommandError, call_command
        from django.db import Error as DatabaseError
        try:
            setup_django('config.settings_tunnel')
            call_command('giocatori', 'reimposta', args.utente)
            from django.contrib.auth import get_user_model
            from game.services import user_leagues
            user = get_user_model().objects.get(username=args.utente)
            if not user.is_active:
                print('Attenzione: l\'account è disattivato e non può accedere. '
                      'Per riattivarlo usa «manage.py giocatori aggiungi».')
            elif not user_leagues(user).exists():
                print('Attenzione: l\'account non fa parte di alcuna lega. '
                      'Può accedere solo per chiedere di entrare.')
        except (CommandError, ImproperlyConfigured) as error:
            raise SystemExit(str(error)) from None
        except DatabaseError as error:
            raise SystemExit(f'Errore SQLite su {args.database.name}: {error}') from None
        return

    setup_django('config.settings')
    from django.contrib.auth.hashers import check_password

    saved = saved_credentials(args.credenziali)
    missing = False
    print(f'{"UTENTE":<20} PASSWORD')
    for username, encoded, _, _ in users:
        password = saved.get(username)
        # Il file può essere superato: si mostra solo ciò che permette di accedere.
        if isinstance(password, str) and check_password(password, encoded):
            print(f'{username:<20} {password}')
        else:
            missing = True
            print(f'{username:<20} (non recuperabile)')
    if missing:
        print('\nNon recuperabile: il database conserva solo l\'hash e nel file credenziali non c\'è '
              'una password valida.\nPer generarne una nuova: '
              f'recover_user_password {args.database.name} UTENTE --reset')


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description='Consulta un database SQLite del gioco e gestisce le password degli utenti.')
    commands = parser.add_subparsers(dest='comando', required=True, metavar='comando')

    def add_command(function, description):
        command = commands.add_parser(function.__name__, help=description, description=description)
        command.add_argument('database', type=Path, help='File SQLite, ad esempio gruppo.sqlite3.')
        command.set_defaults(function=function)
        return command

    read = add_command(read_database, 'Stampa il contenuto delle tabelle.')
    read.add_argument('--tabella', help='Mostra solo questa tabella.')
    read.add_argument('--righe', type=int, default=5, metavar='N',
                      help='Righe per tabella (predefinito: %(default)s; -1 per tutte).')
    read.add_argument('--senza-pausa', action='store_true', help='Non aspetta Invio fra le tabelle.')

    add_command(list_users, 'Elenca gli utenti, senza password.')

    recover = add_command(recover_user_password, 'Stampa nome utente e password, o ne genera una nuova.')
    recover.add_argument('utente', nargs='?', help='Nome utente (predefinito: tutti).')
    recover.add_argument('--reset', action='store_true',
                         help="Genera e stampa una nuova password per UTENTE. La vecchia smette di "
                              "funzionare e le sessioni aperte vengono chiuse.")
    recover.add_argument('--credenziali', type=Path, default=CREDENTIALS, metavar='FILE',
                         help='File JSON {utente: password} (predefinito: '
                              '.local/storico-2026-credenziali.json).')

    args = parser.parse_args(argv)
    if getattr(args, 'reset', False) and not args.utente:
        recover.error('--reset richiede il nome UTENTE.')
    args.database = args.database.expanduser().resolve()
    if not args.database.is_file():
        parser.error(f'database non trovato: {args.database}')
    return args


def main(argv=None):
    args = parse_args(argv)
    try:
        args.function(args)
    except sqlite3.Error as error:
        raise SystemExit(f'Errore SQLite su {args.database.name}: {error}') from None


if __name__ == '__main__':
    main()
