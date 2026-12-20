from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from game import views, views_personal

urlpatterns = [
    path('login/', LoginView.as_view(
        template_name='game/login.html', authentication_form=views.LeagueLoginForm,
    ), name='login'),
    path('logout/', LogoutView.as_view(), name='logout'),
    path('', views.weekend, name='home'),
    path('gp/<int:weekend_id>/', views.weekend, name='weekend'),
    path('vota/<int:window_id>/', views.change_weekend, {'action': 'vote'}, name='vote'),
    path('chiudi/<int:window_id>/', views.change_weekend, {'action': 'close'}, name='close_window'),
    path('risultato/<int:session_id>/', views.change_weekend, {'action': 'publish'}, name='publish'),
    path('classifica/', views.standings, name='standings'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('miei-piloti/', views_personal.my_drivers, name='my_drivers'),
]
