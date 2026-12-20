"""Migração aditiva das metas individuais para a tela exclusiva de gestão."""
import sqlite3
from datetime import datetime
from pathlib import Path

from sqlalchemy import inspect, text
from extensions import db


MIGRATION_KEY = "migration_monthly_goal_overrides_v1"


def apply_monthly_goal_overrides_migration():
    """Copia uma única vez as metas individuais antigas para a tabela dedicada."""
    if db.engine.dialect.name != "sqlite":
        raise RuntimeError("A migração de personalização das metas foi preparada para SQLite.")

    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    if "user" not in tables or "monthly_goal_override" not in tables or "app_setting" not in tables:
        return

    with db.engine.connect() as connection:
        already_applied = connection.execute(
            text("SELECT 1 FROM app_setting WHERE key=:key LIMIT 1"),
            {"key": MIGRATION_KEY},
        ).first()
    if already_applied:
        return

    user_columns = {column["name"] for column in inspector.get_columns("user")}
    legacy_columns = {"monthly_goal_1", "monthly_goal_2", "monthly_goal_3"}
    has_legacy_goals = legacy_columns.issubset(user_columns)

    if has_legacy_goals:
        with db.engine.connect() as connection:
            legacy_count = connection.execute(text("""
                SELECT COUNT(*) FROM user
                WHERE role='vendedor'
                  AND monthly_goal_1 IS NOT NULL
                  AND monthly_goal_2 IS NOT NULL
                  AND monthly_goal_3 IS NOT NULL
                  AND monthly_goal_1 > 0
                  AND monthly_goal_1 < monthly_goal_2
                  AND monthly_goal_2 < monthly_goal_3
            """)).scalar() or 0
        if legacy_count:
            database_path = Path(db.engine.url.database)
            backup_dir = database_path.parent / "backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S%fZ")
            backup_path = backup_dir / f"pre-goal-overrides-{stamp}.db"
            source = sqlite3.connect(str(database_path))
            destination = sqlite3.connect(str(backup_path))
            try:
                source.backup(destination)
                destination.commit()
            finally:
                destination.close()
                source.close()
            print(f"Backup anterior à migração das metas individuais criado em: {backup_path}")

    with db.engine.begin() as connection:
        if has_legacy_goals:
            connection.execute(text("""
                INSERT OR IGNORE INTO monthly_goal_override
                    (user_id, goal_1, goal_2, goal_3, configured_by_id, created_at, updated_at)
                SELECT id, monthly_goal_1, monthly_goal_2, monthly_goal_3,
                       NULL, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                FROM user
                WHERE role='vendedor'
                  AND monthly_goal_1 IS NOT NULL
                  AND monthly_goal_2 IS NOT NULL
                  AND monthly_goal_3 IS NOT NULL
                  AND monthly_goal_1 > 0
                  AND monthly_goal_1 < monthly_goal_2
                  AND monthly_goal_2 < monthly_goal_3
            """))
        connection.execute(
            text("INSERT OR IGNORE INTO app_setting (key, value) VALUES (:key, :value)"),
            {"key": MIGRATION_KEY, "value": datetime.utcnow().isoformat(timespec="seconds")},
        )
