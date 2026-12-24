"""Profilo personale: nome utente fisso, password, leghe e iscrizioni alle stagioni."""
from urllib.parse import parse_qsl, urlencode, urlsplit

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import Resolver404, resolve, reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from . import services
from .models import Season
from .scoring import RULES
from .views import active_members, enrollment_status, league_required, league_search, selector_context
from .views_league import OPEN_MENU, league_url, menu_query


@sensitive_post_parameters()
@league_required(allow_missing_season=True)
@require_http_methods(['GET', 'HEAD', 'POST'])
def account(request, member, season):
    seasons = list(Season.objects.order_by(F('year').desc(nulls_last=True), 'pk'))
    password_form = PasswordChangeForm(member.user)
    if request.method == 'POST':
        # La stagione riguarda solo la navigazione: la password è personale
        # e può cambiare anche mentre si consulta lo storico.
        selected = request.GET.get('stagione')
        if selected is not None:
            season = next((item for item in seasons if item.selector == selected), None)
            if season is None:
                raise Http404
        action = request.POST.getlist('azione')
        if action == ['crea-lega']:
            return create_league(request, member, season, seasons)
        if action != ['password'] or 'username' in request.POST:
            return HttpResponseBadRequest(_('Azione sconosciuta.'))

        with transaction.atomic():
            # Ricontrolla iscrizione e credenziali dopo eventuali modifiche concorrenti.
            current = services.lock_user(request.user)
            if not active_members().filter(pk=member.pk, user=current).exists():
                raise PermissionDenied
            password_form = PasswordChangeForm(current, request.POST)
            if password_form.is_valid():
                user = password_form.save(commit=False)
                user.save(update_fields=['password'])
                update_session_auth_hash(request, user)
                messages.success(request, _('Password aggiornata.'))
                return redirect(request.get_full_path())

    return account_page(request, member, season, seasons, password_form)


def create_league(request, member, season, seasons):
    name = request.POST.get('nome', '')
    try:
        league = services.create_league(request.user, name)
    except ValidationError as error:
        password_form = PasswordChangeForm(member.user)
        # Il cursore va sul nome da correggere, non sulla password.
        password_form.fields['old_password'].widget.attrs.pop('autofocus', None)
        return account_page(
            request, member, season, seasons, password_form, status=400,
            new_league_name=name, create_error=' '.join(error.messages),
        )
    messages.success(request, _('Lega «%(name)s» creata: ora è quella selezionata.') % {'name': league.name})
    return redirect(league_url(request, 'account', league.pk, **OPEN_MENU))


def account_page(request, member, season, seasons, password_form, *, status=200, **extra):
    context = selector_context(request, member, season)
    filters = dict(parse_qsl(context['nav_query'].removeprefix('?')))
    leagues = []
    for item in request.league_members:
        owned = item.league.owner_id == item.user_id
        leagues.append({
            'league': item.league, 'member': item, 'owned': owned, 'current': item.pk == member.pk,
            'query': '?' + urlencode({**filters, 'lega': item.league_id}),
            'switch_query': menu_query(context['nav_query'], lega=item.league_id),
            'protected': owned and services.protected_league(item.league),
            'pending': services.pending_requests(item.league).count() if owned else 0,
        })
    return render(request, 'game/account.html', {
        'member': member, 'season': season, **context,
        'season_enrollments': [
            {'season': item, 'status': enrollment_status(member, item)} for item in seasons
        ],
        'enrollment_status': enrollment_status(member, season),
        'password_form': password_form,
        'leagues': leagues, 'pending_total': sum(item['pending'] for item in leagues),
        # Chiuso di norma; aperto durante una ricerca e dopo un'azione o un errore sulle leghe.
        'menu_open': 'cerca' in request.GET or 'leghe' in request.GET or 'create_error' in extra,
        'menu_query': menu_query(context['nav_query']), 'max_leagues': services.MAX_LEAGUES,
        'league_limit': len(leagues) >= services.MAX_LEAGUES,
        **league_search(request), 'search_action': f"{reverse('account')}#cerca-lega", **extra,
    }, status=status)


@league_required(allow_missing_season=True)
@require_POST
def change_enrollment(request, member, season, season_id):
    target = get_object_or_404(Season, pk=season_id)
    action = request.POST.getlist('azione')
    if action not in (['iscrivi'], ['ritira']):
        return HttpResponseBadRequest(_('Azione sconosciuta.'))
    try:
        if action == ['iscrivi']:
            services.join_season(member, target.pk)
            messages.success(request, _('Iscrizione alla stagione confermata.'))
        else:
            services.leave_season(member, target.pk)
            messages.success(request, _('Ritiro dalla stagione confermato.'))
    except ValidationError as error:
        messages.error(request, ' '.join(error.messages))
    except Season.DoesNotExist as exc:
        raise Http404 from exc

    return_to = request.POST.get('next', '')
    # Accettiamo solo le pagine GET dell'app, con i relativi filtri.
    if url_has_allowed_host_and_scheme(return_to, allowed_hosts={request.get_host()},
                                       require_https=request.is_secure()):
        parsed = urlsplit(return_to)
        if not parsed.scheme and not parsed.netloc and parsed.path.startswith('/'):
            try:
                page = resolve(parsed.path)
            except Resolver404:
                pass
            else:
                if page.url_name in {'home', 'weekend', 'account', 'standings', 'dashboard', 'my_drivers'}:
                    return redirect(return_to)
    query = {'stagione': target.selector}
    code = request.POST.get('regole')
    if code in RULES and code != target.scoring_rules:
        query['regole'] = code
    return redirect(f'{reverse("account")}?{urlencode(query)}')
