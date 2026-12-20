"""Pagina personale «I miei piloti», visibile solo al giocatore collegato."""
from django.views.decorators.http import require_safe

from .views import league_required, render_report


@league_required
@require_safe
def my_drivers(request, member, season):
    # Nessun parametro utente: l'iscrizione arriva dall'account autenticato e il
    # modello mostra solo le coppie del titolare (``my_drivers`` di analytics).
    return render_report(request, member, season, 'game/my_drivers.html')
