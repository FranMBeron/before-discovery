import unittest

from harness.budget import ActionId, TrialBudget


class TrialBudgetTests(unittest.TestCase):
    def setUp(self):
        self.budget = TrialBudget("trial-1", 10)
        self.first = ActionId("trial-1", "step-1")
        self.second = ActionId("trial-1", "step-2")

    def test_pending_and_spent_tokens_share_the_limit(self):
        self.assertTrue(self.budget.reserve(self.first, 7))
        with self.assertRaises(ValueError):
            self.budget.reserve(self.second, 4)
        self.assertTrue(self.budget.reserve(self.second, 3))
        self.assertEqual(self.budget.remaining, 0)
        self.assertTrue(self.budget.close(self.first, 5))
        self.assertEqual(self.budget.spent, 5)
        self.assertEqual(self.budget.reserved, 3)
        self.assertEqual(self.budget.remaining, 2)
        third = ActionId("trial-1", "step-3")
        with self.assertRaises(ValueError):
            self.budget.reserve(third, 3)
        self.assertTrue(self.budget.reserve(third, 2))

    def test_retry_cannot_double_charge_or_reopen_an_action(self):
        self.budget.reserve(self.first, 10)
        self.assertFalse(self.budget.reserve(self.first, 10))
        with self.assertRaises(ValueError):
            self.budget.reserve(self.first, 9)
        self.assertTrue(self.budget.close(self.first, 6))
        same_id = ActionId("trial-1", "step-1")
        self.assertFalse(self.budget.close(same_id, 6))
        self.assertFalse(self.budget.reserve(same_id, 10))
        with self.assertRaises(ValueError):
            self.budget.close(same_id, 4)
        self.assertEqual(self.budget.spent, 6)
        self.assertEqual(self.budget.remaining, 4)

    def test_trial_ownership_even_with_the_same_local_key(self):
        other = TrialBudget("trial-2", 10)
        foreign = ActionId("trial-2", "step-1")
        other.reserve(foreign, 8)
        with self.assertRaises(ValueError):
            self.budget.reserve(foreign, 8)
        self.budget.reserve(self.first, 8)
        with self.assertRaises(ValueError):
            self.budget.close(foreign, 1)
        with self.assertRaises(ValueError):
            self.budget.close(self.second, 1)
        self.budget.close(self.first, 2)
        self.assertEqual(self.budget.remaining, 8)
        self.assertEqual(other.remaining, 2)

    def test_invalid_receipt_keeps_the_reservation_until_reconciled(self):
        self.budget.reserve(self.first, 4)
        for used in (None, -1, 5, True, 2.0, "2"):
            with self.subTest(used=used), self.assertRaises(ValueError):
                self.budget.close(self.first, used)
        self.assertEqual(self.budget.reserved, 4)
        self.assertTrue(self.budget.close(self.first, 0))
        self.assertFalse(self.budget.close(self.first, 0))
        self.assertEqual(self.budget.remaining, 10)

    def test_positive_integer_limits_and_reservations(self):
        for tokens in (0, -1, True, 1.5, "3", None):
            with self.subTest(limit=tokens), self.assertRaises(ValueError):
                TrialBudget("trial-1", tokens)
            with self.subTest(reservation=tokens), self.assertRaises(ValueError):
                self.budget.reserve(self.first, tokens)
        self.budget.reserve(self.first, 10)
        self.budget.close(self.first, 10)
        with self.assertRaises(ValueError):
            self.budget.reserve(self.second, 1)

    def test_reject_missing_identity(self):
        for invalid in ("", "  ", None, 1):
            with self.subTest(trial=invalid), self.assertRaises(ValueError):
                TrialBudget(invalid, 10)
            with self.subTest(key=invalid), self.assertRaises(ValueError):
                ActionId("trial-1", invalid)
