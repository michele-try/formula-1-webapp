import json
import os
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from game.history_import import (
    MANAGER, HistoryImportError, import_history, read_workbook, refusal,
)
from game.management.commands.giocatori import new_password
from game.models import League, Season

CREDENTIALS = Path(settings.BASE_DIR) / '.local' / 'storico-2026-credenziali.json'


def target_refusal():
    return refusal(connection.vendor, connection.settings_dict['NAME'],
                   os.environ.get('DEMO_SQLITE_PATH'), settings.BASE_DIR)


def write_credentials(path, passwords):
    """Salva le password con permessi 0600, sostituendo un file precedente."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(descriptor, 0o600)
    with os.fdopen(descriptor, 'w') as out:
        json.dump(passwords, out, indent=1)


def saved_passwords(path, names):
    """Password già consegnate, se il file esiste e contiene esattamente questi giocatori.

    Così una rigenerazione del database non obbliga a distribuire password nuove.
    In ogni altro caso (file assente, illeggibile o con altri giocatori) restituisce None.
    """
    try:
        saved = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if (not isinstance(saved, dict) or set(saved) != set(names)
            or not all(isinstance(v, str) and v for v in saved.values())):
        return None
    return {name: saved[name] for name in names}


class Command(BaseCommand):
    help = ('Crea su un database SQLite vuoto, indicato con DEMO_SQLITE_PATH, lo storico 2026 '
            'del gruppo letto dal workbook. Riusa le password del file credenziali se contiene '
            'gli stessi giocatori; altrimenti le genera e le stampa una volta.')

    def add_arguments(self, parser):
        parser.add_argument('workbook', type=Path, help='Percorso del file .xlsm del gruppo.')
        parser.add_argument('--credenziali', type=Path, default=CREDENTIALS,
                            help='File JSON delle password (permessi 0600), riusato se esiste con gli stessi giocatori.')

    def handle(self, *args, workbook, credenziali, **kwargs):
        reason = target_refusal()
        if reason:
            raise CommandError(f'Database rifiutato: {reason}. Nessun dato scritto.')
        if get_user_model()._meta.db_table not in connection.introspection.table_names():
            raise CommandError('Database senza tabelle: eseguire prima migrate.')
        if League.objects.exists() or get_user_model().objects.exists() or Season.objects.exists():
            raise CommandError('Database già inizializzato. Dati lasciati invariati.')
        if not workbook.is_file():
            raise CommandError(f'Workbook non trovato: {workbook}')
        try:
            data = read_workbook(workbook)
            passwords = saved_passwords(credenziali, data['names'])
            reused = passwords is not None
            if not reused:
                passwords = {name: new_password() for name in data['names']}
            summary = import_history(data, passwords)
        except HistoryImportError as error:
            raise CommandError(f'Importazione annullata: {error}') from None
        if reused:
            os.chmod(credenziali, 0o600)
        else:
            write_credentials(credenziali, passwords)

        out = self.stdout.write
        out(f"Storico {summary['season'].year} importato in {Path(connection.settings_dict['NAME']).name}.")
        out(f"Giocatori {summary['players']} più {MANAGER[0]} (gestione, nessun voto). "
            f"GP {summary['weekends']}, sessioni {summary['sessions']} "
            f"(chiuse {summary['closed']}, con esito {summary['official']}, "
            f"annullate {summary['cancelled']}, in attesa {summary['pending']}).")
        out(f"Pronostici {summary['predictions']}, scelte {summary['picks']}, "
            f"risultati {summary['results']}, iscrizioni {summary['entries']} "
            f"(non partecipanti votati {summary['withdrawn']}), doppioni storici {summary['duplicates']}.")
        out(f"Totali verificati con il foglio: {summary['comparisons']} confronti, nessuna differenza.")
        out(f"Invii con orario {summary['timed']}/{summary['sent']}: l'anticipo del voto resta senza dati.")
        if summary['fallback']:
            out(f"GP senza orari OpenF1, chiusure convenzionali a mezzogiorno UTC: {summary['fallback']}.")
        if summary['sheet_cancelled']:
            out('Annullate perché senza esito né voti nel foglio (non disputate): '
                + ', '.join(summary['sheet_cancelled']) + '.')
        if summary['openf1_mismatch']:
            out('Annullate per OpenF1 ma con dati nel foglio (importate dal foglio): '
                + ', '.join(summary['openf1_mismatch']) + '.')
        if reused:
            out(f"Password degli amici riutilizzate da {credenziali} (file invariato, "
                f"non ristampate). Gestione: {MANAGER[0]}: {MANAGER[1]}")
            return
        out(f"Credenziali salvate in {credenziali} (0600). Password, mostrate solo ora:")
        for name, password in passwords.items():
            out(f'  {name}: {password}')
        out(f'  {MANAGER[0]}: {MANAGER[1]}')
