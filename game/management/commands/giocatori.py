import secrets
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone

from game.models import JoinRequest, League, Membership, Season, SeasonMembership
from game.services import MAX_LEAGUES, at_league_limit, enroll_managers, is_historical_account, lock_user, user_leagues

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
    help = ('Gestisce gli iscritti alla prima lega della partita vera. Le altre leghe si gestiscono '
            'dal sito; solo «reimposta» vale per gli account di qualsiasi lega. '
            'Le password generate sono stampate una sola volta.')

    def add_arguments(self, parser):
        actions = parser.add_subparsers(dest='azione', required=True, metavar='azione')
        add = actions.add_parser(
            'aggiungi', help="Iscrive un giocatore alla prima lega (o aggiorna l'iscrizione esistente).")
        add.add_argument('username')
        role = add.add_mutually_exclusive_group()
        role.add_argument('--gestore', action='store_true', dest='gestore', default=None,
                          help='Può chiudere le votazioni e pubblicare i risultati.')
        role.add_argument('--giocatore', action='store_false', dest='gestore',
                          help='Toglie il ruolo di gestore.')
        role.add_argument('--in-attesa', action='store_true', dest='in_attesa',
                          help="Crea solo l'account: sarà il giocatore a chiedere di entrare e "
                               'il gestore della lega ad accettarlo dal sito.')
        add.add_argument('--gruppo', default=DEFAULT_GROUP,
                         help='Nome del gruppo se non ne esiste ancora uno (predefinito: %(default)s).')
        add.add_argument('--stagione', type=int, default=None,
                         help="Anno della stagione se non c'è una stagione aperta "
                              '(predefinito: anno corrente, a dicembre il successivo).')
        reset = actions.add_parser(
            'reimposta', help='Genera una nuova password per un account, di qualsiasi lega o di nessuna.')
        reset.add_argument('username')
        off = actions.add_parser(
            'disattiva', help='Toglie un iscritto dalla prima lega senza cancellarne i voti, come la rimozione '
                              'dal sito. Senza altre leghe può accedere solo per chiedere di entrare.')
        off.add_argument('username')
        owner = actions.add_parser(
            'proprietario', help='Nomina il gestore della prima lega, che accetta e rimuove gli iscritti. '
                                 'Non cambia chi chiude i voti e pubblica i risultati.')
        owner.add_argument('username')
        actions.add_parser('elenco', help='Elenca gli iscritti alla prima lega (senza password).')

    def handle(self, *args, **options):
        reason = demo_database_reason()
        if reason:
            raise CommandError(f'Database demo rifiutato: {reason}. '
                               'Usa le impostazioni del gruppo (config.settings_tunnel).')
        action = options['azione']
        if action == 'elenco':
            return self.list_members()
        with transaction.atomic():
            if action == 'aggiungi' and options['in_attesa']:
                self.add_account(options['username'])
            elif action == 'aggiungi':
                self.add(options)
            elif action == 'reimposta':
                self.reset(options['username'])
            elif action == 'proprietario':
                self.set_owner(options['username'])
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
            return Membership.objects.select_related('user', 'league').get(
                league=self.group(), user__username=username)
        except Membership.DoesNotExist:
            raise CommandError(f'{username} non è iscritto al gruppo.') from None

    def validate_username(self, username):
        try:
            get_user_model().username_validator(username)
        except ValidationError as error:
            raise CommandError(f'Nome utente non valido: {" ".join(error.messages)}') from None

    def add_account(self, username):
        self.validate_username(username)
        league = self.group()
        User = get_user_model()
        if User.objects.filter(username=username).exists():
            raise CommandError(f'{username} ha già un account.')
        user = User(username=username)
        password = new_password(user)
        user.set_password(password)
        user.save()
        self.stdout.write(f'Creato l’account {username}, fuori dalla lega «{league.name}» finché '
                          'il gestore non accetta la sua richiesta.')
        self.stdout.write(f'Password (mostrata solo ora): {password}')

    def add(self, options):
        User = get_user_model()
        username = options['username']
        self.validate_username(username)
        new_group = not League.objects.exists()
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
        # Stesso limite del sito, con gli stessi blocchi: lega, poi account.
        League.objects.select_for_update().get(pk=league.pk)
        lock_user(user)
        if at_league_limit(user) and not Membership.objects.filter(
            user=user, league=league, active=True, historical_only=False,
        ).exists():
            raise CommandError(f'{username} fa già parte di {MAX_LEAGUES} leghe, il massimo per ogni utente.')
        member, created = Membership.objects.get_or_create(
            user=user, league=league, defaults={'manager': bool(options['gestore'])})
        JoinRequest.objects.filter(user=user, league=league).delete()
        if new_group:
            league.owner = user
            league.save(update_fields=['owner'])
            self.stdout.write(f'{username} è il gestore della lega.')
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
        user = get_user_model().objects.filter(username=username).first()
        if user is None:
            raise CommandError(f'{username} non ha un account.')
        if is_historical_account(user):
            raise CommandError('Iscritto solo nello storico: usa «aggiungi» per abilitarne l’accesso.')
        password = new_password(user)
        while user.check_password(password):  # praticamente impossibile, ma esplicito
            password = new_password(user)
        user.set_password(password)
        user.save(update_fields=['password'])
        self.stdout.write(f'Nuova password per {username} (mostrata solo ora): {password}')
        self.stdout.write('Le sessioni aperte con la vecchia password non sono più valide.')

    def deactivate(self, username):
        member = self.membership(username)
        if member.league.owner_id == member.user_id:
            raise CommandError(f'{username} è il gestore della lega: prima nominane un altro con «proprietario».')
        member.active = False
        member.save(update_fields=['active'])
        self.stdout.write(f'{username} non è più nella lega; voti e punti restano.')
        if member.user.is_active and not member.historical_only:
            if user_leagues(member.user).exists():
                self.stdout.write('Può ancora accedere alle altre leghe di cui fa parte.')
            else:
                self.stdout.write('Può ancora accedere, ma solo per chiedere di rientrare.')

    def set_owner(self, username):
        member = self.membership(username)
        if not member.active or member.historical_only or not member.user.is_active:
            raise CommandError(f'{username} non è un iscritto attivo: usa prima «aggiungi».')
        league = member.league
        league.owner = member.user
        league.save(update_fields=['owner'])
        self.stdout.write(f'{username} è il gestore della lega «{league.name}».')

    def list_members(self):
        league = League.objects.order_by('pk').first()
        if league is None:
            self.stdout.write('Nessun gruppo ancora creato.')
            return
        season = Season.objects.filter(archived=False).order_by(F('year').desc(nulls_last=True), 'pk').first()
        self.stdout.write(f'Gruppo «{league.name}», stagione '
                          f'{season.selector if season else "non ancora creata"}')
        self.stdout.write(f'Gestore della lega: {league.owner.username if league.owner else "non assegnato"}')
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
