from functools import partial, wraps
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import F, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe
from django.views.i18n import set_language

from . import grid, services
from .circuits import flag_svg, track_for
from .models import (
    Driver, Membership, ResultVersion, Revision, Season, SeasonMembership, Session, SessionEntry, SessionResult, Team,
    Weekend,
)
from .scoring import RULES


def language_switch(request):
    countries = {'it': 'it', 'en': 'gb'}
    return {
        'language_flags': [
            (code, label, flag_svg(countries[code])) for code, label in settings.LANGUAGES
        ],
    }


@require_POST
def change_language(request):
    if request.POST.get('language') not in dict(settings.LANGUAGES):
        raise Http404
    return set_language(request)


def active_members():
    return Membership.objects.filter(
        active=True, user__is_active=True, historical_only=False,
    ).select_related('league', 'user')


def current_member(request):
    """Iscrizione dell'utente nella lega scelta, o None se non fa parte di alcuna lega.

    La lega arriva dal selettore (GET) o dal modulo inviato (POST), così due schede
    aperte su leghe diverse non si confondono; altrimenti vale l'ultima scelta della
    sessione, poi la lega più vecchia. Una lega altrui equivale a una inesistente.
    """
    own = list(active_members().filter(user=request.user).order_by('league_id'))
    request.league_members = sorted(own, key=lambda item: item.league.name.casefold())
    if not own:
        return None
    by_league = {str(item.league_id): item for item in own}
    data = request.POST if request.method == 'POST' else request.GET
    chosen = data.get('lega')
    if chosen is None:
        return by_league.get(str(request.session.get('lega')), own[0])
    if chosen not in by_league:
        if request.method == 'POST':
            raise PermissionDenied
        raise Http404
    member = by_league[chosen]
    if request.session.get('lega') != member.league_id:
        request.session['lega'] = member.league_id
    return member


def selector_context(request, member, season, weekend=None):
    """Stagione, regole e lega: gli stessi tre selettori in ogni pagina."""
    context = {
        'seasons': list(Season.objects.order_by(F('year').desc(nulls_last=True), 'pk')),
        'league_options': [item.league for item in request.league_members],
        'filter_action': reverse('weekend', args=[weekend.pk]) if weekend else request.path,
        'nav_query': '', 'gp_query': '',
    }
    # Con più leghe i collegamenti dichiarano la propria, come i moduli.
    league = {'lega': member.league_id} if len(request.league_members) > 1 else {}
    if league:
        context['nav_query'] = '?' + urlencode(league)
    if season is None:
        return context
    posted = request.method == 'POST'
    code = (request.POST if posted else request.GET).get('regole', season.scoring_rules)
    if code not in RULES:
        if not posted:
            raise Http404
        code = season.scoring_rules
    alternative = code != season.scoring_rules
    context.update({
        'scoring_rule': RULES[code],
        'scoring_rule_code': code,
        'scoring_rule_options': sorted(RULES),
        'scoring_alternative': alternative,
    })
    filters = {**({'regole': code} if alternative else {}), **league}
    context['nav_query'] = '?' + urlencode({'stagione': season.selector, **filters})
    context['gp_query'] = '?' + urlencode(filters) if filters else ''
    return context


def enrollment_status(member, season):
    if season is None:
        return None
    enrollment = SeasonMembership.objects.filter(member=member, season=season).first()
    if member.manager and not season.archived:
        return 'manager'
    if enrollment is None:
        return 'not_enrolled'
    return 'active' if enrollment.active else 'withdrawn'


class LeagueLoginForm(AuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        # Un account senza iscrizione entra solo per chiedere l'accesso a una lega.
        if services.is_historical_account(user):
            raise self.get_invalid_login_error()


def league_search(request):
    """Ricerca delle leghe a cui chiedere di entrare: mostra soltanto i nomi."""
    text = ' '.join(request.GET.get('cerca', '').split())
    results, cut = services.search_leagues(request.user, text)
    return {'search_text': text, 'search_results': results, 'search_cut': cut}


def join_page(request):
    """Unica pagina per chi non è in una lega: nomi delle leghe, nessun dato di iscritti o stagioni."""
    if services.is_historical_account(request.user):
        raise PermissionDenied
    return render(request, 'game/join_league.html', {
        **league_search(request), 'search_action': reverse('home'),
    }, status=403)


def league_required(view=None, *, allow_missing_season=False):
    if view is None:
        return partial(league_required, allow_missing_season=allow_missing_season)

    @never_cache
    @login_required
    @wraps(view)
    def protected(request, *args, **kwargs):
        member = current_member(request)
        if member is None:
            if request.method in ('GET', 'HEAD'):
                return join_page(request)
            raise PermissionDenied
        season = Season.objects.filter(archived=False).order_by(F('year').desc(nulls_last=True), 'pk').first()
        if request.method in ('GET', 'HEAD'):
            selected = request.GET.get('stagione')
            if selected is not None:
                season = next((item for item in Season.objects.all() if item.selector == selected), None)
                if season is None:
                    raise Http404
            elif kwargs.get('weekend_id') is not None:
                season = get_object_or_404(Weekend.objects.select_related('season'),
                                           pk=kwargs['weekend_id']).season
            elif season is None:
                season = Season.objects.order_by(F('year').desc(nulls_last=True), 'pk').first()
        if season is None and not allow_missing_season:
            raise Http404
        return view(request, member, season, *args, **kwargs)

    return protected


def calendar(member, season, weekend_id=None):
    weekends = list(Weekend.objects.filter(season=season).prefetch_related('sessions__window'))
    if weekend_id is None:
        now = timezone.now()
        # I GP con tutte le sessioni annullate non si aprono all'ingresso: a stagione in
        # corso il primo con una scadenza futura, a stagione finita l'ultimo disputabile.
        playable = [
            (gp, [s for s in gp.sessions.all() if not s.cancelled]) for gp in weekends
        ]
        playable = [(gp, sessions) for gp, sessions in playable if sessions]
        current = next((
            gp for gp, sessions in playable
            if not season.archived and any(
                (s.window.manual and s.window.deadline is None)
                or (s.window.deadline and s.window.deadline > now)
                for s in sessions
            )
        ), playable[-1][0] if playable else weekends[-1] if weekends else None)
    else:
        current = next((gp for gp in weekends if gp.pk == weekend_id), None)
        if current is None:
            raise Http404
    return {'member': member, 'season': season, 'weekends': weekends, 'weekend': current}


def voting_windows(member, weekend, pending_window=None, data=None, scoring_code=None):
    now = timezone.now()
    default_code = weekend.season.scoring_rules
    rule = RULES[scoring_code or default_code]
    sessions = weekend.sessions.all()
    archived = weekend.season.archived
    can_vote = not archived and enrollment_status(member, weekend.season) in ('manager', 'active')
    closed = [s.pk for s in sessions if archived or (s.window.deadline and s.window.deadline <= now)]
    # Anche per il gestore, il filtro di segretezza precede la lettura delle scelte.
    members = [member]
    visible_members = set()
    if closed:
        roster = Membership.objects.filter(league=member.league, active=True, user__is_active=True)
        if not archived:
            roster = roster.filter(historical_only=False)
        # La presenza in una sessione chiusa resta pubblica anche quando una
        # scadenza anticipata rende il pronostico precedentemente inviato non valido.
        public_votes = Revision.objects.filter(
            prediction__member__in=roster, prediction__session__weekend__season=weekend.season,
        )
        if not archived:
            public_votes = public_votes.filter(
                Q(prediction__session__window__closed_at__lte=now) |
                Q(prediction__session__window__closed_at__isnull=True,
                  prediction__session__window__closes_at__lte=now),
            )
        visible_members = set(public_votes.values_list('prediction__member_id', flat=True))
        visible_members.update(roster.filter(
            manager=False, season_memberships__season=weekend.season,
            season_memberships__active=True,
        ).values_list('pk', flat=True))
        members = list(roster.filter(
            Q(pk__in=visible_members) | Q(pk=member.pk),
        ).select_related('user').order_by('user__username'))
    # Stessa regola dei punteggi: l'ultima versione salvata prima del limite effettivo.
    revisions = services.counted_revisions().filter(
        Q(prediction__member=member) | Q(prediction__session_id__in=closed),
        prediction__session__weekend=weekend, prediction__member__in=members,
    ).select_related('prediction__sessionscore', 'prediction__session').prefetch_related('picks')
    votes = {
        (r.prediction.session_id, r.prediction.member_id): r for r in revisions
    }
    official = dict(SessionResult.objects.filter(
        version__session_id__in=closed, version__official=True,
    ).values_list('slot', 'entry_id'))
    gains = services.entry_gains(rule, official.items())
    # Con regole diverse da quelle della stagione i punti si ricalcolano in lettura,
    # dalle sole sessioni chiuse; quelli ufficiali registrati non cambiano.
    simulated = None
    if scoring_code not in (None, default_code):
        simulated = services.score_revisions(
            [r for r in revisions if r.prediction.session_id in closed],
            services.official_entries(weekend, closed), rule,
        )
    official_sessions = set(ResultVersion.objects.filter(
        session__weekend=weekend, official=True,
    ).values_list('session_id', flat=True)) if member.manager else set()

    windows = {}
    for session in sessions:
        window = session.window
        group = windows.setdefault(window.pk, {
            'window': window, 'is_open': not archived and window.is_open_at(now),
            'is_closed': session.pk in closed, 'sessions': [],
        })
        listed = list(session.entries.select_related(
            'team', 'driver', 'substitute__driver',
        ).order_by('driver__short_name', 'driver__name'))
        by_id = {e.pk: e for e in listed}
        # Solo i partecipanti sono selezionabili; gli altri servono a mostrare i voti già dati.
        entries = [e for e in listed if e.active]
        slots = services.SLOTS[session.kind]
        published = all(slot in official for slot in slots)
        revealed = []
        personal = {}
        submitted_at = score = None
        submitted = False
        for player in members:
            revision = votes.get((session.pk, player.pk))
            picks = {}
            points = None
            if revision:
                picks = {p.slot: by_id[p.entry_id] for p in revision.picks.all()}
                if published:
                    points = (simulated.get(revision.prediction_id) if simulated is not None
                              else getattr(revision.prediction, 'sessionscore', None))
            if player.pk == member.pk:
                personal = picks
                submitted_at = revision.submitted_at if revision else None
                submitted = revision is not None
                score = points
            # Solo a finestra chiusa le scelte degli altri entrano nel contesto.
            if group['is_closed'] and player.pk in visible_members:
                revealed.append({
                    'member_id': player.pk, 'name': player.user.username,
                    'picks': [picks.get(s) for s in slots], 'score': points,
                    'submitted': revision is not None,
                })

        warnings = []
        for pick in personal.values():
            if not pick.active:
                substitute = getattr(pick, 'substitute', None)
                text = gettext('%(driver)s non partecipa più a questa sessione') % {'driver': pick.driver.short_name}
                if substitute:
                    text += gettext(' (sostituito da %(driver)s)') % {'driver': substitute.driver.short_name}
                if group['is_open'] and can_vote and not session.cancelled:
                    text += gettext('. Il tuo voto resta su di lui e non vale punti: aggiornalo se vuoi.')
                else:
                    text += gettext('. Il voto resta su di lui e non vale punti.')
                warnings.append(text)

        fields = []
        for slot in slots:
            pick = personal.get(slot)
            selected = pick.pk if pick else None
            if pending_window == window.pk and group['is_open'] and can_vote:
                selected = next((e.pk for e in entries if str(e.pk) == data.get(slot)), None)
            fields.append({
                'slot': slot, 'points': rule.points[slot],
                'entries': entries, 'selected': selected, 'pick': pick,
                'official': official.get(slot), 'result': by_id.get(official.get(slot)),
                'gain': gains.get(official.get(slot), 0),
            })
        item = {
            # A finestra aperta una sessione annullata non accetta voti.
            'votable': group['is_open'] and can_vote and not session.cancelled,
            'session': session, 'fields': fields, 'submitted_at': submitted_at, 'submitted': submitted,
            'score': score, 'published': published and not session.cancelled,
            # Con le regole dei guadagni ogni pilota a podio deve avere un posto in griglia.
            'gains_missing': rule.gains and session.kind == 'race' and published and not session.cancelled
                             and any(official[slot] not in gains for slot in slots),
            'revealed': revealed, 'warnings': warnings, 'cancelled': session.cancelled,
        }
        if member.manager and not archived:
            item['substitutes'] = Driver.objects.exclude(
                pk__in=[e.driver_id for e in listed],
            ).order_by('short_name', 'name')
            # Sostituzioni e ritiri ancora annullabili: prima del risultato ufficiale.
            item['undoable'] = [] if session.pk in official_sessions else [
                e for e in listed if not e.active
            ]
        group['sessions'].append(item)
        group['joint'] = len(group['sessions']) > 1
        group['votable'] = [i for i in group['sessions'] if i['votable']]
        # Sessioni non annullate: decidono l'etichetta della chiusura manuale.
        group['active'] = [i for i in group['sessions'] if not i['cancelled']]
    return list(windows.values())


def league_table(windows, member=None):
    """Tabella unica della lega costruita solo da ciò che voting_windows ha già svelato.

    Le colonne delle sessioni con finestra aperta restano senza scelte: il loro
    contenuto non viene mai letto, quindi non può finire nel contesto o nell'HTML.
    La riga di chi guarda, se c'è già, sale subito dopo il Risultato ed è evidenziata;
    nessuna riga viene aggiunta.
    """
    items = [(group, item) for group in windows for item in group['sessions']]
    if not any(group['is_closed'] for group, _ in items):
        return None
    segments, rows, states = [], {}, []
    for group, item in items:
        kind = item['session'].kind
        if kind == 'pole':
            void, pending, missing = gettext('pole annullata'), gettext('pole in attesa'), gettext('pole assente')
        else:
            void, pending, missing = gettext('podio annullato'), gettext('podio in attesa'), gettext('podio assente')
        segment = {
            'kind': kind, 'slots': [f['slot'] for f in item['fields']],
            'revealed': group['is_closed'], 'deadline': group['window'].deadline,
            'cancelled': item['cancelled'], 'published': item['published'],
            'result': [f['result'] if item['published'] else None for f in item['fields']],
        }
        segments.append(segment)
        if not group['is_closed']:
            continue
        if item['cancelled']:
            states.append(void)
        elif not item['published']:
            states.append(pending)
        for player in item['revealed']:
            row = rows.setdefault(player['member_id'], {
                'name': player['name'], 'scores': [], 'notes': [], 'cells': {},
            })
            row['cells'][len(segments) - 1] = player['picks']
            if item['cancelled']:
                row['notes'].append((gettext('Annullata'), void, False))
            elif item['published'] and player['score'] is not None:
                row['scores'].append(player['score'].points)
            elif item['published'] or not player['submitted']:
                row['notes'].append((gettext('Assente'), missing, True))
            else:
                row['notes'].append((gettext('In attesa'), pending, False))
    own = rows.pop(member.pk, None) if member else None
    ordered = ([own] if own else []) + list(rows.values())
    for row in ordered:
        row['own'] = row is own
        row['total'] = sum(row['scores']) if row['scores'] else None
        words = {short for short, _, _ in row['notes']}
        # Una sola dicitura uguale per tutte le sessioni svelate resta breve. Accanto a
        # un totale restano solo le note personali: annullate e attese sono già nella
        # riga Risultato.
        if row['total'] is None and len(words) == 1:
            row['note'] = words.pop()
        elif row['total'] is None:
            row['note'] = ' · '.join(long for _, long, _ in row['notes'])
        else:
            row['note'] = ' · '.join(long for _, long, personal in row['notes'] if personal)
        row['void'] = row['note'] == gettext('Annullata')
        row['segments'] = []
        for index, segment in enumerate(segments):
            if segment['revealed']:
                row['segments'].append({'picks': row['cells'][index]})
            else:
                row['segments'].append({
                    'locked': True, 'first': row is ordered[0], 'segment': segment,
                })
        del row['cells'], row['scores'], row['notes']
    return {
        'segments': segments, 'rows': ordered, 'span': len(ordered),
        'result_note': ' · '.join(states).capitalize(),
    }


def render_weekend(request, member, season, weekend_id, *, status=200, pending_window=None):
    if season is None:
        if weekend_id is not None:
            raise Http404
        return render(request, 'game/no_weekend.html', {
            'member': member, **selector_context(request, member, season),
        })
    context = calendar(member, season, weekend_id)
    context.update(selector_context(request, member, season, context['weekend']))
    context['enrollment_status'] = enrollment_status(member, season)
    if context['weekend'] is None:
        return render(request, 'game/no_weekend.html', context)
    context['windows'] = voting_windows(
        member, context['weekend'], pending_window, request.POST, context['scoring_rule_code'],
    )
    context['league'] = league_table(context['windows'], member)
    context.update(grid.weekend_context(member, context['weekend']))
    context['track'] = track_for(context['weekend'])
    if member.manager and not season.archived:
        entries = SessionEntry.objects.filter(session__weekend=context['weekend'])
        context['display_drivers'] = Driver.objects.filter(
            pk__in=entries.values('driver_id'),
        ).order_by('short_name', 'name')
        context['display_teams'] = Team.objects.filter(
            pk__in=entries.values('team_id'),
        ).order_by('name')
    return render(request, 'game/weekend.html', context, status=status)


@league_required(allow_missing_season=True)
@require_safe
def weekend(request, member, season, weekend_id=None):
    return render_weekend(request, member, season, weekend_id)


# Operazioni del gestore sulla singola sessione, inviate al percorso del risultato.
SESSION_OPERATIONS = {
    'annulla', 'ripristina', 'sostituisci', 'annulla-sostituzione',
    'correggi-cognome', 'correggi-colore', 'griglia',
}


def correct_display(session, action, data):
    """Corregge soltanto l'anagrafica già associata a questo GP."""
    entries = SessionEntry.objects.filter(session__weekend_id=session.weekend_id)
    if action == 'correggi-cognome':
        model, related, field = Driver, 'driver_id', 'short_name'
    else:
        model, related, field = Team, 'team_id', 'color'
    target = data.get('target', '')
    if not target.isascii() or not target.isdecimal() or len(target) > 19:
        raise ValidationError(gettext('Scegli una voce dall’elenco.'))
    obj = get_object_or_404(model.objects.filter(pk__in=entries.values(related)), pk=target)
    value = data.get(field, '').strip()
    if not value:
        raise ValidationError(gettext('Inserisci il nuovo valore.'))
    setattr(obj, field, model._meta.get_field(field).clean(value, obj))
    obj.save(update_fields=[field])


@league_required
@require_POST
def change_weekend(request, member, season, action, window_id=None, session_id=None):
    if action != 'vote' and not member.manager:
        raise PermissionDenied
    sessions = Session.objects.filter(weekend__season__archived=False).select_related('window', 'weekend__season')
    if action == 'publish':
        session = get_object_or_404(sessions, pk=session_id)
        operation = request.POST.get('operazione')
        if operation:
            if operation not in SESSION_OPERATIONS:
                raise Http404
            action = operation
    else:
        session = sessions.filter(window_id=window_id).first()
        if session is None:
            raise Http404

    season = session.weekend.season

    try:
        if action == 'vote':
            services.vote(member, session.window, request.POST)
            success = gettext('Pronostico salvato.')
        elif action == 'close':
            services.close_window(member, session.window)
            success = gettext('Votazione chiusa.')
        elif action == 'schedule':
            deadline = services.schedule_close(member, session.window)
            success = gettext('La votazione si chiuderà da sola alle %(time)s.') % {
                'time': timezone.localtime(deadline).strftime('%H:%M:%S')}
        elif action in ('annulla', 'ripristina'):
            services.cancel_session(member, session, cancelled=action == 'annulla')
            before_deadline = session.window.deadline is None or timezone.now() < session.window.deadline
            if action == 'annulla':
                success = (gettext('Sessione annullata. Il voto per questa sessione è chiuso.')
                           if before_deadline else gettext('Sessione annullata. Punteggi aggiornati.'))
            else:
                success = (gettext('Sessione ripristinata: si può di nuovo votare fino alla scadenza.')
                           if before_deadline
                           else gettext('Sessione ripristinata. Pubblica il risultato per assegnare i punti.'))
        elif action in ('sostituisci', 'annulla-sostituzione'):
            entry_id = request.POST.get('entry', '')
            if not entry_id.isdigit():
                raise ValidationError(gettext('Scegli il pilota che non partecipa.'))
            entry = get_object_or_404(SessionEntry, pk=entry_id, session=session)
            if action == 'sostituisci':
                services.replace_entry(member, entry, request.POST)
                success = gettext('Partecipanti aggiornati.')
            else:
                services.undo_replacement(member, entry)
                success = gettext('%(driver)s di nuovo in gara. Partecipanti aggiornati.') % {'driver': entry.driver.name}
        elif action in ('correggi-cognome', 'correggi-colore'):
            correct_display(session, action, request.POST)
            success = gettext('Anagrafica aggiornata.')
        elif action == 'griglia':
            success = grid.download(member, session)
        else:
            services.publish(member, session, request.POST)
            success = gettext('Risultato pubblicato. Punteggi aggiornati.')
    except ValidationError as error:
        messages.error(request, ' '.join(error.messages))
        return render_weekend(
            request, member, season, session.weekend_id, status=400,
            pending_window=window_id if action == 'vote' else None,
        )
    messages.success(request, success)
    target = reverse('weekend', args=[session.weekend_id])
    code = request.POST.get('regole')
    if code in RULES and code != season.scoring_rules:
        target += '?' + urlencode({'regole': code})
    return redirect(target)


def render_report(request, member, season, template):
    from .analytics import report

    context = {
        'member': member, 'season': season, **selector_context(request, member, season),
        'enrollment_status': enrollment_status(member, season),
    }
    # ?versus=<pk>: confronto di precisione, validato in analytics.report.
    context.update(report(
        member, season, versus=request.GET.get('versus'), scoring_rules=context['scoring_rule_code'],
    ))
    return render(request, template, context)


@league_required
@require_safe
def standings(request, member, season):
    return render_report(request, member, season, 'game/standings.html')


@league_required
@require_safe
def dashboard(request, member, season):
    return render_report(request, member, season, 'game/dashboard.html')


@league_required(allow_missing_season=True)
@require_POST
def reset_season(request, member, season, season_id):
    if not member.manager:
        raise PermissionDenied
    if request.POST.get('confirm_reset') != 'yes':
        raise PermissionDenied
    try:
        services.reset_season(member, season_id)
    except Season.DoesNotExist as exc:
        raise Http404 from exc
    messages.success(request, gettext('Pronostici e risultati eliminati. Stagione riaperta.'))
    return redirect('home')
