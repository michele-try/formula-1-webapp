from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models as m
from django.utils.translation import gettext_lazy

from .scoring import DEFAULT_RULES, RULES

# Particelle che fanno parte del cognome ("de Vries", "van der Garde", "di Grassi").
SURNAME_PARTICLES = frozenset({
    'de', 'del', 'della', 'der', 'den', 'di', 'da', 'dos', 'das', 'du',
    'van', 'von', 'le', 'la',
})
DEFAULT_TEAM_COLOR = '#888888'
hex_color = RegexValidator(r'^#[0-9A-Fa-f]{6}$', gettext_lazy('Usa un colore esadecimale nel formato #RRGGBB.'))


def surname_from(full_name, fallback):
    """Cognome da mostrare: ultima parola più le particelle minuscole che la precedono."""
    words = (full_name or '').split()
    if not words:
        return fallback
    start = len(words) - 1
    while start > 1 and words[start - 1] in SURNAME_PARTICLES:
        start -= 1
    return ' '.join(words[start:])[:40] or fallback


class Season(m.Model):
    year = m.PositiveSmallIntegerField(null=True, blank=True, unique=True)
    # Identificatore delle stagioni di prova indipendenti dall’anno.
    key = m.SlugField(max_length=60, unique=True, null=True, blank=True)
    archived = m.BooleanField(default=False)
    scoring_rules = m.CharField(
        max_length=5, choices=[(code, code) for code in RULES], default=DEFAULT_RULES,
    )

    @property
    def selector(self):
        return self.key or str(self.year)


class Weekend(m.Model):
    season = m.ForeignKey(Season, on_delete=m.CASCADE)
    round_no = m.PositiveSmallIntegerField()
    name = m.CharField(max_length=60)
    circuit = m.CharField(max_length=80)
    event_date = m.DateField(null=True, blank=True)

    class Meta:
        unique_together = [('season', 'round_no')]
        ordering = ['round_no']


class VotingWindow(m.Model):
    opens_at = m.DateTimeField(null=True)
    closes_at = m.DateTimeField(null=True)
    closed_at = m.DateTimeField(null=True)

    @property
    def manual(self):
        return self.opens_at is not None and self.closes_at is None

    @property
    def deadline(self):
        return self.closed_at or self.closes_at

    def is_open_at(self, now):
        return (
            self.opens_at is not None and self.opens_at <= now
            and (self.deadline is None or now < self.deadline)
        )

    class Meta:
        constraints = [
            m.CheckConstraint(condition=(
                m.Q(opens_at__isnull=True, closes_at__isnull=True, closed_at__isnull=True)
                | m.Q(opens_at__isnull=False, closes_at__isnull=False, opens_at__lt=m.F('closes_at'))
                | (m.Q(opens_at__isnull=False, closes_at__isnull=True)
                   & (m.Q(closed_at__isnull=True) | m.Q(closed_at__gte=m.F('opens_at'))))
            ), name='valid_window')
        ]


class Session(m.Model):
    weekend = m.ForeignKey(Weekend, on_delete=m.CASCADE, related_name='sessions')
    window = m.ForeignKey(VotingWindow, on_delete=m.PROTECT)
    kind = m.CharField(max_length=4, choices=[('pole', 'Pole'), ('race', 'Podio')])
    # Sessione senza esito (qualifica senza Q3 valido, gara annullata): nessun
    # punto, esclusa dalla precisione e dal bonus combinato del weekend.
    cancelled = m.BooleanField(default=False)

    class Meta:
        unique_together = [('weekend', 'kind')]
        ordering = ['kind']


class Driver(m.Model):
    code = m.CharField(max_length=3, unique=True)
    name = m.CharField(max_length=60)
    # Cognome mostrato nei pronostici ("Leclerc", "de Vries"); se lasciato vuoto
    # viene ricavato dal nome completo al salvataggio, in ultima istanza dal codice.
    short_name = m.CharField(max_length=40, blank=True)

    def save(self, *args, **kwargs):
        if not self.short_name.strip():
            self.short_name = surname_from(self.name, self.code)
        super().save(*args, **kwargs)

    class Meta:
        constraints = [
            m.CheckConstraint(condition=~m.Q(short_name=''), name='driver_short_name_not_empty'),
        ]


class Team(m.Model):
    name = m.CharField(max_length=60, unique=True)
    color = m.CharField(max_length=7, default=DEFAULT_TEAM_COLOR, validators=[hex_color])


class SessionEntry(m.Model):
    ACTIVE, REPLACED, WITHDRAWN = 'active', 'replaced', 'withdrawn'

    session = m.ForeignKey(Session, on_delete=m.CASCADE, related_name='entries')
    driver = m.ForeignKey(Driver, on_delete=m.PROTECT)
    team = m.ForeignKey(Team, null=True, on_delete=m.PROTECT)
    number = m.PositiveSmallIntegerField(null=True)
    # Solo le iscrizioni attive sono selezionabili per voti e risultati. Le altre
    # restano per conservare i voti già espressi, che non producono punti.
    status = m.CharField(max_length=9, default=ACTIVE, choices=[
        (ACTIVE, 'Partecipa'), (REPLACED, 'Sostituito'), (WITHDRAWN, 'Non partecipa'),
    ])
    replaces = m.OneToOneField(
        'self', null=True, blank=True, on_delete=m.PROTECT, related_name='substitute',
    )

    @property
    def active(self):
        return self.status == self.ACTIVE

    @property
    def color(self):
        return self.team.color if self.team_id else DEFAULT_TEAM_COLOR

    class Meta:
        unique_together = [('session', 'driver')]
        constraints = [m.UniqueConstraint(
            fields=['session', 'number'], condition=m.Q(status='active'),
            name='unique_active_number',
        )]


class GridPosition(m.Model):
    """Posizione sulla griglia di partenza della gara. Con le regole 2027 determina i guadagni."""
    session = m.ForeignKey(Session, on_delete=m.CASCADE, related_name='grid_positions')
    # CASCADE: annullare una sostituzione elimina il sostituto anche se era in griglia.
    entry = m.OneToOneField(SessionEntry, on_delete=m.CASCADE, related_name='grid_position')
    position = m.PositiveSmallIntegerField()
    # Classifica della qualifica: partire più indietro indica una penalità. Vuota se la fonte non la dà.
    qualifying = m.PositiveSmallIntegerField(null=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=['session', 'position'], name='unique_grid_position'),
            m.CheckConstraint(condition=m.Q(position__gte=1), name='grid_position_from_one'),
        ]


class League(m.Model):
    name = m.CharField(max_length=60, unique=True)
    # Gestore della lega: accetta e rimuove gli iscritti. È un ruolo distinto da
    # Membership.manager, che chiude i voti e pubblica i risultati.
    owner = m.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=m.PROTECT, related_name='owned_leagues',
    )


class Membership(m.Model):
    user = m.ForeignKey(settings.AUTH_USER_MODEL, on_delete=m.CASCADE)
    league = m.ForeignKey(League, on_delete=m.CASCADE)
    manager = m.BooleanField(default=False)
    active = m.BooleanField(default=True)
    # Giocatore importato esclusivamente per conservare i pronostici storici.
    historical_only = m.BooleanField(default=False)

    class Meta:
        unique_together = [('league', 'user')]


class JoinRequest(m.Model):
    """Richiesta in attesa: accettarla o rifiutarla la cancella."""
    league = m.ForeignKey(League, on_delete=m.CASCADE, related_name='join_requests')
    user = m.ForeignKey(settings.AUTH_USER_MODEL, on_delete=m.CASCADE, related_name='join_requests')
    created_at = m.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [m.UniqueConstraint(fields=['league', 'user'], name='unique_join_request')]


class SeasonMembership(m.Model):
    member = m.ForeignKey(Membership, on_delete=m.CASCADE, related_name='season_memberships')
    season = m.ForeignKey(Season, on_delete=m.CASCADE, related_name='memberships')
    active = m.BooleanField(default=True)

    class Meta:
        constraints = [m.UniqueConstraint(fields=['member', 'season'], name='unique_season_member')]


class Prediction(m.Model):
    member = m.ForeignKey(Membership, on_delete=m.CASCADE)
    session = m.ForeignKey(Session, on_delete=m.CASCADE)

    class Meta:
        unique_together = [('member', 'session')]


class Revision(m.Model):
    prediction = m.ForeignKey(Prediction, on_delete=m.CASCADE, related_name='revisions')
    submitted_at = m.DateTimeField(null=True)
    batch_id = m.UUIDField()
    partial_confirmed = m.BooleanField(default=False)
    current = m.BooleanField(default=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=['prediction'], condition=m.Q(current=True), name='one_current')
        ]


class Positions(m.Model):
    entry = m.ForeignKey(SessionEntry, on_delete=m.PROTECT)
    slot = m.CharField(max_length=4)

    class Meta:
        abstract = True


class Pick(Positions):
    revision = m.ForeignKey(Revision, on_delete=m.CASCADE, related_name='picks')
    historical_duplicate = m.BooleanField(default=False)

    class Meta:
        unique_together = [('revision', 'slot')]
        constraints = [m.UniqueConstraint(
            fields=['revision', 'entry'], condition=m.Q(historical_duplicate=False),
            name='unique_regular_pick_per_driver',
        )]


class ResultVersion(m.Model):
    session = m.ForeignKey(Session, on_delete=m.CASCADE)
    author = m.ForeignKey(Membership, on_delete=m.PROTECT)
    published_at = m.DateTimeField(auto_now_add=True)
    official = m.BooleanField(default=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=['session'], condition=m.Q(official=True), name='one_official')
        ]


class SessionResult(Positions):
    version = m.ForeignKey(ResultVersion, on_delete=m.CASCADE, related_name='results')

    class Meta:
        unique_together = [('version', 'slot'), ('version', 'entry')]


class SessionScore(m.Model):
    prediction = m.OneToOneField(Prediction, primary_key=True, on_delete=m.CASCADE)
    base = m.PositiveSmallIntegerField()
    podium_bonus = m.PositiveSmallIntegerField(default=0)
    combined_bonus = m.PositiveSmallIntegerField(default=0)
    # Posizioni guadagnate in gara dai piloti indovinati (regole 2027).
    gain = m.PositiveSmallIntegerField(default=0)

    @property
    def points(self):
        return self.base + self.podium_bonus + self.combined_bonus + self.gain
