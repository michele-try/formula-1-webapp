"""Profilo personale con nome utente fisso e cambio password."""
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .models import Season
from .views import active_members, league_required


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
        'password_form': password_form,
    })
