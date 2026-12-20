"""Migração aditiva para a data de quitação integral usada nas metas."""
import sqlite3
from datetime import datetime
from pathlib import Path
from sqlalchemy import inspect, text
from extensions import db


def apply_monthly_goals_migration():
    if db.engine.dialect.name != "sqlite":
        raise RuntimeError("A migração das metas mensais foi preparada para SQLite.")
    inspector = inspect(db.engine)
    if "sale" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("sale")}
    if "paid_confirmed_at" not in columns:
        database_path = Path(db.engine.url.database)
        backup_dir = database_path.parent / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S%fZ")
        backup_path = backup_dir / f"pre-monthly-goals-{stamp}.db"
        source = sqlite3.connect(str(database_path))
        destination = sqlite3.connect(str(backup_path))
        try:
            source.backup(destination)
            destination.commit()
        finally:
            destination.close()
            source.close()
        print(f"Backup anterior à migração das metas criado em: {backup_path}")
        with db.engine.begin() as connection:
            connection.execute(text("ALTER TABLE sale ADD COLUMN paid_confirmed_at DATETIME"))
            connection.execute(text("""
                UPDATE sale
                SET paid_confirmed_at = COALESCE(
                    commission_earned_at, paid_at, sold_at, created_at
                )
                WHERE payment_confirmed = 1 AND paid_confirmed_at IS NULL
            """))
    with db.engine.begin() as connection:
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_sale_paid_confirmed_at ON sale(paid_confirmed_at)"
        ))
