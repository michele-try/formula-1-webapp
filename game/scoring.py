"""Regolamenti storici del gioco e calcolo puro dei punti di una sessione."""
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping


@dataclass(frozen=True)
class ScoringRules:
    points: Mapping[str, int]
    podium_bonus: int
    combined_bonus: int = 5
    combined_pole_bonus: int = 2
    combined_race_bonus: int = 1

    @property
    def perfect_podium(self):
        """Punti di un podio esatto, bonus compreso."""
        return sum(self.points[slot] for slot in ('P1', 'P2', 'P3')) + self.podium_bonus

    @property
    def perfect_weekend(self):
        """Punti di pole e podio esatti nello stesso weekend."""
        return self.points['pole'] + self.perfect_podium + self.combined_bonus


RULES = MappingProxyType({
    '2025': ScoringRules(MappingProxyType({'pole': 5, 'P1': 4, 'P2': 2, 'P3': 1}), 3),
    '2026': ScoringRules(MappingProxyType({'pole': 5, 'P1': 2, 'P2': 3, 'P3': 4}), 6),
})
DEFAULT_RULES = '2026'


@dataclass(frozen=True)
class ScoreParts:
    base: int
    podium_bonus: int
    combined_bonus: int

    @property
    def points(self):
        return self.base + self.podium_bonus + self.combined_bonus


def score_session(rule, hits, kind, pole_hit=False):
    """Calcola base e bonus dalle posizioni esatte di una sessione valutabile."""
    perfect = kind == 'race' and {'P1', 'P2', 'P3'}.issubset(hits)
    return ScoreParts(
        base=sum(rule.points[slot] for slot in hits),
        podium_bonus=rule.podium_bonus if perfect else 0,
        combined_bonus=rule.combined_bonus if perfect and pole_hit else 0,
    )
