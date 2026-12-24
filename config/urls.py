from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from game import views, views_account, views_league, views_personal
from game.circuits import track_for
from game.models import Weekend

urlpatterns = [
    path('lingua/', views.change_language, name='set_language'),
    path('login/', LoginView.as_view(
        template_name='game/login.html', authentication_form=views.LeagueLoginForm,
        extra_context={'track': track_for(Weekend(circuit='Monza'))},
    ), name='login'),
    path('logout/', LogoutView.as_view(), name='logout'),
    path('account/', views_account.account, name='account'),
    path('account/lega/', views_league.manage, name='league_manage'),
    path('account/lega/nome/', views_league.rename, name='league_rename'),
    path('account/lega/esci/', views_league.leave, name='league_leave'),
    path('account/lega/elimina/', views_league.delete, name='league_delete'),
    path('account/lega/richieste/<int:request_id>/accetta/', views_league.answer_request, {'accept': True},
         name='league_accept'),
    path('account/lega/richieste/<int:request_id>/rifiuta/', views_league.answer_request, {'accept': False},
         name='league_reject'),
    path('account/lega/iscritti/<int:member_id>/rimuovi/', views_league.remove, name='league_remove'),
    path('lega/<int:league_id>/richiesta/', views_league.join, name='league_join'),
    path('stagione/<int:season_id>/iscrizione/', views_account.change_enrollment, name='season_enrollment'),
    path('', views.weekend, name='home'),
    path('gp/<int:weekend_id>/', views.weekend, name='weekend'),
    path('vota/<int:window_id>/', views.change_weekend, {'action': 'vote'}, name='vote'),
    path('chiudi/<int:window_id>/', views.change_weekend, {'action': 'close'}, name='close_window'),
    path('chiudi/<int:window_id>/tra-un-minuto/', views.change_weekend, {'action': 'schedule'}, name='schedule_close'),
    path('risultato/<int:session_id>/', views.change_weekend, {'action': 'publish'}, name='publish'),
    path('stagione/<int:season_id>/reset/', views.reset_season, name='reset_season'),
    path('classifica/', views.standings, name='standings'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('miei-piloti/', views_personal.my_drivers, name='my_drivers'),
]
