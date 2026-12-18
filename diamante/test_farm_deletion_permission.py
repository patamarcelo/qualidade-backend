"""Regression tests for dedicated AP deletion and independent fiscal administration."""
from types import SimpleNamespace
from unittest import TestCase

from diamante.farm_applicacoes.management import (
    can_delete_application, can_admin_fiscal_receipts,
)


class FarmDeletionPermissionTests(TestCase):
    def user(self, uid, **claims):
        return SimpleNamespace(uid=uid, custom_claims=claims)

    def test_only_current_owner_with_admin_claim_can_delete(self):
        self.assertTrue(can_delete_application(self.user(
            "EL9jzYEVpXa0F4IGO3kCiG2slGU2", admin=True)))
        self.assertFalse(can_delete_application(self.user(
            "EL9jzYEVpXa0F4IGO3kCiG2slGU2", admin=False)))
        self.assertFalse(can_delete_application(self.user(
            "FQWCzNnIteOofQDdodTR1W1ADSH3", admin=True)))
        self.assertFalse(can_delete_application(self.user(
            "other-admin", admin=True, canDeleteFarmApplicacoes=True,
            canCancelFarmApplicacoes=True)))

    def test_fiscal_admin_scope_unchanged(self):
        for uid in ("FQWCzNnIteOofQDdodTR1W1ADSH3", "EL9jzYEVpXa0F4IGO3kCiG2slGU2"):
            with self.subTest(uid=uid):
                self.assertTrue(can_admin_fiscal_receipts(self.user(
                    uid, admin=True, canAccessFarmApplicacoes=True)))
                self.assertFalse(can_admin_fiscal_receipts(self.user(
                    uid, admin=True, canAccessFarmApplicacoes=True,
                    farmApplicacoesOnly=True)))
        self.assertFalse(can_admin_fiscal_receipts(self.user(
            "other-admin", admin=True, canAccessFarmApplicacoes=True)))
