#!/usr/bin/env python
"""Scarica dal server una copia del database del gruppo. Si lancia a mano.

    python utils/download_database.py

La copia viene fatta con il backup di SQLite, quindi è coerente anche a sito
acceso, e viene controllata prima di sostituire ``gruppo.sqlite3``. Il file che
c'era prima finisce in ``.local/database/``. Il server non viene modificato e
niente viene mai caricato dal PC: le modifiche alla copia restano locali.
Se la chiave SSH ha una passphrase, viene chiesta da ``ssh``.
"""

import argparse
import gzip
import os
import shutil
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
PREVIOUS = PROJECT / '.local' / 'database'
# Copia temporanea fatta dall'utente del sito, inviata compressa e poi cancellata.
REMOTE = """runuser -u f1 -- bash -c '
set -euo pipefail
umask 077
folder=$(mktemp -d)
trap "rm -rf $folder" EXIT
sqlite3 /srv/f1/data/gruppo.sqlite3 ".timeout 20000" ".backup $folder/copia"
gzip -c "$folder/copia"
'"""


def fetch(host, target):
    """Scrive in ``target`` la copia decompressa del database del server."""
    packed = target.with_name('copia.gz')
    with packed.open('wb') as out:
        result = subprocess.run(['ssh', host, REMOTE], stdout=out)
    if result.returncode:
        raise SystemExit(f'Copia dal server non riuscita (ssh ha risposto {result.returncode}). Nessun file cambiato.')
    try:
        with gzip.open(packed) as source, target.open('wb') as out:
            shutil.copyfileobj(source, out)
    except (OSError, EOFError) as error:
        raise SystemExit(f'Copia incompleta: {error}. Nessun file cambiato.') from None


def check(path):
    """Rifiuta un file danneggiato o che non è il database del gioco; restituisce un riassunto."""
    try:
        with closing(sqlite3.connect(f'{path.as_uri()}?mode=ro', uri=True)) as conn:
            state = conn.execute('PRAGMA integrity_check').fetchone()[0]
            if state != 'ok':
                raise SystemExit(f'Copia danneggiata: {state}. Nessun file cambiato.')
            return [conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
                    for table in ('auth_user', 'game_prediction')]
    except sqlite3.Error as error:
        raise SystemExit(f'Il file ricevuto non è il database del gioco: {error}. Nessun file cambiato.') from None


def set_aside(path):
    """Conserva il database locale attuale prima di sostituirlo."""
    for suffix in ('-wal', '-journal'):
        if path.with_name(path.name + suffix).exists():
            raise SystemExit(f'{path.name} è in uso: chiudi il sito locale e riprova. Nessun file cambiato.')
    PREVIOUS.mkdir(parents=True, exist_ok=True, mode=0o700)
    saved = PREVIOUS / f'{path.stem}-{datetime.now():%Y%m%d-%H%M%S-%f}.sqlite3'
    shutil.copy2(path, saved)
    saved.chmod(0o600)
    return saved


def main(argv=None):
    parser = argparse.ArgumentParser(description='Scarica dal server una copia del database del gruppo.')
    parser.add_argument('--host', default='f1-hetzner', help='Nome in ~/.ssh/config (predefinito: %(default)s).')
    parser.add_argument('--destinazione', type=Path, default=PROJECT / 'gruppo.sqlite3', metavar='FILE',
                        help='File da scrivere (predefinito: gruppo.sqlite3 nel progetto).')
    args = parser.parse_args(argv)
    target = args.destinazione.expanduser().resolve()
    if not target.parent.is_dir():
        parser.error(f'cartella inesistente: {target.parent}')

    # Stessa cartella della destinazione: la sostituzione finale è un'unica operazione.
    with tempfile.TemporaryDirectory(prefix='.scarico-', dir=target.parent) as folder:
        copy = Path(folder) / 'copia.sqlite3'
        fetch(args.host, copy)
        users, predictions = check(copy)
        copy.chmod(0o600)
        saved = set_aside(target) if target.exists() else None
        os.replace(copy, target)
    print(f'Scaricato {target}: {users} utenti, {predictions} pronostici.')
    if saved:
        print(f'Il file precedente è in {saved}')


if __name__ == '__main__':
    main()
