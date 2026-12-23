import secrets
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone

from game.models import League, Membership, Season, SeasonMembership
from game.services import enroll_managers

DEFAULT_GROUP = 'Tra amici'
# Credenziali pubbliche del comando demo: la loro presenza indica un database demo.
DEMO_CREDENTIALS = {'ada': 'monza25', 'bruno': 'monaco15'}
# Minuscole e cifre senza caratteri ambigui (0/o, 1/l/i): facili da digitare
# sul telefono. 16 simboli da 31 possibili: circa 79 bit.
ALPHABET = 'abcdefghjkmnpqrstuvwxyz23456789'


def new_password(user=None):
    while True:
        password = '-'.join(
            ''.join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(4)
        )
        try:
            validate_password(password, user)
        except ValidationError:
            continue
        return password


def demo_database_reason():
    """Motivo per cui il database in uso è un database demo, oppure ``None``."""
    name = connection.settings_dict['NAME']
    if connection.vendor == 'sqlite' and str(name) and not str(name).startswith('file:'):
        if Path(str(name)).name.lower().startswith('demo'):
            return f'il nome {Path(str(name)).name} è riservato ai database demo'
    if get_user_model()._meta.db_table not in connection.introspection.table_names():
        return None
    users = get_user_model().objects.filter(username__in=DEMO_CREDENTIALS)
    for user in users:
        if user.check_password(DEMO_CREDENTIALS[user.username]):
            return f"contiene l'account dimostrativo {user.username} con la password pubblica"
    return None


def default_season_year():
    today = timezone.localdate()
    # A dicembre il campionato è concluso: si prepara quello dell'anno dopo.
    return today.year + 1 if today.month == 12 else today.year


class Command(BaseCommand):
    help = ('Gestisce gli iscritti al gruppo della partita vera. '
            'Le password generate sono stampate una sola volta.')

    def add_arguments(self, parser):
        actions = parser.add_subparsers(dest='azione', required=True, metavar='azione')
        add = actions.add_parser(
            'aggiungi', help="Iscrive un giocatore (o aggiorna l'iscrizione esistente).")
        add.add_argument('username')
        role = add.add_mutually_exclusive_group()
        role.add_argument('--gestore', action='store_true', dest='gestore', default=None,
                          help='Può chiudere le votazioni e pubblicare i risultati.')
        role.add_argument('--giocatore', action='store_false', dest='gestore',
                          help='Toglie il ruolo di gestore.')
        add.add_argument('--gruppo', default=DEFAULT_GROUP,
                         help='Nome del gruppo se non ne esiste ancora uno (predefinito: %(default)s).')
        add.add_argument('--stagione', type=int, default=None,
                         help="Anno della stagione se non c'è una stagione aperta "
                              '(predefinito: anno corrente, a dicembre il successivo).')
        reset = actions.add_parser(
            'reimposta', help='Genera una nuova password per un iscritto.')
        reset.add_argument('username')
        off = actions.add_parser(
            'disattiva', help="Toglie l'accesso a un iscritto senza cancellarne i voti.")
        off.add_argument('username')
        actions.add_parser('elenco', help='Elenca gli iscritti (senza password).')

    def handle(self, *args, **options):
        reason = demo_database_reason()
        if reason:
            raise CommandError(f'Database demo rifiutato: {reason}. '
                               'Usa le impostazioni del gruppo (config.settings_tunnel).')
        action = options['azione']
        if action == 'elenco':
            return self.list_members()
        with transaction.atomic():
            if action == 'aggiungi':
                self.add(options)
            elif action == 'reimposta':
                self.reset(options['username'])
            else:
                self.deactivate(options['username'])

    def group(self, name=DEFAULT_GROUP, create=False):
        league = League.objects.order_by('pk').first()
        if league is None and create:
            league = League.objects.create(name=name)
            self.stdout.write(f'Creato il gruppo «{league.name}».')
        if league is None:
            raise CommandError('Nessun gruppo: iscrivi prima un giocatore con «aggiungi».')
        return league

    def ensure_season(self, year):
        if not Season.objects.filter(archived=False).exists():
            season = Season.objects.create(year=year or default_season_year())
            enroll_managers(season)
            self.stdout.write(f'Creata la stagione {season.year}.')

    def membership(self, username):
        try:
            return Membership.objects.select_related('user').get(
                league=self.group(), user__username=username)
        except Membership.DoesNotExist:
            raise CommandError(f'{username} non è iscritto al gruppo.') from None

    def add(self, options):
        User = get_user_model()
        username = options['username']
        try:
            User.username_validator(username)
        except ValidationError as error:
            raise CommandError(f'Nome utente non valido: {" ".join(error.messages)}') from None
        league = self.group(options['gruppo'], create=True)
        self.ensure_season(options['stagione'])
        user = User.objects.filter(username=username).first()
        password = None
        if user is None:
            user = User(username=username)
            password = new_password(user)
            user.set_password(password)
            user.save()
        elif not user.is_active:
            user.is_active = True
            user.save(update_fields=['is_active'])
        member, created = Membership.objects.get_or_create(
            user=user, league=league, defaults={'manager': bool(options['gestore'])})
        changed = []
        if member.historical_only:
            member.historical_only = False
            changed.append('historical_only')
            password = new_password(user)
            user.set_password(password)
            user.save(update_fields=['password'])
        if not member.active:
            member.active = True
            changed.append('active')
        if options['gestore'] is not None and member.manager != options['gestore']:
            member.manager = options['gestore']
            changed.append('manager')
        if changed:
            member.save(update_fields=changed)
        if member.manager:
            for season in Season.objects.filter(archived=False):
                SeasonMembership.objects.update_or_create(member=member, season=season, defaults={'active': True})
        role = 'gestore' if member.manager else 'giocatore'
        if password:
            self.stdout.write(f'Iscritto {username} come {role}.')
            self.stdout.write(f'Password (mostrata solo ora): {password}')
        else:
            state = 'iscritto' if created else ('aggiornato' if changed else 'già iscritto')
            self.stdout.write(f'{username} {state} come {role}. Password invariata: '
                              'usa «reimposta» per generarne una nuova.')

    def reset(self, username):
        member = self.membership(username)
        if member.historical_only:
            raise CommandError('Iscritto solo nello storico: usa «aggiungi» per abilitarne l’accesso.')
        user = member.user
        password = new_password(user)
        while user.check_password(password):  # praticamente impossibile, ma esplicito
            password = new_password(user)
        user.set_password(password)
        user.save(update_fields=['password'])
        self.stdout.write(f'Nuova password per {username} (mostrata solo ora): {password}')
        self.stdout.write('Le sessioni aperte con la vecchia password non sono più valide.')

    def deactivate(self, username):
        member = self.membership(username)
        member.active = False
        member.save(update_fields=['active'])
        self.stdout.write(f'{username} non può più accedere; voti e punti restano.')

    def list_members(self):
        league = League.objects.order_by('pk').first()
        if league is None:
            self.stdout.write('Nessun gruppo ancora creato.')
            return
        season = Season.objects.filter(archived=False).order_by(F('year').desc(nulls_last=True), 'pk').first()
        self.stdout.write(f'Gruppo «{league.name}», stagione '
                          f'{season.selector if season else "non ancora creata"}')
        members = (Membership.objects.filter(league=league)
                   .select_related('user').order_by('user__username'))
        for member in members:
            role = 'gestore' if member.manager else 'giocatore'
            state = 'attivo' if member.active and member.user.is_active else 'disattivato'
            if member.historical_only:
                state = 'solo storico'
            last = member.user.last_login
            seen = timezone.localtime(last).strftime('%Y-%m-%d %H:%M') if last else 'mai'
            self.stdout.write(f'- {member.user.username}: {role}, {state}, ultimo accesso {seen}')
        if not members:
            self.stdout.write('Nessun iscritto.')
