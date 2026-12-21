"""Testes unitários das regras compartilhadas da etapa 7.4."""
import unittest
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch
from models import User
from services.authorization import (
    commission_branch_scope_query, commission_payment_branch_scope_query,
)
from services.operational import user_can_access_operational_sale
from services.financials import sale_responsible_branch_id, refresh_sale_financial_state
from routes.sales import _apply_branch_transfer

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

    def test_approved_branch_transfer_keeps_requester_as_order_responsible(self):
        order = SimpleNamespace(
            id=55, customer_id=7, responsible_branch_id=2,
            origin_branch_id=1, responsible_id=20
        )
        item = SimpleNamespace(
            sale=order, destination_branch_id=3, requested_by_id=10,
            previous_branch_id=2, new_responsible_id=None,
            reviewed_by_id=None, reviewed_at=None, status="pending",
            reason="Solicitação do vendedor para sua filial",
        )
        actor = SimpleNamespace(id=30)
        assignment = SimpleNamespace()

        with patch("routes.sales.OperationalJob") as operational_job, \
             patch("routes.sales.SaleBranchAssignment", return_value=assignment) as assignment_model, \
             patch("routes.sales.db.session.add") as add:
            operational_job.query.filter_by.return_value.first.return_value = None
            _apply_branch_transfer(item, actor, "approved")

        self.assertEqual(order.customer_id, 7)
        self.assertEqual(order.origin_branch_id, 1)
        self.assertEqual(order.responsible_branch_id, 3)
        self.assertEqual(order.responsible_id, 10)
        self.assertEqual(item.new_responsible_id, 10)
        self.assertEqual(item.reviewed_by_id, 30)
        self.assertEqual(item.status, "approved")
        self.assertEqual(assignment_model.call_args.kwargs["assigned_by_id"], 30)
        add.assert_called_once_with(assignment)

    def _commission_sale(self, role="vendedor", delivered=False, creator_role="vendedor", paid_amount="100.00"):
        now = datetime.utcnow()
        responsible = SimpleNamespace(id=20, role=role, access_role=None)
        creator = SimpleNamespace(id=10, role=creator_role, access_role=None)
        payment = SimpleNamespace(
            amount=Decimal(paid_amount), status="active",
            paid_at=now, created_at=now, method="pix", credit_installments=None,
        )
        return SimpleNamespace(
            total=Decimal("100.00"), payments=[payment], refunds=[],
            status="sold", delivered=delivered, payment_confirmed=True,
            paid_confirmed_at=None, payment_status="pending",
            payment_method=None, credit_installments=None, paid_at=None,
            commission_rate=Decimal("10.00"), commission_amount=Decimal("0.00"),
            commission_paid=False, commission_user_id=None,
            commission_finalized_at=None, commission_earned_at=None,
            responsible=responsible, seller=creator, seller_id=10,
        )

    def test_commission_waits_for_delivery_even_when_fully_paid(self):
        sale = self._commission_sale(delivered=False)
        refresh_sale_financial_state(sale)
        self.assertEqual(sale.commission_amount, Decimal("0.00"))
        self.assertIsNone(sale.commission_user_id)
        self.assertIsNone(sale.commission_finalized_at)

    def test_commission_waits_for_full_payment_even_when_delivered(self):
        sale = self._commission_sale(delivered=True, paid_amount="50.00")
        refresh_sale_financial_state(sale)
        self.assertEqual(sale.commission_amount, Decimal("0.00"))
        self.assertIsNone(sale.commission_user_id)
        self.assertIsNone(sale.commission_finalized_at)

    def test_admin_completion_does_not_create_commission(self):
        sale = self._commission_sale(role="admin", delivered=True)
        refresh_sale_financial_state(sale)
        self.assertIsNone(sale.commission_user_id)
        self.assertEqual(sale.commission_amount, Decimal("0.00"))

    def test_seller_receives_commission_only_after_payment_and_delivery(self):
        sale = self._commission_sale(delivered=True)
        refresh_sale_financial_state(sale)
        self.assertEqual(sale.commission_user_id, 20)
        self.assertEqual(sale.commission_amount, Decimal("10.00"))
        self.assertIsNotNone(sale.commission_finalized_at)

    def test_admin_created_order_assigned_to_seller_before_completion(self):
        sale = self._commission_sale(
            role="vendedor", creator_role="admin", delivered=True
        )
        refresh_sale_financial_state(sale)
        self.assertEqual(sale.seller_id, 10)
        self.assertEqual(sale.commission_user_id, 20)
        self.assertEqual(sale.commission_amount, Decimal("10.00"))

    def test_manager_completion_freezes_without_commission(self):
        sale = self._commission_sale(role="gerencia", delivered=True)
        refresh_sale_financial_state(sale)
        self.assertIsNone(sale.commission_user_id)
        self.assertEqual(sale.commission_amount, Decimal("0.00"))
        sale.responsible = SimpleNamespace(id=30, role="vendedor", access_role=None)
        refresh_sale_financial_state(sale)
        self.assertIsNone(sale.commission_user_id)
        self.assertEqual(sale.commission_amount, Decimal("0.00"))

    def test_transfer_after_commission_acquisition_does_not_change_recipient(self):
        sale = self._commission_sale(delivered=True)
        refresh_sale_financial_state(sale)
        sale.responsible = SimpleNamespace(id=30, role="vendedor", access_role=None)
        refresh_sale_financial_state(sale)
        self.assertEqual(sale.commission_user_id, 20)

    def test_pending_commissions_follow_recipients_current_branch(self):
        query = Mock()
        query.join.return_value = query
        query.filter.return_value = query
        with patch("services.authorization.branch_ids_for_user", return_value={2}):
            result = commission_branch_scope_query(query, user=SimpleNamespace(id=99))
        self.assertIs(result, query)
        self.assertEqual(query.join.call_args.args[0], User)
        self.assertIn("commission_user_id", str(query.join.call_args.args[1]))
        self.assertIn("primary_branch_id", str(query.filter.call_args.args[0]))

    def test_paid_commission_history_follows_employees_current_branch(self):
        query = Mock()
        query.join.return_value = query
        query.filter.return_value = query
        with patch("services.authorization.branch_ids_for_user", return_value={2}):
            result = commission_payment_branch_scope_query(query, user=SimpleNamespace(id=99))
        self.assertIs(result, query)
        self.assertEqual(query.join.call_args.args[0], User)
        self.assertIn("employee_id", str(query.join.call_args.args[1]))
        self.assertIn("primary_branch_id", str(query.filter.call_args.args[0]))

if __name__=="__main__":
    unittest.main()
