"""Operazioni di gioco. Le scritture sulle finestre dello stesso GP sono serializzate."""
import re
import unicodedata
from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F, OuterRef, ProtectedError, Q, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.utils.translation import gettext

from .models import (
    Driver, GridPosition, JoinRequest, League, Membership, Pick, Prediction, ResultVersion, Revision, Season, SeasonMembership, Session, SessionEntry,
    SessionResult, SessionScore, VotingWindow, Weekend,
)
from .scoring import DEFAULT_RULES, RULES, position_gain, score_session

POINTS = RULES[DEFAULT_RULES].points
TEST_CLOSE_DELAY = timedelta(minutes=1)
# Leghe di cui un utente può far parte, comprese quelle che gestisce.
# Caratteri che non si vedono ma non rientrano nelle categorie di controllo Unicode.
INVISIBLE = re.compile('[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0\U000e0100-\U000e01ef]')
MAX_LEAGUES = 5
SLOTS = {'pole': ('pole',), 'race': ('P1', 'P2', 'P3')}


def counted_revisions():
    """Versioni che contano: per ogni pronostico l'ultima accettata prima del limite effettivo.

    Regola unica per punteggi, pagina del weekend e statistiche (game_rules,
    procedura operativa punto 3). Conta l'ultima versione con
    `apertura <= submitted_at < limite`, dove il limite è la chiusura manuale se
    registrata, altrimenti quella prevista. Se il limite viene anticipato dopo gli
    invii, le versioni successive perdono validità e si recupera la precedente;
    senza versioni valide il pronostico è assente. Gli invii storici senza ora e
    i limiti non registrati (stagioni importate) non escludono nulla.
    Restituisce un queryset filtrabile dal chiamante.
    """
    window = 'prediction__session__window__'
    deadline = Coalesce(F(f'{window}closed_at'), F(f'{window}closes_at'))
    in_window = Q(submitted_at__isnull=True) | (
        (Q(**{f'{window}opens_at__isnull': True})
         | Q(**{f'{window}opens_at__lte': F('submitted_at')}))
        & (Q(**{f'{window}closed_at__isnull': True, f'{window}closes_at__isnull': True})
           | Q(submitted_at__lt=deadline))
    )
    latest = Revision.objects.filter(in_window, prediction=OuterRef('prediction')).order_by(
        F('submitted_at').desc(nulls_last=True), '-pk',
    ).values('pk')[:1]
    return Revision.objects.filter(pk=Subquery(latest))


def lock_active_member(member):
    # Solo l'iscrizione: bloccare anche l'account violerebbe l'ordine comune delle leghe.
    active = Membership.objects.select_for_update(of=('self',)).filter(
        pk=member.pk, user_id=member.user_id, league_id=member.league_id,
        active=True, user__is_active=True, historical_only=False,
    ).first()
    if active is None:
        raise PermissionDenied
    return active


# Leghe: ordine comune dei blocchi. Prima le leghe in ordine di pk (la prima fa anche da
# blocco unico per i nomi), poi l'iscrizione di chi agisce, poi l'account di cui cambiano
# le leghe, infine la sua iscrizione. Il blocco sull'account serializza le operazioni
# contemporanee su leghe diverse, così il limite di leghe non si supera.
# L'eliminazione blocca anche le stagioni, dopo la lega e prima delle iscrizioni: voti e
# risultati partono dalla stagione, quindi l'ordine resta comune anche con loro.

def is_historical_account(user):
    """Account importato solo per conservare i pronostici: non può accedere."""
    memberships = list(Membership.objects.filter(user=user).values_list('historical_only', flat=True))
    return bool(memberships) and all(memberships)


def lock_user(user):
    locked = get_user_model().objects.select_for_update().filter(pk=user.pk, is_active=True).first()
    if locked is None:
        raise PermissionDenied
    return locked


def user_leagues(user):
    """Leghe di cui l'utente fa parte: contano per il limite."""
    return Membership.objects.filter(user=user, active=True, historical_only=False)


def at_league_limit(user):
    return user_leagues(user).count() >= MAX_LEAGUES


def check_league_limit(user):
    if at_league_limit(user):
        raise ValidationError(
            gettext('Fai già parte di %(limit)s leghe, il massimo per ogni utente.') % {'limit': MAX_LEAGUES}
        )


def lock_league_names():
    """Un nome alla volta: maiuscole e accenti sfuggono al vincolo di unicità del database."""
    League.objects.select_for_update().order_by('pk').first()


def league_name_key(name):
    """Forma di confronto: ignora maiuscole e varianti tipografiche dello stesso carattere."""
    return unicodedata.normalize('NFKC', name).casefold()


def clean_league_name(name, *, exclude=None):
    """Nome della lega normalizzato e non ancora usato. Va chiamata dopo lock_league_names()."""
    name = unicodedata.normalize('NFC', ' '.join((name or '').split()))
    if not name:
        raise ValidationError(gettext('Scrivi il nome della lega.'))
    if len(name) > 60:
        raise ValidationError(gettext('Il nome della lega può avere al massimo 60 caratteri.'))
    # Anche i caratteri invisibili: renderebbero indistinguibili due nomi diversi.
    if any(unicodedata.category(char) in ('Cc', 'Cf', 'Cs', 'Co') or INVISIBLE.match(char) for char in name):
        raise ValidationError(gettext('Il nome della lega contiene caratteri non ammessi.'))
    others = League.objects.exclude(pk=exclude).values_list('name', flat=True)
    if league_name_key(name) in {league_name_key(other) for other in others}:
        raise ValidationError(gettext('Esiste già una lega con questo nome. Scegline un altro.'))
    return name


def save_league(league):
    try:
        with transaction.atomic():
            league.save()
    except IntegrityError as exc:
        raise ValidationError(gettext('Esiste già una lega con questo nome. Scegline un altro.')) from exc


@transaction.atomic
def create_league(user, name):
    """Crea una lega gestita dall'utente. I risultati dei GP restano a chi già li gestisce."""
    lock_league_names()
    user = lock_user(user)
    if not user_leagues(user).exists():
        raise PermissionDenied
    check_league_limit(user)
    league = League(name=clean_league_name(name), owner=user)
    save_league(league)
    Membership.objects.create(league=league, user=user)
    return league


@transaction.atomic
def rename_league(member, name):
    lock_league_names()
    league = lock_owned_league(member)
    league.name = clean_league_name(name, exclude=league.pk)
    save_league(league)
    return league


def search_leagues(user, text='', limit=50):
    """Leghe a cui l'utente può chiedere di entrare: (elenco, True se è incompleto).

    Contiene solo i nomi. Le richieste già inviate vengono per prime.
    """
    requested = set(JoinRequest.objects.filter(user=user).values_list('league_id', flat=True))
    excluded = Membership.objects.filter(Q(active=True) | Q(historical_only=True), user=user)
    # Confronto in Python: SQLite ignora le maiuscole solo per le lettere non accentate.
    wanted = unicodedata.normalize('NFC', ' '.join(text.split())).casefold()
    found = [
        {'pk': pk, 'name': name, 'requested': pk in requested}
        for pk, name in League.objects.exclude(pk__in=excluded.values('league')).values_list('pk', 'name')
        if wanted in name.casefold()
    ]
    found.sort(key=lambda item: (not item['requested'], item['name'].casefold()))
    return found[:limit], len(found) > limit


def pending_requests(league):
    """Richieste che il gestore della lega può accettare, dalla più vecchia."""
    return JoinRequest.objects.filter(league=league, user__is_active=True).exclude(
        user__in=Membership.objects.filter(league=league, historical_only=True).values('user'),
    ).select_related('user').order_by('created_at', 'pk')


def lock_owned_league(member):
    # Il blocco sulla lega serializza le operazioni ripetute o contemporanee.
    league = League.objects.select_for_update().filter(pk=member.league_id).first()
    if league is None:  # eliminata nel frattempo
        raise PermissionDenied
    active = lock_active_member(member)
    if league.owner_id != active.user_id:
        raise PermissionDenied
    return league


@transaction.atomic
def request_join(user, league_id):
    """Chiede di entrare in una lega. Ripetere la richiesta non cambia nulla."""
    league = League.objects.select_for_update().get(pk=league_id)
    user = lock_user(user)
    membership = Membership.objects.filter(league=league, user=user).first()
    # Un'iscrizione solo storica conserva i pronostici importati e non si riattiva da qui.
    if membership and membership.historical_only:
        raise PermissionDenied
    if membership is None or not membership.active:
        check_league_limit(user)
        JoinRequest.objects.get_or_create(league=league, user=user)
    return league


@transaction.atomic
def accept_request(member, request_id):
    """Crea o riattiva l'iscrizione alla lega, mai quella alle stagioni.

    Chi era stato rimosso ritrova la stessa iscrizione, con voti e punti.
    Restituisce il nome dell'account, oppure None se la richiesta non è più in attesa.
    """
    league = lock_owned_league(member)
    request = JoinRequest.objects.select_for_update().filter(pk=request_id, league=league).first()
    if request is None:
        return None
    try:
        user = lock_user(request.user)
    except PermissionDenied as exc:
        raise ValidationError(gettext('Account disattivato: la richiesta non si può accettare.')) from exc
    membership = Membership.objects.filter(league=league, user=user).first()
    if membership and membership.historical_only:
        raise ValidationError(gettext('Account solo storico: la richiesta non si può accettare.'))
    if not (membership and membership.active) and at_league_limit(user):
        raise ValidationError(
            gettext('%(name)s fa già parte di %(limit)s leghe, il massimo per ogni utente. '
                    'La richiesta resta in attesa.') % {'name': user.username, 'limit': MAX_LEAGUES}
        )
    Membership.objects.update_or_create(league=league, user=user, defaults={'active': True})
    request.delete()
    return request.user.username


@transaction.atomic
def reject_request(member, request_id):
    """Cancella la richiesta. Restituisce il nome dell'account, o None se non è più in attesa."""
    league = lock_owned_league(member)
    request = JoinRequest.objects.select_for_update().filter(pk=request_id, league=league).first()
    if request is None:
        return None
    request.delete()
    return request.user.username


@transaction.atomic
def remove_member(member, target_id):
    """Toglie l'accesso alla lega conservando voti, punti e iscrizioni alle stagioni."""
    league = lock_owned_league(member)
    target = Membership.objects.select_for_update().get(pk=target_id, league=league, historical_only=False)
    if target.user_id == league.owner_id:
        raise ValidationError(gettext('Il gestore della lega non può rimuovere sé stesso.'))
    if target.manager:
        raise ValidationError(
            gettext('%(name)s gestisce i Gran Premi e non può essere rimosso dalla lega.')
            % {'name': target.user.username}
        )
    if target.active:
        target.active = False
        target.save(update_fields=['active'])
    return target.user.username


@transaction.atomic
def leave_league(member):
    """Esce dalla lega: stesso effetto della rimozione, voti e punti restano salvati.

    Ripetere l'uscita non cambia nulla.
    """
    league = League.objects.select_for_update().filter(pk=member.league_id).first()
    if league is None:
        return
    if not Membership.objects.filter(pk=member.pk, active=True).exists():
        return
    member = lock_active_member(member)
    if league.owner_id == member.user_id:
        raise ValidationError(gettext('Il gestore non può uscire dalla propria lega: può solo eliminarla.'))
    if member.manager:
        raise ValidationError(gettext('Chi gestisce i Gran Premi non può uscire dalla lega.'))
    member.active = False
    member.save(update_fields=['active'])


def protected_league(league):
    """Lega da cui dipendono i dati comuni: chi gestisce i GP o ha pubblicato risultati ne fa parte."""
    return Membership.objects.filter(
        Q(manager=True) | Q(resultversion__isnull=False), league=league,
    ).exists()


def league_losses(league):
    """Iscritti e pronostici che l'eliminazione cancella.

    I pronostici a votazione aperta sono esclusi dal conteggio: rivelerebbero chi ha già votato.
    """
    now = timezone.now()
    window = 'session__window__'
    closed = (
        Q(session__weekend__season__archived=True) | Q(**{f'{window}closed_at__lte': now})
        | Q(**{f'{window}closed_at__isnull': True, f'{window}closes_at__lte': now})
    )
    return {
        'members': Membership.objects.filter(
            league=league, active=True, historical_only=False, user__is_active=True).count(),
        'predictions': Prediction.objects.filter(closed, member__league=league).count(),
    }


@transaction.atomic
def delete_league(member, name):
    """Elimina per sempre la lega con iscrizioni, voti, punti e richieste; i dati comuni restano.

    `name` è il nome riscritto da chi conferma. Se la lega non esiste più non cambia nulla.
    """
    league = League.objects.select_for_update().filter(pk=member.league_id).first()
    if league is None:
        return
    # Nessun voto o ricalcolo contemporaneo può aggiungere righe durante la cancellazione.
    list(Season.objects.select_for_update().order_by('pk'))
    if lock_active_member(member).user_id != league.owner_id:
        raise PermissionDenied
    list(Membership.objects.select_for_update().filter(league=league).order_by('pk'))
    protected = gettext('Questa lega non si può eliminare: ne dipendono la gestione dei Gran Premi '
                        'o i risultati ufficiali, comuni a tutte le leghe.')
    if protected_league(league):
        raise ValidationError(protected, code='protected')
    if ' '.join((name or '').split()) != ' '.join(league.name.split()):
        raise ValidationError(gettext('Il nome non corrisponde: la lega non è stata eliminata.'), code='name')
    try:
        league.delete()
    except ProtectedError as exc:
        raise ValidationError(protected, code='protected') from exc


def lock_open_season(season_id):
    season = Season.objects.select_for_update().get(pk=season_id)
    if season.archived:
        raise ValidationError(gettext('La stagione è archiviata.'))
    return season


def enroll_managers(season):
    if not season.archived:
        for manager in Membership.objects.filter(manager=True, active=True, historical_only=False, user__is_active=True):
            SeasonMembership.objects.update_or_create(member=manager, season=season, defaults={'active': True})


@transaction.atomic
def join_season(member, season_id):
    season = lock_open_season(season_id)
    member = lock_active_member(member)
    membership, _ = SeasonMembership.objects.update_or_create(
        member=member, season=season, defaults={'active': True},
    )
    return membership


@transaction.atomic
def leave_season(member, season_id):
    season = lock_open_season(season_id)
    member = lock_active_member(member)
    if member.manager:
        raise PermissionDenied
    SeasonMembership.objects.filter(member=member, season=season).update(active=False)


def lock_weekend(member, weekend_id, *, manager=False):
    # Ordine comune a voto, iscrizione, ritiro e reset: stagione, GP, iscritto.
    season_id = Weekend.objects.values_list('season_id', flat=True).get(pk=weekend_id)
    season = lock_open_season(season_id)
    weekend = Weekend.objects.select_for_update().get(pk=weekend_id, season=season)
    active = lock_active_member(member)
    if manager and not active.manager:
        raise PermissionDenied
    if not manager and not active.manager and not SeasonMembership.objects.filter(
        season=season, member=active, active=True,
    ).exists():
        raise PermissionDenied
    return weekend


def lock_window(member, window, *, manager=False):
    weekend_id = window.session_set.values_list('weekend_id', flat=True).first()
    if weekend_id is None:
        raise ValidationError(gettext('Finestra di voto non valida.'))
    lock_weekend(member, weekend_id, manager=manager)
    window = VotingWindow.objects.select_for_update().get(pk=window.pk)
    sessions = list(window.session_set.select_for_update())
    if not sessions or any(s.weekend_id != weekend_id for s in sessions):
        raise ValidationError(gettext('Finestra di voto non valida.'))
    return window, sessions


def validate_choices(session, data, *, allow_partial=False):
    slots = SLOTS[session.kind]
    entries = {str(e.pk): e for e in session.entries.all()}
    choices = {}
    for slot in slots:
        if hasattr(data, 'getlist') and len(data.getlist(slot)) > 1:
            raise ValidationError(gettext('Indica un solo pilota per posizione.'))
        value = data.get(slot)
        if value not in (None, ''):
            if str(value) not in entries:
                raise ValidationError(gettext('Scegli un pilota iscritto a questa sessione.'))
            if not entries[str(value)].active:
                # Un pilota sostituito o ritirato non è selezionabile per nuovi invii.
                raise ValidationError(
                    gettext('%(driver)s non partecipa più a questa sessione.') % {'driver': entries[str(value)].driver.name}
                )
            choices[slot] = entries[str(value)]
    if len(set(choices.values())) != len(choices):
        raise ValidationError(gettext('Scegli piloti diversi per le posizioni del podio.'))
    if not choices or (len(choices) < len(slots) and not allow_partial):
        raise ValidationError(gettext('Completa le posizioni richieste.'))
    return choices


@transaction.atomic
def vote(member, window, data):
    window, sessions = lock_window(member, window)
    batch = uuid4()
    choices = {}
    # Una sessione annullata non accetta voti nemmeno a finestra aperta; a Monaco
    # l'invio congiunto resta valido per la sola sessione non annullata.
    for session in [s for s in sessions if s.cancelled]:
        if any(data.get(slot) not in (None, '') for slot in SLOTS[session.kind]):
            label = gettext('Pole') if session.kind == 'pole' else gettext('Gara')
            raise ValidationError(
                gettext('%(session)s annullata: voto non accettato. Nessuna modifica salvata.')
                % {'session': label}
            )
    sessions = [s for s in sessions if not s.cancelled]
    if not sessions:
        raise ValidationError(gettext('Sessione annullata: il voto è chiuso. Nessuna modifica salvata.'))
    for session in sessions:
        picks = validate_choices(session, data, allow_partial=True)
        if len(picks) < len(SLOTS[session.kind]) and data.get('confirm') != 'yes':
            raise ValidationError(gettext('Podio incompleto. Conferma per salvare le posizioni vuote.'))
        choices[session] = picks
    now = timezone.now()
    if not window.is_open_at(now):
        raise ValidationError(gettext('Votazione non aperta. Nessuna modifica salvata.'))
    for session, picks in choices.items():
        prediction, _ = Prediction.objects.get_or_create(member=member, session=session)
        prediction.revisions.filter(current=True).update(current=False)
        revision = Revision.objects.create(
            prediction=prediction, submitted_at=now, batch_id=batch,
            partial_confirmed=len(picks) < len(SLOTS[session.kind]),
        )
        Pick.objects.bulk_create([
            Pick(revision=revision, slot=slot, entry=entry) for slot, entry in picks.items()
        ])


@transaction.atomic
def close_window(member, window):
    window, _ = lock_window(member, window, manager=True)
    now = timezone.now()
    if not window.is_open_at(now):
        raise ValidationError(gettext('La finestra non è aperta.'))
    window.closed_at = now
    window.save(update_fields=['closed_at'])


@transaction.atomic
def schedule_close(member, window):
    """Stagioni di prova: chiusura automatica tra un minuto, per collaudare la scadenza.

    Vietata nelle stagioni vere, dove sostituirebbe l'orario previsto del GP.
    """
    window, sessions = lock_window(member, window, manager=True)
    season = sessions[0].weekend.season
    if season.year is not None or not season.key:
        raise PermissionDenied
    now = timezone.now()
    if not window.is_open_at(now) or all(session.cancelled for session in sessions):
        raise ValidationError(gettext('La finestra non è aperta.'))
    deadline = now + TEST_CLOSE_DELAY
    if window.closes_at is not None and window.closes_at <= deadline:
        raise ValidationError(gettext('La chiusura automatica è già programmata.'))
    window.closes_at = deadline
    window.save(update_fields=['closes_at'])
    return deadline


@transaction.atomic
def publish(member, session, data):
    weekend = lock_weekend(member, session.weekend_id, manager=True)
    session = weekend.sessions.select_for_update().select_related('window').get(pk=session.pk)
    if session.window.deadline is None or timezone.now() < session.window.deadline:
        raise ValidationError(gettext('Chiudi la votazione prima di pubblicare il risultato.'))
    if session.cancelled:
        raise ValidationError(gettext('Sessione annullata. Ripristinala prima di pubblicare il risultato.'))
    choices = validate_choices(session, data)
    current = ResultVersion.objects.filter(session=session, official=True).first()
    if current:
        if dict(current.results.values_list('slot', 'entry_id')) == {k: v.pk for k, v in choices.items()}:
            return
        current.official = False
        current.save(update_fields=['official'])
    version = ResultVersion.objects.create(session=session, author=member)
    SessionResult.objects.bulk_create([
        SessionResult(version=version, slot=slot, entry=entry) for slot, entry in choices.items()
    ])
    recalculate(weekend)


@transaction.atomic
def cancel_session(member, session, cancelled=True):
    """Annulla o ripristina una sessione senza esito e ricalcola il weekend.

    Ammesso in ogni momento, anche a finestra aperta (gara cancellata in
    anticipo): l'annullamento blocca i voti della sola sessione, senza svelare
    le scelte prima della scadenza; il ripristino prima della scadenza riapre il
    voto. L'annullamento ritira il risultato ufficiale (le versioni restano
    nello storico): dopo un ripristino il risultato va pubblicato di nuovo.
    """
    weekend = lock_weekend(member, session.weekend_id, manager=True)
    session = weekend.sessions.select_for_update().select_related('window').get(pk=session.pk)
    if session.cancelled == cancelled:
        return
    session.cancelled = cancelled
    session.save(update_fields=['cancelled'])
    if cancelled:
        ResultVersion.objects.filter(session=session, official=True).update(official=False)
    recalculate(weekend)


@transaction.atomic
def replace_entry(member, entry, data):
    """Segna che un'iscrizione non partecipa più e, se indicato, iscrive il sostituto.

    Sostituto: `driver` (pk di un pilota esistente) oppure `code` e `name` per un
    pilota nuovo. Senza sostituto il pilota risulta ritirato. I voti già
    espressi restano sul pilota scelto e non vengono trasferiti.
    """
    weekend = lock_weekend(member, entry.session.weekend_id, manager=True)
    entry = SessionEntry.objects.select_for_update().select_related('session').get(pk=entry.pk)
    session = entry.session
    driver = None
    code = (data.get('code') or '').strip().upper()
    name = (data.get('name') or '').strip()
    if data.get('driver'):
        driver = Driver.objects.filter(pk=data['driver']).first() if str(data['driver']).isdigit() else None
        if driver is None:
            raise ValidationError(gettext('Pilota sostituto non valido.'))
    elif code or name:
        if not (len(code) == 3 and code.isalpha() and name):
            raise ValidationError(gettext('Per un nuovo pilota indica una sigla di tre lettere e il nome.'))
    if not entry.active:
        # Ripetere la stessa registrazione non cambia nulla.
        substitute = getattr(entry, 'substitute', None)
        if substitute is None and driver is None and not code:
            return
        if substitute and (substitute.driver == driver or (code and substitute.driver.code == code)):
            return
        raise ValidationError(gettext('%(driver)s non partecipa già a questa sessione.') % {'driver': entry.driver.name})
    if code and Driver.objects.filter(code=code).exists():
        raise ValidationError(gettext('Sigla già usata: scegli il pilota dall’elenco.'))
    if session.cancelled:
        raise ValidationError(gettext('Sessione annullata.'))
    if SessionResult.objects.filter(version__session=session, version__official=True, entry=entry).exists():
        raise ValidationError(gettext('Il pilota è nel risultato ufficiale. Rettifica prima il risultato.'))
    if driver and session.entries.filter(driver=driver).exists():
        raise ValidationError(gettext('%(driver)s è già iscritto a questa sessione.') % {'driver': driver.name})
    if driver is None and code:
        driver = Driver.objects.create(code=code, name=name)
    entry.status = SessionEntry.REPLACED if driver else SessionEntry.WITHDRAWN
    entry.save(update_fields=['status'])
    if driver:
        SessionEntry.objects.create(
            session=session, driver=driver, team=entry.team, number=entry.number, replaces=entry,
        )
    recalculate(weekend)


@transaction.atomic
def undo_replacement(member, entry):
    """Annulla una sostituzione o un ritiro inseriti per errore.

    Ammesso solo finché la sessione non ha un risultato ufficiale. Il pilota
    originale torna a partecipare e il sostituto viene rimosso; se il sostituto
    ha ricevuto voti (anche in versioni superate) l'operazione è respinta, così
    nessun voto va perso. Ripetere l'operazione non cambia nulla.
    """
    weekend = lock_weekend(member, entry.session.weekend_id, manager=True)
    entry = SessionEntry.objects.select_for_update().select_related('session', 'driver').get(pk=entry.pk)
    session = entry.session
    substitute = SessionEntry.objects.select_for_update().select_related('driver').filter(
        replaces=entry,
    ).first()
    if entry.active:
        if substitute is None and entry.replaces_id is not None:
            raise ValidationError(gettext('Scegli il pilota sostituito, non il sostituto.'))
        return
    if ResultVersion.objects.filter(session=session, official=True).exists():
        raise ValidationError(
            gettext('Risultato ufficiale già pubblicato: la sostituzione non si può più annullare.')
        )
    if substitute is not None:
        name = substitute.driver.name
        if Pick.objects.filter(entry=substitute).exists():
            raise ValidationError(
                gettext('%(driver)s ha già ricevuto voti: la sostituzione non si può annullare. '
                        'Nessuna modifica salvata.') % {'driver': name}
            )
        if SessionEntry.objects.filter(replaces=substitute).exists():
            raise ValidationError(gettext('Annulla prima la sostituzione di %(driver)s.') % {'driver': name})
        if SessionResult.objects.filter(entry=substitute).exists():
            raise ValidationError(
                gettext('%(driver)s compare in un risultato precedente: sostituzione non annullabile.')
                % {'driver': name}
            )
        substitute.delete()
    if entry.number is not None and session.entries.filter(
        status=SessionEntry.ACTIVE, number=entry.number,
    ).exists():
        raise ValidationError(gettext('Il numero %(number)s è già usato da un altro partecipante.') % {'number': entry.number})
    entry.status = SessionEntry.ACTIVE
    entry.save(update_fields=['status'])
    recalculate(weekend)


def official_entries(weekend, sessions=None):
    """Esito ufficiale per posizione. Le sessioni annullate non danno punti; i piloti
    non partecipanti nemmeno."""
    results = SessionResult.objects.filter(
        version__session__weekend=weekend, version__official=True,
        version__session__cancelled=False, entry__status=SessionEntry.ACTIVE,
    )
    if sessions is not None:
        results = results.filter(version__session_id__in=sessions)
    return dict(results.values_list('slot', 'entry_id'))


def entry_gains(rule, official):
    """Guadagno dei piloti a podio con un posto in griglia: {pk dell'iscrizione: posizioni}.

    official: coppie (posizione, iscrizione), anche di più gare. Vuoto con regole senza guadagni.
    """
    if not rule.gains:
        return {}
    finish = {entry_id: SLOTS['race'].index(slot) + 1 for slot, entry_id in official if slot in SLOTS['race']}
    return {
        entry_id: position_gain(
            position, finish[entry_id], qualifying if rule.halve_penalized else None, rule.max_gain)
        for entry_id, position, qualifying in GridPosition.objects.filter(
            entry_id__in=finish).values_list('entry_id', 'position', 'qualifying')
    }


def score_revisions(revisions, official, rule):
    """Punti di ogni pronostico di un weekend: {pk del pronostico: ScoreParts}."""
    by_entry = entry_gains(rule, official.items())
    gains = {slot: by_entry.get(entry_id, 0) for slot, entry_id in official.items()}
    pole_hits = set()
    scores = {}
    # Valuta prima tutte le pole, anche quando la rettifica riguarda solo la gara.
    for revision in sorted(revisions, key=lambda item: item.prediction.session.kind):
        prediction = revision.prediction
        kind = prediction.session.kind
        if prediction.session.cancelled or SLOTS[kind][0] not in official:
            continue
        hits = {p.slot for p in revision.picks.all() if official.get(p.slot) == p.entry_id}
        if kind == 'pole' and 'pole' in hits:
            pole_hits.add(prediction.member_id)
        scores[prediction.pk] = score_session(
            rule, hits, kind, pole_hit=prediction.member_id in pole_hits, gains=gains)
    return scores


def recalculate(weekend):
    # Conta solo l'ultima versione salvata prima del limite effettivo della finestra.
    revisions = counted_revisions().filter(
        prediction__session__weekend=weekend, prediction__session__cancelled=False,
    ).select_related('prediction__session').prefetch_related('picks')
    scores = score_revisions(revisions, official_entries(weekend), RULES[weekend.season.scoring_rules])
    SessionScore.objects.filter(prediction__session__weekend=weekend).delete()
    SessionScore.objects.bulk_create([
        SessionScore(prediction_id=pk, base=score.base, podium_bonus=score.podium_bonus,
                     combined_bonus=score.combined_bonus, gain=score.gain)
        for pk, score in scores.items()
    ])


@transaction.atomic
def reset_season(member, season_id):
    """Cancella voti e risultati della stagione di prova e riapre le finestre."""
    season = Season.objects.select_for_update().get(pk=season_id)
    if season.year is not None or not season.key:
        raise PermissionDenied
    list(Weekend.objects.select_for_update().filter(season=season).order_by('pk'))
    if not Membership.objects.select_for_update().filter(
        pk=member.pk, manager=True, active=True, historical_only=False,
        user__is_active=True,
    ).exists():
        raise PermissionDenied
    sessions = Session.objects.filter(weekend__season=season)
    Prediction.objects.filter(session__in=sessions).delete()
    ResultVersion.objects.filter(session__in=sessions).delete()
    windows = VotingWindow.objects.filter(session__in=sessions).distinct()
    windows.update(closed_at=None)
    # Una scadenza trascorsa, o programmata con schedule_close, lascerebbe il voto chiuso.
    windows.filter(closes_at__lte=timezone.now() + TEST_CLOSE_DELAY).update(closes_at=None)
