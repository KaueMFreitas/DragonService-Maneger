"""Atribuição histórica das quitações de comissão à filial de origem."""

import sqlite3
from datetime import datetime
from pathlib import Path

from sqlalchemy import inspect, text

from extensions import db


def apply_finance_attribution_migration():
    """Adiciona a filial de origem em cada item de quitação, sem alterar valores."""
    if db.engine.dialect.name != "sqlite":
        raise RuntimeError("A migração de atribuição financeira foi preparada para SQLite.")

    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    if "commission_payment_item" not in tables or "sale" not in tables:
        return

    columns = {column["name"] for column in inspector.get_columns("commission_payment_item")}
    if "branch_id" in columns:
        return

    database_path = Path(db.engine.url.database)
    backup_dir = database_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S%fZ")
    backup_path = backup_dir / f"pre-finance-attribution-{stamp}.db"
    source = sqlite3.connect(str(database_path))
    destination = sqlite3.connect(str(backup_path))
    try:
        source.backup(destination)
        destination.commit()
    finally:
        destination.close()
        source.close()
    print(f"Backup anterior à migração de atribuição financeira criado em: {backup_path}")

    with db.engine.begin() as connection:
        connection.execute(text(
            "ALTER TABLE commission_payment_item ADD COLUMN branch_id INTEGER "
            "REFERENCES branch(id) ON DELETE RESTRICT"
        ))
        connection.execute(text("""
            UPDATE commission_payment_item
            SET branch_id = COALESCE(
                (SELECT origin_branch_id FROM sale WHERE sale.id=commission_payment_item.sale_id),
                (SELECT responsible_branch_id FROM sale WHERE sale.id=commission_payment_item.sale_id)
            )
            WHERE branch_id IS NULL
        """))
        missing = connection.execute(text(
            "SELECT COUNT(*) FROM commission_payment_item WHERE branch_id IS NULL"
        )).scalar_one()
        if missing:
            raise RuntimeError(
                "Migração financeira interrompida: existem itens de quitação sem filial "
                "de origem/responsável para atribuição."
            )
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_commission_payment_item_branch_id "
            "ON commission_payment_item(branch_id)"
        ))
