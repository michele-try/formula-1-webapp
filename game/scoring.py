"""Regolamenti storici del gioco e calcolo puro dei punti di una sessione."""
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Mapping


@dataclass(frozen=True)
class ScoringRules:
    points: Mapping[str, int]
    podium_bonus: int
    combined_bonus: int = 5
    combined_pole_bonus: int = 2
    combined_race_bonus: int = 1
    # Ogni posizione esatta del podio vale anche le posizioni guadagnate dalla partenza.
    gains: bool = False
    # Massimo di posizioni guadagnate che un pilota può valere; None = nessun massimo.
    max_gain: int | None = None
    # Dimezza il guadagno di chi parte più indietro della sua qualifica.
    halve_penalized: bool = True

    @property
    def podium_share(self):
        """Quota del bonus podio attribuita a ciascuna delle tre posizioni."""
        return self.podium_bonus // 3

    @property
    def perfect_podium(self):
        """Punti di un podio esatto, bonus compreso ed esclusi i guadagni."""
        return sum(self.points[slot] for slot in ('P1', 'P2', 'P3')) + self.podium_bonus

    @property
    def perfect_weekend(self):
        """Punti di pole e podio esatti nello stesso weekend."""
        return self.points['pole'] + self.perfect_podium + self.combined_bonus


# Nessun bonus weekend: i 6 punti del podio esatto spettano anche con la pole sbagliata.
RULES_2027 = ScoringRules(
    MappingProxyType({'pole': 5, 'P1': 2, 'P2': 3, 'P3': 4}), 6, combined_bonus=0,
    combined_pole_bonus=0, combined_race_bonus=0, gains=True,
)
RULES = MappingProxyType({
    '2025': ScoringRules(MappingProxyType({'pole': 5, 'P1': 4, 'P2': 2, 'P3': 1}), 3),
    '2026': ScoringRules(MappingProxyType({'pole': 5, 'P1': 2, 'P2': 3, 'P3': 4}), 6),
    '2027': RULES_2027,
    # Come il 2027, con guadagno al massimo di 10 per pilota e nessuna distinzione per le penalità.
    '27bis': replace(RULES_2027, max_gain=10, halve_penalized=False),
})
DEFAULT_RULES = '2026'


@dataclass(frozen=True)
class ScoreParts:
    base: int
    podium_bonus: int
    combined_bonus: int
    gain: int = 0

    @property
    def bonus(self):
        return self.podium_bonus + self.combined_bonus + self.gain

    @property
    def points(self):
        return self.base + self.bonus


def position_gain(start, finish, qualifying=None, max_gain=None):
    """Posizioni guadagnate dalla griglia all'arrivo, fino a max_gain; le perdite valgono 0.

    Chi parte più indietro della sua qualifica è stato penalizzato: il guadagno si
    dimezza, arrotondato per difetto. Chi avanza per le penalità altrui lo tiene intero.
    Senza qualifica nessuna distinzione. Il massimo si applica prima del dimezzamento.
    """
    gain = max(0, start - finish)
    if max_gain is not None:
        gain = min(gain, max_gain)
    return gain // 2 if qualifying is not None and start > qualifying else gain


def score_session(rule, hits, kind, pole_hit=False, gains=None):
    """Calcola base e bonus dalle posizioni esatte di una sessione valutabile.

    gains: guadagno del pilota arrivato in ogni posizione, usato solo dalle regole che lo prevedono.
    """
    perfect = kind == 'race' and {'P1', 'P2', 'P3'}.issubset(hits)
    return ScoreParts(
        base=sum(rule.points[slot] for slot in hits),
        podium_bonus=rule.podium_bonus if perfect else 0,
        combined_bonus=rule.combined_bonus if perfect and pole_hit else 0,
        gain=sum((gains or {}).get(slot, 0) for slot in hits) if rule.gains else 0,
    )
