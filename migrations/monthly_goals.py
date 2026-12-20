"""Migração aditiva para metas individuais e data de quitação integral."""
import sqlite3
from datetime import datetime
from pathlib import Path
from sqlalchemy import inspect, text
from extensions import db


def apply_monthly_goals_migration():
    if db.engine.dialect.name != "sqlite":
        raise RuntimeError("A migração das metas mensais foi preparada para SQLite.")
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    if "sale" not in tables or "user" not in tables:
        return

    sale_columns = {column["name"] for column in inspector.get_columns("sale")}
    user_columns = {column["name"] for column in inspector.get_columns("user")}
    missing_user_columns = [
        name for name in ("monthly_goal_1", "monthly_goal_2", "monthly_goal_3")
        if name not in user_columns
    ]
    needs_sale_column = "paid_confirmed_at" not in sale_columns

    if needs_sale_column or missing_user_columns:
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
        if needs_sale_column:
            connection.execute(text("ALTER TABLE sale ADD COLUMN paid_confirmed_at DATETIME"))
        fallback_columns = [
            name for name in ("commission_earned_at", "paid_at", "sold_at", "created_at")
            if name in sale_columns
        ]
        if fallback_columns:
            fallback_expression = "COALESCE(" + ", ".join(fallback_columns) + ")"
            connection.execute(text(
                "UPDATE sale SET paid_confirmed_at = " + fallback_expression
                + " WHERE payment_confirmed = 1 AND paid_confirmed_at IS NULL"
            ))
        for column in missing_user_columns:
            connection.execute(text(
                f"ALTER TABLE user ADD COLUMN {column} NUMERIC(12, 2)"
            ))
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_sale_paid_confirmed_at ON sale(paid_confirmed_at)"
        ))
