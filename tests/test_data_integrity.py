"""Testes isolados das proteções SQLite introduzidas na etapa 7.3."""
import sqlite3
import unittest

from migrations.data_integrity import TRIGGERS, enable_sqlite_foreign_keys


class DataIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        enable_sqlite_foreign_keys(self.connection, None)
        self.connection.executescript("""
            CREATE TABLE branch (id INTEGER PRIMARY KEY);
            CREATE TABLE sale (id INTEGER PRIMARY KEY);
            CREATE TABLE sale_payment (
                id INTEGER PRIMARY KEY, sale_id INTEGER NOT NULL REFERENCES sale(id),
                branch_id INTEGER REFERENCES branch(id)
            );
            CREATE TABLE sale_refund (
                id INTEGER PRIMARY KEY, sale_id INTEGER NOT NULL REFERENCES sale(id),
                payment_id INTEGER REFERENCES sale_payment(id),
                branch_id INTEGER REFERENCES branch(id)
            );
            CREATE TABLE commission_payment (id INTEGER PRIMARY KEY);
            CREATE TABLE commission_payment_item (
                id INTEGER PRIMARY KEY, payment_id INTEGER REFERENCES commission_payment(id),
                sale_id INTEGER REFERENCES sale(id), branch_id INTEGER REFERENCES branch(id)
            );
            CREATE TABLE sale_reopen_request (id INTEGER PRIMARY KEY, sale_id INTEGER);
            CREATE TABLE sale_responsibility_request (id INTEGER PRIMARY KEY, sale_id INTEGER);
            CREATE TABLE sale_commission_history (id INTEGER PRIMARY KEY, sale_id INTEGER);
            CREATE TABLE sale_branch_assignment (id INTEGER PRIMARY KEY, sale_id INTEGER);
            CREATE TABLE sale_discount (id INTEGER PRIMARY KEY, sale_id INTEGER);
            CREATE TABLE operational_job (id INTEGER PRIMARY KEY, sale_id INTEGER);
        """)
        for statement in TRIGGERS.values():
            self.connection.execute(statement)

    def tearDown(self):
        self.connection.close()

    def test_foreign_keys_are_enabled_for_each_connection(self):
        self.assertEqual(self.connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                "INSERT INTO sale_payment(id, sale_id) VALUES (1, 999)"
            )

    def test_financial_movements_cannot_be_deleted(self):
        self.connection.execute("INSERT INTO sale(id) VALUES (1)")
        self.connection.execute("INSERT INTO branch(id) VALUES (1)")
        self.connection.execute(
            "INSERT INTO sale_payment(id, sale_id, branch_id) VALUES (1, 1, 1)"
        )
        self.connection.execute(
            "INSERT INTO sale_refund(id, sale_id, payment_id, branch_id) VALUES (1, 1, 1, 1)"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute("DELETE FROM sale_payment WHERE id=1")
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute("DELETE FROM sale_refund WHERE id=1")

    def test_commission_settlement_history_cannot_be_deleted(self):
        self.connection.execute("INSERT INTO commission_payment(id) VALUES (1)")
        self.connection.execute("INSERT INTO sale(id) VALUES (1)")
        self.connection.execute("INSERT INTO branch(id) VALUES (1)")
        self.connection.execute(
            "INSERT INTO commission_payment_item(id, payment_id, sale_id, branch_id) "
            "VALUES (1, 1, 1, 1)"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute("DELETE FROM commission_payment_item WHERE id=1")
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute("DELETE FROM commission_payment WHERE id=1")

    def test_sale_with_financial_history_cannot_be_deleted(self):
        self.connection.execute("INSERT INTO sale(id) VALUES (1)")
        self.connection.execute("INSERT INTO branch(id) VALUES (1)")
        self.connection.execute(
            "INSERT INTO sale_payment(id, sale_id, branch_id) VALUES (1, 1, 1)"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute("DELETE FROM sale WHERE id=1")

    def test_sale_with_transfer_history_cannot_be_deleted(self):
        self.connection.execute("INSERT INTO sale(id) VALUES (1)")
        self.connection.execute(
            "INSERT INTO sale_responsibility_request(id, sale_id) VALUES (1, 1)"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute("DELETE FROM sale WHERE id=1")

    def test_operational_and_financial_audit_history_cannot_be_deleted(self):
        self.connection.execute("INSERT INTO sale(id) VALUES (1)")
        for table in (
            "sale_reopen_request", "sale_commission_history",
            "sale_branch_assignment", "sale_responsibility_request", "sale_discount",
        ):
            self.connection.execute(
                f"INSERT INTO {table}(id, sale_id) VALUES (1, 1)"
            )
            with self.assertRaises(sqlite3.IntegrityError):
                self.connection.execute(f"DELETE FROM {table} WHERE id=1")

    def test_branch_attribution_is_immutable(self):
        self.connection.execute("INSERT INTO sale(id) VALUES (1)")
        self.connection.execute("INSERT INTO branch(id) VALUES (1)")
        self.connection.execute("INSERT INTO branch(id) VALUES (2)")
        self.connection.execute(
            "INSERT INTO sale_payment(id, sale_id, branch_id) VALUES (1, 1, 1)"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                "UPDATE sale_payment SET branch_id=2 WHERE id=1"
            )


if __name__ == "__main__":
    unittest.main()
