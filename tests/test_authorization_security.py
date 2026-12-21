"""Testes unitários das regras de escopo de filial em autorização."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from services import authorization


def make_user(role, primary_branch_id=None, extra_branch_ids=()):
    primary = (
        SimpleNamespace(id=primary_branch_id, is_active=True)
        if primary_branch_id else None
    )
    accesses = [
        SimpleNamespace(
            branch_id=branch_id,
            branch=SimpleNamespace(is_active=True),
        )
        for branch_id in extra_branch_ids
    ]
    return SimpleNamespace(
        id=10,
        role=role,
        access_role=SimpleNamespace(slug=role, is_active=True),
        is_authenticated=True,
        active=True,
        primary_branch=primary,
        branch_accesses=accesses,
    )


class BranchAuthorizationTests(TestCase):
    @patch.object(authorization, "has_permission", return_value=True)
    def test_manager_remains_limited_even_with_view_all_permission(self, _permission):
        user = make_user("gerencia", primary_branch_id=1, extra_branch_ids=(2,))

        self.assertEqual(authorization.branch_ids_for_user(user), {1, 2})
        self.assertTrue(authorization.can_access_branch(1, user))
        self.assertTrue(authorization.can_access_branch(2, user))
        self.assertFalse(authorization.can_access_branch(3, user))

    @patch.object(authorization, "has_permission", return_value=True)
    def test_administrator_keeps_global_branch_scope(self, _permission):
        user = make_user("admin")

        self.assertIsNone(authorization.branch_ids_for_user(user))
        self.assertTrue(authorization.can_access_branch(999, user))

    @patch.object(authorization, "has_permission", return_value=True)
    def test_explicit_global_permission_remains_available_to_other_roles(self, _permission):
        user = make_user("auditoria", primary_branch_id=1)

        self.assertIsNone(authorization.branch_ids_for_user(user))
        self.assertTrue(authorization.can_access_branch(999, user))

    @patch.object(authorization, "branch_ids_for_user", return_value={1})
    @patch.object(authorization, "has_permission")
    def test_seller_can_access_order_responsible_for_outside_own_branch(
        self, permission, _branch_scope
    ):
        permission.side_effect = lambda code, user=None: code == "sales.view_own"
        user = make_user("vendedor", primary_branch_id=1)
        sale = SimpleNamespace(
            responsible_branch_id=2,
            origin_branch_id=2,
            responsible_id=user.id,
            seller_id=99,
        )

        self.assertTrue(authorization.can_access_sale(sale, user))

    @patch.object(authorization, "branch_ids_for_user", return_value={1})
    @patch.object(authorization, "has_permission")
    def test_manager_cannot_access_order_outside_scope_even_if_responsible(
        self, permission, _branch_scope
    ):
        permission.side_effect = lambda code, user=None: code == "sales.view_own"
        user = make_user("gerencia", primary_branch_id=1)
        sale = SimpleNamespace(
            responsible_branch_id=2,
            origin_branch_id=2,
            responsible_id=user.id,
            seller_id=99,
        )

        self.assertFalse(authorization.can_access_sale(sale, user))

    @patch.object(authorization, "branch_ids_for_user", return_value={1})
    @patch.object(authorization, "has_permission")
    def test_seller_order_query_includes_only_their_responsible_orders_outside_scope(
        self, permission, _branch_scope
    ):
        from unittest.mock import MagicMock

        permission.side_effect = lambda code, user=None: code == "sales.view_own"
        user = make_user("vendedor", primary_branch_id=1)
        query = MagicMock()
        query.filter.return_value = query

        authorization.sale_scope_query(query, user)

        branch_filter = query.filter.call_args_list[0][0][0]
        sql = str(branch_filter)
        self.assertIn("sales.responsible_id", sql)
        self.assertIn(" OR ", sql)

    @patch.object(authorization, "has_permission", return_value=False)
    def test_manager_without_branch_links_has_empty_scope(self, _permission):
        user = make_user("gerencia")

        self.assertEqual(authorization.branch_ids_for_user(user), set())
        self.assertFalse(authorization.can_access_branch(1, user))


if __name__ == "__main__":
    import unittest
    unittest.main()
