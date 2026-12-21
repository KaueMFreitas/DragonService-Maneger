"""Testes unitários das regras compartilhadas da etapa 7.4."""
import unittest
from types import SimpleNamespace
from services.operational import user_can_access_operational_sale
from services.financials import sale_responsible_branch_id

class Stage74WorkflowRuleTests(unittest.TestCase):
    def setUp(self):
        self.sale=SimpleNamespace(seller_id=10,responsible_id=20,origin_branch_id=1,responsible_branch_id=2)
    def test_original_seller_keeps_operational_visibility_after_transfer(self):
        self.assertTrue(user_can_access_operational_sale(SimpleNamespace(id=10,role="vendedor"),self.sale))
    def test_new_responsible_can_access_operational_order(self):
        self.assertTrue(user_can_access_operational_sale(SimpleNamespace(id=20,role="vendedor"),self.sale))
    def test_unrelated_seller_cannot_access_operational_order(self):
        self.assertFalse(user_can_access_operational_sale(SimpleNamespace(id=30,role="vendedor"),self.sale))
    def test_non_seller_profiles_are_checked_by_branch_guard(self):
        self.assertTrue(user_can_access_operational_sale(SimpleNamespace(id=40,role="gerencia"),self.sale))
    def test_receivable_uses_current_responsible_branch(self):
        self.assertEqual(sale_responsible_branch_id(self.sale),2)
    def test_receivable_uses_origin_as_legacy_fallback(self):
        self.assertEqual(sale_responsible_branch_id(SimpleNamespace(responsible_branch_id=None,origin_branch_id=1)),1)

if __name__=="__main__":
    unittest.main()
