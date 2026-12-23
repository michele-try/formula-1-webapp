"""Operazioni di gioco. Le scritture sulle finestre dello stesso GP sono serializzate."""
from datetime import timedelta
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.utils.translation import gettext

from .models import (
    Driver, Membership, Pick, Prediction, ResultVersion, Revision, Season, SeasonMembership, Session, SessionEntry,
    SessionResult, SessionScore, VotingWindow, Weekend,
)
from .scoring import DEFAULT_RULES, RULES, score_session

POINTS = RULES[DEFAULT_RULES].points
TEST_CLOSE_DELAY = timedelta(minutes=1)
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
    active = Membership.objects.select_for_update().filter(
        pk=member.pk, user_id=member.user_id, league_id=member.league_id,
        active=True, user__is_active=True, historical_only=False,
    ).first()
    if active is None:
        raise PermissionDenied
    return active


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


def recalculate(weekend):
    rule = RULES[weekend.season.scoring_rules]
    # Le sessioni annullate non danno punti; i piloti non partecipanti nemmeno.
    official = dict(SessionResult.objects.filter(
        version__session__weekend=weekend, version__official=True,
        version__session__cancelled=False, entry__status=SessionEntry.ACTIVE,
    ).values_list('slot', 'entry_id'))
    # Conta solo l'ultima versione salvata prima del limite effettivo della finestra.
    revisions = counted_revisions().filter(
        prediction__session__weekend=weekend, prediction__session__cancelled=False,
    ).select_related('prediction__session').prefetch_related('picks')
    pole_hits = set()
    scores = []
    # Valuta prima tutte le pole, anche quando la rettifica riguarda solo la gara.
    for revision in revisions.order_by('prediction__session__kind'):
        prediction = revision.prediction
        kind = prediction.session.kind
        if SLOTS[kind][0] not in official:
            continue
        hits = {p.slot for p in revision.picks.all() if official.get(p.slot) == p.entry_id}
        if kind == 'pole' and 'pole' in hits:
            pole_hits.add(prediction.member_id)
        score = score_session(rule, hits, kind, pole_hit=prediction.member_id in pole_hits)
        scores.append(SessionScore(
            prediction=prediction, base=score.base,
            podium_bonus=score.podium_bonus, combined_bonus=score.combined_bonus,
        ))
    SessionScore.objects.filter(prediction__session__weekend=weekend).delete()
    SessionScore.objects.bulk_create(scores)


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
