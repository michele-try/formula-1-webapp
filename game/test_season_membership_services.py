"""Iscrizione, revoca e salvataggio dei voti nel perimetro di una stagione."""
from django.core.exceptions import PermissionDenied, ValidationError

from . import services
from .models import Prediction, Revision, Season, SeasonMembership
from .tests import WeekendTestCase


class SeasonMembershipServiceTests(WeekendTestCase):
    def test_vote_requires_active_season_membership_and_rejoin_preserves_vote(self):
        SeasonMembership.objects.filter(member=self.bruno).delete()
        ballot = self.ballot(self.pole, 'A')
        with self.assertRaises(PermissionDenied):
            services.vote(self.bruno, self.pole.window, ballot)
        self.assertFalse(Prediction.objects.filter(member=self.bruno).exists())
        other = Season.objects.create(year=2028)
        services.join_season(self.bruno, other.pk)
        with self.assertRaises(PermissionDenied):
            services.vote(self.bruno, self.pole.window, ballot)
        row = services.join_season(self.bruno, self.season.pk)
        services.vote(self.bruno, self.pole.window, ballot)
        revision = Revision.objects.get(prediction__member=self.bruno)
        services.leave_season(self.bruno, self.season.pk)
        row.refresh_from_db()
        self.assertFalse(row.active)
        with self.assertRaises(PermissionDenied):
            services.vote(self.bruno, self.pole.window, self.ballot(self.pole, 'B'))
        self.assertTrue(Revision.objects.filter(pk=revision.pk, current=True).exists())
        self.assertEqual(services.join_season(self.bruno, self.season.pk).pk, row.pk)
        services.vote(self.bruno, self.pole.window, self.ballot(self.pole, 'B'))
        revision.refresh_from_db()
        self.assertFalse(revision.current)
        self.assertEqual(Revision.objects.filter(prediction__member=self.bruno).count(), 2)

    def test_manager_cannot_withdraw_and_archived_season_is_closed(self):
        with self.assertRaises(PermissionDenied):
            services.leave_season(self.ada, self.season.pk)
        archived = Season.objects.create(year=2025, archived=True, scoring_rules='2025')
        with self.assertRaises(ValidationError):
            services.join_season(self.bruno, archived.pk)
        with self.assertRaises(ValidationError):
            services.leave_season(self.bruno, archived.pk)
