"""Integridade referencial, proteção do histórico e atribuição financeira por filial."""
import sqlite3
from datetime import datetime
from pathlib import Path

from sqlalchemy import inspect, text
from extensions import db

VERSION = "2026_12_20_data_integrity_v1"


def enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
    """Ativa FKs em cada conexão física criada pelo pool SQLite."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()

TRIGGERS = {
    "trg_sale_payment_no_delete": """
        CREATE TRIGGER IF NOT EXISTS trg_sale_payment_no_delete
        BEFORE DELETE ON sale_payment
        BEGIN SELECT RAISE(ABORT, 'Recebimentos são históricos e não podem ser excluídos.'); END
    """,
    "trg_sale_refund_no_delete": """
        CREATE TRIGGER IF NOT EXISTS trg_sale_refund_no_delete
        BEFORE DELETE ON sale_refund
        BEGIN SELECT RAISE(ABORT, 'Estornos são históricos e não podem ser excluídos.'); END
    """,
    "trg_commission_payment_no_delete": """
        CREATE TRIGGER IF NOT EXISTS trg_commission_payment_no_delete
        BEFORE DELETE ON commission_payment
        BEGIN SELECT RAISE(ABORT, 'Quitações de comissão são históricas e não podem ser excluídas.'); END
    """,
    "trg_commission_payment_item_no_delete": """
        CREATE TRIGGER IF NOT EXISTS trg_commission_payment_item_no_delete
        BEFORE DELETE ON commission_payment_item
        BEGIN SELECT RAISE(ABORT, 'Itens de quitação são históricos e não podem ser excluídos.'); END
    """,
    "trg_sale_reopen_history_no_delete": """
        CREATE TRIGGER IF NOT EXISTS trg_sale_reopen_history_no_delete
        BEFORE DELETE ON sale_reopen_request
        BEGIN SELECT RAISE(ABORT, 'Histórico de reabertura não pode ser excluído.'); END
    """,
    "trg_sale_commission_history_no_delete": """
        CREATE TRIGGER IF NOT EXISTS trg_sale_commission_history_no_delete
        BEFORE DELETE ON sale_commission_history
        BEGIN SELECT RAISE(ABORT, 'Histórico de comissão não pode ser excluído.'); END
    """,
    "trg_sale_branch_assignment_no_delete": """
        CREATE TRIGGER IF NOT EXISTS trg_sale_branch_assignment_no_delete
        BEFORE DELETE ON sale_branch_assignment
        BEGIN SELECT RAISE(ABORT, 'Histórico de filial não pode ser excluído.'); END
    """,
    "trg_sale_responsibility_request_no_delete": """
        CREATE TRIGGER IF NOT EXISTS trg_sale_responsibility_request_no_delete
        BEFORE DELETE ON sale_responsibility_request
        BEGIN SELECT RAISE(ABORT, 'Histórico de responsabilidade não pode ser excluído.'); END
    """,
    "trg_sale_discount_no_delete": """
        CREATE TRIGGER IF NOT EXISTS trg_sale_discount_no_delete
        BEFORE DELETE ON sale_discount
        BEGIN SELECT RAISE(ABORT, 'Histórico de descontos não pode ser excluído.'); END
    """,
    "trg_sale_no_delete_with_history": """
        CREATE TRIGGER IF NOT EXISTS trg_sale_no_delete_with_history
        BEFORE DELETE ON sale
        WHEN EXISTS (SELECT 1 FROM sale_payment WHERE sale_id=OLD.id)
          OR EXISTS (SELECT 1 FROM sale_refund WHERE sale_id=OLD.id)
          OR EXISTS (SELECT 1 FROM sale_reopen_request WHERE sale_id=OLD.id)
          OR EXISTS (SELECT 1 FROM sale_responsibility_request WHERE sale_id=OLD.id)
          OR EXISTS (SELECT 1 FROM sale_commission_history WHERE sale_id=OLD.id)
          OR EXISTS (SELECT 1 FROM sale_branch_assignment WHERE sale_id=OLD.id)
          OR EXISTS (SELECT 1 FROM sale_discount WHERE sale_id=OLD.id)
          OR EXISTS (SELECT 1 FROM commission_payment_item WHERE sale_id=OLD.id)
          OR EXISTS (SELECT 1 FROM operational_job WHERE sale_id=OLD.id)
        BEGIN SELECT RAISE(ABORT, 'Pedido com histórico operacional ou financeiro não pode ser excluído.'); END
    """,
    "trg_sale_payment_branch_immutable": """
        CREATE TRIGGER IF NOT EXISTS trg_sale_payment_branch_immutable
        BEFORE UPDATE OF branch_id ON sale_payment
        WHEN OLD.branch_id IS NOT NEW.branch_id
        BEGIN SELECT RAISE(ABORT, 'A filial do recebimento é imutável.'); END
    """,
    "trg_sale_refund_branch_immutable": """
        CREATE TRIGGER IF NOT EXISTS trg_sale_refund_branch_immutable
        BEFORE UPDATE OF branch_id ON sale_refund
        WHEN OLD.branch_id IS NOT NEW.branch_id
        BEGIN SELECT RAISE(ABORT, 'A filial do estorno é imutável.'); END
    """,
    "trg_commission_item_branch_immutable": """
        CREATE TRIGGER IF NOT EXISTS trg_commission_item_branch_immutable
        BEFORE UPDATE OF branch_id ON commission_payment_item
        WHEN OLD.branch_id IS NOT NEW.branch_id
        BEGIN SELECT RAISE(ABORT, 'A filial da comissão quitada é imutável.'); END
    """,
}


def _backup_database():
    database = db.engine.url.database
    if not database or database == ":memory:":
        return None
    path = Path(database)
    if not path.is_file() or not inspect(db.engine).get_table_names():
        return None
    folder = path.parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    backup = folder / f"pre-data-integrity-{datetime.utcnow():%Y%m%dT%H%M%S%fZ}.db"
    source = sqlite3.connect(str(path))
    target = sqlite3.connect(str(backup))
    try:
        source.backup(target)
        target.commit()
    except Exception:
        target.close()
        source.close()
        if backup.exists():
            backup.unlink()
        raise
    else:
        target.close()
        source.close()
    print(f"Backup anterior à validação de integridade criado em: {backup}")
    return backup


def apply_data_integrity_migration():
    """Aplica backfills seguros, proteções históricas e validações sem apagar dados."""
    if db.engine.dialect.name != "sqlite":
        raise RuntimeError("A etapa 7.3 foi preparada para o SQLite utilizado pelo sistema.")

    tables = set(inspect(db.engine).get_table_names())
    required = {
        "sale", "sale_payment", "sale_refund", "branch", "commission_payment",
        "commission_payment_item", "sale_reopen_request", "sale_commission_history",
        "sale_branch_assignment", "sale_responsibility_request", "sale_discount", "operational_job",
    }
    missing = required - tables
    if missing:
        raise RuntimeError("Integridade não aplicada; tabelas ausentes: " + ", ".join(sorted(missing)))

    with db.engine.connect() as connection:
        applied = "schema_migration" in tables and connection.execute(
            text("SELECT 1 FROM schema_migration WHERE version=:version"),
            {"version": VERSION},
        ).first() is not None
    if applied:
        return False

    _backup_database()
    with db.engine.begin() as connection:
        # Registros legados sem filial recebem a filial histórica do pedido.
        connection.execute(text("""
            UPDATE sale_payment
            SET branch_id = (
                SELECT COALESCE(s.responsible_branch_id, s.origin_branch_id)
                FROM sale s WHERE s.id=sale_payment.sale_id
            )
            WHERE branch_id IS NULL
        """))
        # O estorno sempre acompanha a filial do recebimento original.
        # Corrige inclusive divergências legadas já preenchidas; não altera o pagamento.
        connection.execute(text("""
            UPDATE sale_refund
            SET branch_id = (
                SELECT p.branch_id FROM sale_payment p
                WHERE p.id=sale_refund.payment_id AND p.sale_id=sale_refund.sale_id
            )
            WHERE payment_id IS NOT NULL
              AND EXISTS (
                SELECT 1 FROM sale_payment p
                WHERE p.id=sale_refund.payment_id AND p.sale_id=sale_refund.sale_id
              )
        """))
        connection.execute(text("""
            UPDATE sale_refund
            SET branch_id = (
                SELECT COALESCE(s.responsible_branch_id, s.origin_branch_id)
                FROM sale s WHERE s.id=sale_refund.sale_id
            )
            WHERE branch_id IS NULL
        """))

        unresolved = connection.execute(text("""
            SELECT 'recebimento' AS kind, id FROM sale_payment WHERE branch_id IS NULL
            UNION ALL
            SELECT 'estorno' AS kind, id FROM sale_refund WHERE branch_id IS NULL
        """)).fetchall()
        if unresolved:
            sample = ", ".join(f"{row.kind} #{row.id}" for row in unresolved[:10])
            raise RuntimeError(
                "Migração interrompida: não foi possível atribuir filial com segurança a "
                + sample
            )

        mismatched_refunds = connection.execute(text("""
            SELECT r.id FROM sale_refund r
            JOIN sale_payment p ON p.id=r.payment_id
            WHERE r.sale_id != p.sale_id OR r.branch_id != p.branch_id
        """)).fetchall()
        if mismatched_refunds:
            ids = ", ".join(str(row.id) for row in mismatched_refunds[:10])
            raise RuntimeError(
                "Há estornos vinculados a pagamento de outro pedido ou filial divergente. "
                "Revisar IDs: " + ids
            )

        invalid_commission_branches = connection.execute(text("""
            SELECT item.id
            FROM commission_payment_item item
            JOIN sale s ON s.id=item.sale_id
            WHERE item.branch_id != COALESCE(s.origin_branch_id, s.responsible_branch_id)
        """)).fetchall()
        if invalid_commission_branches:
            ids = ", ".join(str(row.id) for row in invalid_commission_branches[:10])
            raise RuntimeError(
                "Há quitações de comissão fora da filial de origem histórica. "
                "Revisar itens: " + ids
            )

        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_sale_payment_branch_id ON sale_payment(branch_id)"
        ))
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_sale_refund_branch_id ON sale_refund(branch_id)"
        ))

        for ddl in TRIGGERS.values():
            connection.execute(text(ddl))

        connection.execute(text("""
            CREATE TABLE IF NOT EXISTS schema_migration (
                version VARCHAR(100) PRIMARY KEY,
                applied_at DATETIME NOT NULL
            )
        """))
        violations = connection.execute(text("PRAGMA foreign_key_check")).fetchall()
        if violations:
            sample = "; ".join(
                f"{row[0]} rowid={row[1]} -> {row[2]} (fk {row[3]})"
                for row in violations[:10]
            )
            raise RuntimeError(
                f"Validação de integridade encontrou {len(violations)} violação(ões) "
                f"de chave estrangeira: {sample}"
            )
        connection.execute(text(
            "INSERT INTO schema_migration(version, applied_at) VALUES (:version, :at)"
        ), {"version": VERSION, "at": datetime.utcnow().isoformat(sep=" ")})
    print("Integridade do banco validada: filiais financeiras, histórico protegido e FKs verificadas.")
    return True
