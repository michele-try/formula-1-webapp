"""Modifica delle credenziali dell'account autenticato."""
from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm, UsernameField
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from .models import League, Season
from .views import league_required


class UsernameChangeForm(forms.Form):
    username = get_user_model()._meta.get_field('username').formfield(
        form_class=UsernameField, label='Nuovo nome utente',
        validators=get_user_model()._meta.get_field('username').validators,
        widget=forms.TextInput(attrs={'autocomplete': 'username', 'autocapitalize': 'none'}),
    )

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, initial={'username': user.username}, **kwargs)
        self.user = user

    def clean_username(self):
        username = self.cleaned_data['username']
        # SQLite confronta senza distinzione di maiuscole solo i caratteri ASCII.
        # Il gruppo è piccolo: casefold copre anche i nomi internazionali.
        users = get_user_model().objects.exclude(pk=self.user.pk)
        if any(name.casefold() == username.casefold()
               for name in users.values_list('username', flat=True)):
            raise forms.ValidationError('Questo nome utente è già in uso.')
        return username


@league_required(allow_missing_season=True)
@require_http_methods(['GET', 'HEAD', 'POST'])
def account(request, member, season):
    seasons = list(Season.objects.order_by('-year'))
    name_form = UsernameChangeForm(member.user)
    password_form = PasswordChangeForm(member.user)
    if request.method == 'POST':
        # La stagione riguarda solo la navigazione: le credenziali appartengono
        # all'account e possono cambiare anche mentre si consulta lo storico.
        selected = request.GET.get('stagione')
        if selected is not None:
            season = next((item for item in seasons if str(item.year) == selected), None)
            if season is None:
                raise Http404
        action = request.POST.get('azione')
        if action not in ('nome', 'password'):
            return HttpResponseBadRequest('Azione sconosciuta.')

        with transaction.atomic():
            # Serializza le modifiche concorrenti del gruppo anche quando si usa PostgreSQL.
            League.objects.select_for_update().get(pk=member.league_id)
            user = get_user_model().objects.select_for_update().get(pk=member.user_id)
            if action == 'nome':
                name_form = UsernameChangeForm(user, request.POST)
                if name_form.is_valid():
                    user.username = name_form.cleaned_data['username']
                    try:
                        with transaction.atomic():
                            user.save(update_fields=['username'])
                    except IntegrityError:
                        name_form.add_error('username', 'Questo nome utente è già in uso.')
                    else:
                        messages.success(request, 'Nome utente aggiornato. Usalo al prossimo accesso.')
                        return redirect(request.get_full_path())
            else:
                password_form = PasswordChangeForm(user, request.POST)
                if password_form.is_valid():
                    password_form.save(commit=False)
                    user.save(update_fields=['password'])
                    update_session_auth_hash(request, user)
                    messages.success(request, 'Password aggiornata.')
                    return redirect(request.get_full_path())

    return render(request, 'game/account.html', {
        'member': member, 'season': season, 'seasons': seasons,
        'name_form': name_form, 'password_form': password_form,
    })
