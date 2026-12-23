"""Profilo personale con nome utente fisso e cambio password."""
from urllib.parse import urlsplit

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
from .views import active_members, enrollment_status, league_required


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
        if request.POST.getlist('azione') != ['password'] or 'username' in request.POST:
            return HttpResponseBadRequest(_('Azione sconosciuta.'))

        with transaction.atomic():
            # Ricontrolla iscrizione e credenziali dopo eventuali modifiche concorrenti.
            current = active_members().select_for_update().filter(
                pk=member.pk, user=request.user,
            ).first()
            if current is None:
                raise PermissionDenied
            password_form = PasswordChangeForm(current.user, request.POST)
            if password_form.is_valid():
                user = password_form.save(commit=False)
                user.save(update_fields=['password'])
                update_session_auth_hash(request, user)
                messages.success(request, _('Password aggiornata.'))
                return redirect(request.get_full_path())

    return render(request, 'game/account.html', {
        'member': member, 'season': season, 'seasons': seasons,
        'season_enrollments': [
            {'season': item, 'status': enrollment_status(member, item)} for item in seasons
        ],
        'enrollment_status': enrollment_status(member, season),
        'password_form': password_form,
    })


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
    return redirect(f'{reverse("account")}?stagione={target.selector}')
