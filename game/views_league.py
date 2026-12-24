"""Gestione della lega: nome, richieste di ingresso, iscritti, uscita ed eliminazione."""
from functools import wraps
from urllib.parse import parse_qsl, urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from . import services
from .models import League, Membership, Season
from .scoring import RULES
from .views import active_members, current_member, league_required, selector_context

# Filtro della pagina Il mio account che apre il menù «Gestione leghe».
OPEN_MENU = {'leghe': 'aperte'}


def menu_query(nav_query, **extra):
    """I filtri di navigazione, più quello che riapre il menù delle leghe."""
    return '?' + urlencode({**dict(parse_qsl(nav_query.removeprefix('?'))), **extra, **OPEN_MENU})


def league_url(request, name, league_id, **extra):
    """Indirizzo di una pagina nella lega indicata, con la stagione e le regole in uso."""
    query = {}
    if 'stagione' in request.GET:
        query['stagione'] = request.GET['stagione']
    if request.POST.get('regole') in RULES:
        query['regole'] = request.POST['regole']
    return f"{reverse(name)}?{urlencode({**query, 'lega': league_id, **extra})}"


def back_to_league(request, member):
    return redirect(league_url(request, 'league_manage', member.league_id))


def post_or_league_page(view):
    """Dopo un nuovo accesso il browser torna qui in GET: mostra la gestione senza agire."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.method != 'POST':
            return redirect('league_manage')
        return view(request, *args, **kwargs)
    return wrapped


@never_cache
@login_required
def join(request, league_id):
    """Chiede di entrare nella lega indicata dall'indirizzo, anche senza far parte di altre leghe."""
    member = current_member(request)
    if request.method != 'POST':
        return redirect('account' if member else 'home')
    if services.is_historical_account(request.user):
        raise PermissionDenied
    text = request.POST.get('cerca', '')
    extra = {'cerca': text} if text else {}
    # Il menù resta aperto sull'esito; la pagina di chi non ha leghe non lo contiene.
    menu = {**extra, **OPEN_MENU}
    try:
        league = services.request_join(request.user, league_id)
    except League.DoesNotExist as exc:
        raise Http404 from exc
    except ValidationError as error:
        messages.error(request, ' '.join(error.messages))
        anchor = ''
    else:
        anchor = '#cerca-lega'
        if any(item.league_id == league.pk for item in request.league_members):
            messages.info(request, _('Fai già parte della lega «%(name)s».') % {'name': league.name})
        else:
            messages.success(request, _('Richiesta inviata alla lega «%(name)s».') % {'name': league.name})
    if member:
        return redirect(league_url(request, 'account', member.league_id, **menu) + anchor)
    # Porta alla pagina di attesa, o ai Gran Premi se nel frattempo è già iscritto.
    return redirect(reverse('home') + (f'?{urlencode(extra)}' if extra else ''))


def manage_page(request, member, season, *, status=200, **extra):
    context = selector_context(request, member, season)
    return render(request, 'game/league_manage.html', {
        'member': member, 'season': season, **context, 'menu_query': menu_query(context['nav_query']),
        'filter_action': reverse('league_manage'),
        'join_requests': services.pending_requests(member.league),
        'league_members': active_members().filter(league=member.league).order_by('user__username'),
        'league_name': member.league.name,
        'league_protected': services.protected_league(member.league),
        'losses': services.league_losses(member.league),
        'only_league': len(request.league_members) == 1, **extra,
    }, status=status)


def manage_error(request, member, season, **extra):
    """La gestione con l'errore accanto al campo da correggere."""
    # Nei POST la stagione consultata è solo nell'indirizzo.
    selected = request.GET.get('stagione')
    season = next((item for item in Season.objects.all() if item.selector == selected), season)
    return manage_page(request, member, season, status=400, **extra)


@league_required(allow_missing_season=True)
@require_safe
def manage(request, member, season):
    if member.league.owner_id != member.user_id:
        # Dal selettore si può passare a una lega gestita da altri.
        if 'lega' in request.GET:
            return redirect(f"{reverse('account')}?{request.GET.urlencode()}")
        raise PermissionDenied
    return manage_page(request, member, season)


@league_required(allow_missing_season=True)
@post_or_league_page
def rename(request, member, season):
    # Il nome non identifica la lega: senza il campo del modulo varrebbe quella della sessione.
    if 'lega' not in request.POST:
        raise PermissionDenied
    name = request.POST.get('nome', '')
    try:
        services.rename_league(member, name)
    except ValidationError as error:
        return manage_error(request, member, season, league_name=name, name_error=' '.join(error.messages))
    messages.success(request, _('Nome della lega aggiornato.'))
    return back_to_league(request, member)


@league_required(allow_missing_season=True)
@post_or_league_page
def answer_request(request, member, season, request_id, accept):
    try:
        if accept:
            name = services.accept_request(member, request_id)
        else:
            name = services.reject_request(member, request_id)
    except ValidationError as error:
        messages.error(request, ' '.join(error.messages))
        return back_to_league(request, member)
    if name is None:
        messages.info(request, _('Questa richiesta non è più in attesa.'))
    elif accept:
        messages.success(request, _('%(name)s fa parte della lega.') % {'name': name})
    else:
        messages.success(request, _('Richiesta di %(name)s rifiutata.') % {'name': name})
    return back_to_league(request, member)


@league_required(allow_missing_season=True)
@post_or_league_page
def remove(request, member, season, member_id):
    try:
        name = services.remove_member(member, member_id)
    except Membership.DoesNotExist as exc:
        raise Http404 from exc
    except ValidationError as error:
        messages.error(request, ' '.join(error.messages))
    else:
        messages.success(request, _('%(name)s non fa più parte della lega. Voti e punti sono conservati.')
                         % {'name': name})
    return back_to_league(request, member)


def back_to_menu(request, league_id=None):
    """Torna al menù delle leghe, o alla pagina di ingresso per chi non ne ha più."""
    own = list(active_members().filter(user=request.user).order_by('league_id').values_list('league_id', flat=True))
    if not own:
        request.session.pop('lega', None)
        return redirect('home')
    if league_id not in own:
        league_id = own[0]
    request.session['lega'] = league_id
    return redirect(league_url(request, 'account', league_id, **OPEN_MENU))


def farewell(view):
    """Uscita ed eliminazione: dopo, la lega del modulo non è più fra quelle dell'utente.

    Un secondo invio dello stesso modulo riceve una spiegazione invece di un accesso negato.
    """
    protected = league_required(view, allow_missing_season=True)

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.method != 'POST':
            return redirect(f"{reverse('account')}?{urlencode(OPEN_MENU)}")
        if request.user.is_authenticated:
            # La lega in uso prima che current_member() scelga quella del modulo.
            request.previous_league = request.session.get('lega')
            target = request.POST.get('lega', '')
            gone = ''
            if target.isdecimal():
                if target not in {str(pk) for pk in League.objects.values_list('pk', flat=True)}:
                    gone = _('Questa lega non esiste più.')
                elif target in {str(pk) for pk in Membership.objects.filter(
                    user=request.user, active=False, historical_only=False,
                ).values_list('league_id', flat=True)}:
                    gone = _('Non fai più parte di questa lega.')
            if gone:
                messages.info(request, gone)
                return back_to_menu(request, request.previous_league)
        return protected(request, *args, **kwargs)
    return wrapped


@farewell
def leave(request, member, season):
    # Senza il campo del modulo si uscirebbe dalla lega della sessione.
    if 'lega' not in request.POST:
        raise PermissionDenied
    try:
        services.leave_league(member)
    except ValidationError as error:
        messages.error(request, ' '.join(error.messages))
    else:
        messages.success(request, _('Sei uscito dalla lega «%(name)s». Voti e punti sono conservati.')
                         % {'name': member.league.name})
    return back_to_menu(request, request.previous_league)


@farewell
def delete(request, member, season):
    # Come per il nome: una scheda vecchia non deve colpire la lega della sessione.
    if 'lega' not in request.POST:
        raise PermissionDenied
    name = request.POST.get('conferma', '')
    try:
        services.delete_league(member, name)
    except ValidationError as error:
        # Per una lega protetta la pagina mostra già il motivo al posto del modulo.
        extra = {'delete_error': ' '.join(error.messages)} if error.code == 'name' else {}
        return manage_error(request, member, season, typed_name=name, **extra)
    messages.success(request, _('Lega «%(name)s» eliminata.') % {'name': member.league.name})
    return back_to_menu(request, request.previous_league)
