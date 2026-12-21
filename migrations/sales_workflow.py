"""Migração aditiva do fluxo de pedidos, transferências e recebimentos multi-filial."""
from datetime import datetime
import sqlite3
from pathlib import Path

from sqlalchemy import inspect, text
from extensions import db
from models import Permission, Role, RolePermission

VERSION = "2026_12_20_sales_workflow_v2"
PERMISSIONS = [
    ("sales.branch_transfer.request", "Solicitar transferência entre filiais", "sales"),
    ("sales.branch_transfer.approve", "Aprovar transferências entre filiais", "sales"),
    ("sales.discount.apply", "Conceder descontos dentro do saldo devedor", "sales"),
    ("sales.discount.approve", "Aprovar descontos acima do saldo devedor", "sales"),
    ("sales.payments.manage", "Corrigir, cancelar e estornar pagamentos", "sales"),
]
SELLER = {"sales.branch_transfer.request", "sales.discount.apply"}
MANAGER = {
    "sales.branch_transfer.request", "sales.branch_transfer.approve",
    "sales.discount.apply", "sales.discount.approve", "sales.payments.manage",
}


def _backup_database():
    if db.engine.dialect.name != "sqlite":
        return None
    database = db.engine.url.database
    if not database or database == ":memory:":
        return None
    source_path = Path(database)
    if not source_path.is_file():
        return None
    backup_dir = source_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = backup_dir / f"pre-sales-workflow-{stamp}.db"
    source = sqlite3.connect(str(source_path))
    destination = sqlite3.connect(str(backup_path))
    try:
        source.backup(destination)
        destination.commit()
    except Exception:
        destination.close()
        source.close()
        if backup_path.exists():
            backup_path.unlink()
        raise
    else:
        destination.close()
        source.close()
    print(f"Backup anterior ao fluxo de pedidos criado em: {backup_path}")
    return backup_path


def apply_sales_workflow_migration():
    """Adiciona atribuição de filial e auditoria sem reescrever movimentações existentes."""
    if db.engine.dialect.name != "sqlite":
        raise RuntimeError("O fluxo multi-filial de pedidos foi preparado para o SQLite atual.")

    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    required = {"sale", "sale_payment", "sale_refund", "sale_responsibility_request", "role", "permission", "role_permission"}
    missing_tables = required - tables
    if missing_tables:
        raise RuntimeError("Tabelas necessárias ausentes: " + ", ".join(sorted(missing_tables)))

    definitions = {
        "sale_payment": {
            "branch_id": "INTEGER REFERENCES branch(id) ON DELETE RESTRICT",
            "status": "VARCHAR(20) NOT NULL DEFAULT 'active'",
            "cancelled_at": "DATETIME",
            "cancelled_by_id": "INTEGER REFERENCES user(id) ON DELETE SET NULL",
            "cancel_reason": "TEXT",
        },
        "sale_refund": {
            "payment_id": "INTEGER REFERENCES sale_payment(id) ON DELETE RESTRICT",
            "branch_id": "INTEGER REFERENCES branch(id) ON DELETE RESTRICT",
        },
        "sale_responsibility_request": {
            "previous_branch_id": "INTEGER REFERENCES branch(id) ON DELETE SET NULL",
            "destination_branch_id": "INTEGER REFERENCES branch(id) ON DELETE RESTRICT",
        },
    }
    missing = {}
    for table, columns in definitions.items():
        existing = {column["name"] for column in inspector.get_columns(table)}
        missing[table] = {name: ddl for name, ddl in columns.items() if name not in existing}

    marker_exists = False
    if "schema_migration" in tables:
        with db.engine.connect() as connection:
            marker_exists = connection.execute(
                text("SELECT 1 FROM schema_migration WHERE version=:version"),
                {"version": VERSION},
            ).first() is not None

    delivery_history_missing = "sale_delivery_confirmation" not in tables
    has_schema_changes = any(missing.values()) or delivery_history_missing
    if has_schema_changes:
        _backup_database()
        with db.engine.begin() as connection:
            for table, columns in missing.items():
                for name, ddl in columns.items():
                    connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
            # Lançamentos legados pertencem à filial responsável na época da migração.
            connection.execute(text("""
                UPDATE sale_payment
                SET branch_id = (
                    SELECT COALESCE(s.responsible_branch_id, s.origin_branch_id)
                    FROM sale s WHERE s.id = sale_payment.sale_id
                )
                WHERE branch_id IS NULL
            """))
            connection.execute(text("""
                UPDATE sale_refund
                SET branch_id = (
                    SELECT COALESCE(s.responsible_branch_id, s.origin_branch_id)
                    FROM sale s WHERE s.id = sale_refund.sale_id
                )
                WHERE branch_id IS NULL
            """))
            connection.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_sale_payment_branch_id ON sale_payment(branch_id)"
            ))
            connection.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_sale_refund_branch_id ON sale_refund(branch_id)"
            ))
            connection.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_sale_responsibility_request_destination_branch_id "
                "ON sale_responsibility_request(destination_branch_id)"
            ))
            connection.execute(text("""
                CREATE TABLE IF NOT EXISTS sale_delivery_confirmation (
                    id INTEGER PRIMARY KEY,
                    sale_id INTEGER NOT NULL REFERENCES sale(id) ON DELETE CASCADE,
                    confirmed_by_id INTEGER REFERENCES user(id) ON DELETE SET NULL,
                    confirmed_at DATETIME NOT NULL
                )
            """))
            connection.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_sale_delivery_confirmation_sale_id "
                "ON sale_delivery_confirmation(sale_id)"
            ))

    if "schema_migration" not in tables:
        with db.engine.begin() as connection:
            connection.execute(text("""
                CREATE TABLE IF NOT EXISTS schema_migration (
                    version VARCHAR(100) PRIMARY KEY,
                    applied_at DATETIME NOT NULL
                )
            """))

    # A inclusão de permissões é idempotente, inclusive em instalações que já
    # aplicaram a migração de cargos anteriormente.
    for code, name, module in PERMISSIONS:
        if not Permission.query.filter_by(code=code).first():
            db.session.add(Permission(code=code, name=name, module=module))
    db.session.flush()

    for slug, allowed in (("admin", {item[0] for item in PERMISSIONS}), ("gerencia", MANAGER), ("vendedor", SELLER)):
        role = Role.query.filter_by(slug=slug).first()
        if not role:
            continue
        for code in allowed:
            permission = Permission.query.filter_by(code=code).first()
            if permission and not RolePermission.query.filter_by(role_id=role.id, permission_id=permission.id).first():
                db.session.add(RolePermission(role_id=role.id, permission_id=permission.id))
    db.session.commit()

    with db.engine.begin() as connection:
        connection.execute(text("""
            INSERT OR IGNORE INTO schema_migration(version, applied_at)
            VALUES (:version, :at)
        """), {"version": VERSION, "at": datetime.utcnow().isoformat(sep=" ")})
    return not marker_exists
