"""Importa una stagione già calcolata preservando i riferimenti del gruppo."""
import json
import sqlite3
from contextlib import closing
from datetime import timezone
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import identify_hasher, is_password_usable
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, connection, models, transaction
from django.utils import timezone as django_timezone

from game import models as m
from game.services import recalculate


def rows(source, model, where='', parameters=()):
    fields = model._meta.concrete_fields
    columns = ', '.join(f'"{field.column}"' for field in fields)
    sql = f'SELECT {columns} FROM "{model._meta.db_table}" {where} ORDER BY "{model._meta.pk.column}"'
    for row in source.execute(sql, parameters):
        data = {}
        for field, value in zip(fields, row, strict=True):
            if value is not None and not field.is_relation:
                value = field.to_python(value)
                if isinstance(field, models.DateTimeField) and django_timezone.is_naive(value):
                    value = django_timezone.make_aware(value, timezone.utc)
            data[field.attname] = value
        yield data


def read_mapping(path):
    try:
        mapping = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise CommandError('File mappa JSON non leggibile.') from error
    if (not isinstance(mapping, dict) or not mapping
            or not all(isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip()
                       for k, v in mapping.items())
            or len({name.casefold() for name in mapping.values()}) != len(mapping)):
        raise CommandError('La mappa deve associare ogni utente storico a un nome utente distinto.')
    return mapping


def members(source, league, mapping, create_accounts, enable_historical):
    User = get_user_model()
    source_leagues = list(rows(source, m.League))
    if len(source_leagues) != 1:
        raise CommandError('Lo storico deve contenere un solo gruppo.')
    # Legge soltanto ID e nomi utente per preparare l'associazione.
    users = dict(source.execute(f'SELECT id, username FROM "{User._meta.db_table}"'))
    memberships = list(source.execute(
        f'SELECT id, user_id, league_id, manager FROM "{m.Membership._meta.db_table}"'))
    if any(group_id != source_leagues[0]['id'] for _, _, group_id, _ in memberships):
        raise CommandError('Lo storico contiene iscrizioni a gruppi diversi.')
    names = {users[user_id] for _, user_id, _, _ in memberships}
    if names != set(mapping):
        raise CommandError('La mappa deve coprire esattamente tutti gli iscritti storici, incluso il gestore.')
    result = {}
    for member_id, user_id, _, historical_manager in memberships:
        username = mapping[users[user_id]]
        user = User.objects.filter(username=username).first()
        if user is None:
            if not create_accounts:
                raise CommandError('La mappa contiene account assenti: serve --crea-account.')
            if any(name.casefold() == username.casefold()
                   for name in User.objects.values_list('username', flat=True)):
                raise CommandError('Un nome di destinazione differisce da un account esistente solo per maiuscole e minuscole.')
            user = User(username=username)
            enable_account = enable_historical and not historical_manager
            if enable_account:
                # La password iniziale è già stata consegnata al proprietario.
                # Trasferiamo il solo hash, mai la password in chiaro.
                encoded, = source.execute(
                    f'SELECT password FROM "{User._meta.db_table}" WHERE id=?', (user_id,),
                ).fetchone()
                if not is_password_usable(encoded):
                    raise CommandError('Un account storico da abilitare non ha una password utilizzabile.')
                identify_hasher(encoded)
                user.password = encoded
            else:
                user.set_unusable_password()
            user.full_clean()
            user.save()
            membership = m.Membership.objects.create(
                user=user, league=league, historical_only=not enable_account,
            )
        else:
            membership = m.Membership.objects.filter(user=user, league=league).first()
            if membership is None:
                raise CommandError('Un account di destinazione non appartiene al gruppo.')
            if not (membership.active and user.is_active):
                raise CommandError('Un account di destinazione è inattivo: verificare la mappa.')
        result[member_id] = membership.pk
    return result


def copy_record(model, row, foreign_keys=(), **overrides):
    data = dict(row)
    source_id = data.pop(model._meta.pk.attname)
    for field, mapping in foreign_keys:
        source_fk = data[field]
        if source_fk is not None:
            data[field] = mapping[source_fk]
    data.update(overrides)
    obj = model.objects.create(**data)
    return source_id, obj.pk


@transaction.atomic
def merge(source, mapping, create_accounts=False, dry_run=False, enable_historical=False):
    if m.Season.objects.filter(year=2026).exists():
        raise CommandError('La stagione 2026 è già presente: importazione rifiutata.')
    leagues = list(m.League.objects.select_for_update())
    if len(leagues) != 1:
        raise CommandError('Il database di destinazione deve avere un solo gruppo.')
    # Serve solo l'anno: le copie 2026 precedenti alla migrazione dei
    # regolamenti non contengono ancora la nuova colonna scoring_rules.
    source_seasons = list(source.execute('SELECT year FROM game_season'))
    if source_seasons != [(2026,)]:
        raise CommandError('La sorgente deve contenere soltanto la stagione 2026.')
    season = m.Season.objects.create(year=2026, archived=True, scoring_rules='2026')
    member_map = members(source, leagues[0], mapping, create_accounts, enable_historical)
    driver_map = {}
    for row in rows(source, m.Driver):
        driver, _ = m.Driver.objects.get_or_create(code=row['code'], defaults={
            'name': row['name'], 'short_name': row['short_name'],
        })
        driver_map[row['id']] = driver.pk
    team_map = {}
    for row in rows(source, m.Team):
        team, _ = m.Team.objects.get_or_create(name=row['name'], defaults={'color': row['color']})
        team_map[row['id']] = team.pk
    weekend_map = dict(copy_record(m.Weekend, row, season_id=season.pk)
                       for row in rows(source, m.Weekend))
    if not weekend_map:
        raise CommandError('La stagione storica non contiene GP.')
    window_map = dict(copy_record(m.VotingWindow, row) for row in rows(source, m.VotingWindow))
    session_map = dict(copy_record(m.Session, row, [('weekend_id', weekend_map), ('window_id', window_map)])
                       for row in rows(source, m.Session))
    if m.Session.objects.filter(weekend__season=season).count() != len(weekend_map) * 2:
        raise CommandError('La stagione storica contiene GP incompleti.')
    for session in m.Session.objects.filter(weekend__season=season).select_related('window'):
        if not session.window.deadline or session.window.deadline > django_timezone.now():
            raise CommandError('La stagione storica contiene una sessione non chiusa.')
    entry_rows = list(rows(source, m.SessionEntry))
    entry_map = dict(copy_record(m.SessionEntry, row, [('session_id', session_map), ('driver_id', driver_map),
                                                       ('team_id', team_map)], replaces_id=None)
                     for row in entry_rows)
    for row in entry_rows:
        if row['replaces_id'] is not None:
            m.SessionEntry.objects.filter(pk=entry_map[row['id']]).update(replaces_id=entry_map[row['replaces_id']])
    prediction_map = dict(copy_record(m.Prediction, row, [('session_id', session_map), ('member_id', member_map)])
                          for row in rows(source, m.Prediction))
    m.SeasonMembership.objects.bulk_create([
        m.SeasonMembership(season=season, member_id=member_id)
        for member_id in m.Prediction.objects.filter(session__weekend__season=season)
        .values_list('member_id', flat=True).distinct()
    ])
    revision_map = dict(copy_record(m.Revision, row, [('prediction_id', prediction_map)])
                        for row in rows(source, m.Revision))
    for row in rows(source, m.Pick):
        copy_record(m.Pick, row, [('revision_id', revision_map), ('entry_id', entry_map)])
    version_map = {}
    for row in rows(source, m.ResultVersion):
        old, new = copy_record(m.ResultVersion, row, [('session_id', session_map), ('author_id', member_map)])
        version_map[old] = new
        m.ResultVersion.objects.filter(pk=new).update(published_at=row['published_at'])
    for row in rows(source, m.SessionResult):
        copy_record(m.SessionResult, row, [('version_id', version_map), ('entry_id', entry_map)])
    if m.Session.objects.filter(weekend__season=season, cancelled=False).exclude(
            resultversion__official=True).exists():
        raise CommandError('La stagione storica contiene una sessione in attesa di risultato.')
    expected = {prediction_map[row['prediction_id']]: (row['base'], row['podium_bonus'], row['combined_bonus'])
                for row in rows(source, m.SessionScore)}
    for weekend in m.Weekend.objects.filter(season=season):
        recalculate(weekend)
    actual = {pk: (base, podium, combined) for pk, base, podium, combined in
              m.SessionScore.objects.filter(prediction__session__weekend__season=season).values_list(
                  'prediction_id', 'base', 'podium_bonus', 'combined_bonus')}
    if actual != expected:
        raise CommandError('I punteggi ricalcolati non coincidono con lo storico: importazione annullata.')
    if dry_run:
        transaction.set_rollback(True)
    return len(weekend_map), len(prediction_map), sum(sum(score) for score in actual.values())


class Command(BaseCommand):
    help = 'Unisce uno storico SQLite 2026 al gruppo esistente, con associazioni esplicite degli account.'

    def add_arguments(self, parser):
        parser.add_argument('source', type=Path, help='Database SQLite dello storico 2026.')
        parser.add_argument('--mappa', type=Path, help='JSON con nomi utente storico -> destinazione.')
        parser.add_argument('--inventario', action='store_true', help='Elenca soltanto i nomi utente locali per preparare la mappa.')
        parser.add_argument('--crea-account', action='store_true', help='Crea gli account mancanti con password inutilizzabile.')
        parser.add_argument('--abilita-storici', action='store_true',
                            help='Abilita i nuovi giocatori con le password storiche già distribuite; esclude i gestori storici.')
        parser.add_argument('--dry-run', action='store_true', help='Verifica completa con rollback.')

    def handle(self, *args, source, mappa, inventario, crea_account, dry_run, abilita_storici, **kwargs):
        if not source.is_file():
            raise CommandError('File storico non trovato.')
        if connection.vendor == 'sqlite':
            dest = Path(str(connection.settings_dict['NAME']))
            if dest.is_file() and source.samefile(dest):
                raise CommandError('Il database di origine coincide con quello di destinazione.')
        if not inventario and mappa is None:
            raise CommandError('Specifica --mappa oppure --inventario.')
        if abilita_storici and not crea_account:
            raise CommandError('--abilita-storici richiede --crea-account.')
        try:
            with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True)) as historical:
                historical.execute('BEGIN')
                if inventario:
                    table = get_user_model()._meta.db_table
                    usernames = historical.execute(
                        f'SELECT u.username FROM "{table}" u JOIN game_membership m ON u.id=m.user_id ORDER BY u.username')
                    self.stdout.write('Utenti storici: ' + ', '.join(name for name, in usernames))
                    self.stdout.write('Utenti del gruppo: ' + ', '.join(m.Membership.objects.order_by('user__username').values_list('user__username', flat=True)))
                    return
                mapping = read_mapping(mappa)
                if historical.execute('PRAGMA foreign_key_check').fetchone():
                    raise CommandError('Il database storico ha riferimenti non validi.')
                weekends, predictions, points = merge(historical, mapping, crea_account, dry_run, abilita_storici)
        except (sqlite3.Error, IntegrityError, KeyError, ValueError, ValidationError) as error:
            raise CommandError('Importazione annullata: schema o dati incompatibili.') from error
        self.stdout.write(f'{weekends} GP, {predictions} pronostici, {points} punti verificati. '
                          + ('Simulazione con rollback.' if dry_run else 'Storico 2026 importato.'))
